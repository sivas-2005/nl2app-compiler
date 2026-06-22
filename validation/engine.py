"""
VALIDATION + REPAIR ENGINE (the core of this system)

This is what separates a "wrapper around an LLM call" from an actual
compiler: every stage's output is validated against its strict Pydantic
contract, and failures are repaired SURGICALLY -- we tell the LLM
exactly which field broke and why, instead of regenerating from scratch.

Failure types this engine handles:
  1. InvalidJSONError      -> LLM output wasn't parseable JSON at all
  2. pydantic.ValidationError -> JSON parsed but doesn't match schema
                                 (missing required field, wrong type,
                                 hallucinated extra field since we use
                                 extra="forbid")
  3. Cross-layer mismatch  -> valid individually, but UI/API/DB don't
                                 agree (handled separately, see refine.py)

Repair strategy:
  - Extract the FIRST error from Pydantic's error list (most actionable)
  - Build a minimal repair prompt: "here's what you sent, here's exactly
    what's wrong, fix only that"
  - Re-call the LLM with the repair prompt (cheaper than full regenerate
    since we paste the broken JSON back in, not the full original context)
  - Re-validate. Up to MAX_REPAIR_ATTEMPTS before giving up on that field.
  - If repair_attempts exhausted -> escalate to full stage regeneration
    (last resort, not the default path)
"""

import json
import time
from dataclasses import dataclass, field
from typing import Type, TypeVar, Callable, Optional
from pydantic import BaseModel, ValidationError

from pipeline.llm_client import call_structured, InvalidJSONError

T = TypeVar("T", bound=BaseModel)
MAX_REPAIR_ATTEMPTS = 2


@dataclass
class StageResult:
    """Everything the eval framework needs to compute metrics."""
    success: bool
    data: Optional[BaseModel] = None
    attempts: int = 0
    repairs_used: int = 0
    full_regenerations: int = 0
    failure_type: Optional[str] = None
    failure_detail: Optional[str] = None
    total_latency_seconds: float = 0.0
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    repair_log: list = field(default_factory=list)


def _build_repair_prompt(broken_json: dict, error: ValidationError) -> str:
    first_error = error.errors()[0]
    field_path = " -> ".join(str(p) for p in first_error["loc"])
    return (
        f"Your previous JSON output had a validation error. Fix ONLY this issue, "
        f"keep everything else identical:\n\n"
        f"Field: {field_path}\n"
        f"Error: {first_error['msg']}\n"
        f"Error type: {first_error['type']}\n\n"
        f"Previous output:\n{json.dumps(broken_json, indent=2)}\n\n"
        f"Return the corrected full JSON object."
    )


def validate_and_repair(
    generator_fn: Callable[..., dict],
    generator_args: tuple,
    schema_model: Type[T],
    stage_name: str,
) -> StageResult:
    """
    Runs generator_fn(*generator_args), validates output against schema_model.
    On failure, attempts targeted repair up to MAX_REPAIR_ATTEMPTS times.
    If still failing, does ONE full regeneration as last resort.
    """
    result = StageResult(success=False)
    last_raw: Optional[dict] = None

    # --- Initial generation ---
    try:
        call_result = generator_fn(*generator_args)
    except InvalidJSONError as e:
        result.failure_type = "invalid_json"
        result.failure_detail = str(e)
        return result

    result.attempts += 1
    result.total_latency_seconds += call_result["latency_seconds"]
    result.total_input_tokens += call_result["input_tokens"]
    result.total_output_tokens += call_result["output_tokens"]
    last_raw = call_result["data"]

    # --- Validate, repair loop ---
    for repair_round in range(MAX_REPAIR_ATTEMPTS + 1):
        try:
            validated = schema_model(**last_raw)
            result.success = True
            result.data = validated
            return result
        except ValidationError as e:
            if repair_round == MAX_REPAIR_ATTEMPTS:
                result.failure_type = "validation_error_unrepaired"
                result.failure_detail = str(e)
                break  # fall through to full regeneration

            repair_prompt = _build_repair_prompt(last_raw, e)
            result.repair_log.append({
                "stage": stage_name,
                "round": repair_round,
                "error": e.errors()[0],
            })
            try:
                repair_result = call_structured(
                    system_prompt=f"You are repairing JSON output for the {stage_name} stage.",
                    user_prompt=repair_prompt,
                    schema_model=schema_model,
                    max_tokens=1500,
                )
            except InvalidJSONError as je:
                result.failure_type = "invalid_json_during_repair"
                result.failure_detail = str(je)
                break

            result.repairs_used += 1
            result.attempts += 1
            result.total_latency_seconds += repair_result["latency_seconds"]
            result.total_input_tokens += repair_result["input_tokens"]
            result.total_output_tokens += repair_result["output_tokens"]
            last_raw = repair_result["data"]

    # --- Last resort: one full regeneration ---
    try:
        regen_result = generator_fn(*generator_args)
        result.full_regenerations += 1
        result.attempts += 1
        result.total_latency_seconds += regen_result["latency_seconds"]
        result.total_input_tokens += regen_result["input_tokens"]
        result.total_output_tokens += regen_result["output_tokens"]
        validated = schema_model(**regen_result["data"])
        result.success = True
        result.data = validated
        result.failure_type = None
        result.failure_detail = None
        return result
    except (ValidationError, InvalidJSONError) as e:
        result.success = False
        result.failure_type = result.failure_type or "validation_error_after_regen"
        result.failure_detail = str(e)
        return result
