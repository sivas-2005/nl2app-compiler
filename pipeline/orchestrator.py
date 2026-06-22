"""
ORCHESTRATOR

Runs the full 4-stage pipeline end to end:
  1. Intent Extraction
  2. System Design
  3. Schema Generation (UI, API, DB, Auth -- run concurrently)
  4. Refinement (cross-layer consistency)

Every stage goes through validate_and_repair() so failures are caught
and fixed at the point of origin, not after everything's assembled.

Returns a PipelineResult that carries both the final AppConfig (if
successful) AND the full metrics trail -- this is what the eval
framework (eval/runner.py) consumes to compute success rate, retries,
latency, etc.
"""

import time
import concurrent.futures
from dataclasses import dataclass, field
from typing import Optional, List

from schemas.models import (
    Intent, SystemDesign, UISchema, APISchema, DBSchema, AuthSchema, AppConfig,
)
from pipeline.stage1_intent import extract_intent
from pipeline.stage2_design import design_system
from pipeline.stage3_schemas import (
    generate_ui_schema, generate_api_schema, generate_db_schema, generate_auth_schema,
)
from validation.engine import validate_and_repair, StageResult
from validation.refine import refine, RefinementReport


@dataclass
class PipelineResult:
    success: bool
    config: Optional[AppConfig] = None
    failed_stage: Optional[str] = None
    failure_detail: Optional[str] = None
    stage_results: dict = field(default_factory=dict)  # stage_name -> StageResult
    refinement_report: Optional[RefinementReport] = None
    total_latency_seconds: float = 0.0
    total_attempts: int = 0
    total_repairs: int = 0
    total_regenerations: int = 0
    clarification_needed: List[str] = field(default_factory=list)


def run_pipeline(user_prompt: str) -> PipelineResult:
    result = PipelineResult(success=False)
    t0 = time.time()

    # --- Stage 1: Intent Extraction ---
    stage1 = validate_and_repair(extract_intent, (user_prompt,), Intent, "intent_extraction")
    result.stage_results["intent_extraction"] = stage1
    _accumulate(result, stage1)
    if not stage1.success:
        result.failed_stage = "intent_extraction"
        result.failure_detail = stage1.failure_detail
        result.total_latency_seconds = time.time() - t0
        return result

    intent: Intent = stage1.data

    # Failure handling: if intent extraction surfaced ambiguity, record it.
    # We proceed with reasonable assumptions (documented) rather than
    # blocking -- see Stage 2 prompt which explicitly fills gaps sensibly.
    if intent.ambiguous_points:
        result.clarification_needed.extend(intent.ambiguous_points)

    # --- Stage 2: System Design ---
    stage2 = validate_and_repair(design_system, (intent,), SystemDesign, "system_design")
    result.stage_results["system_design"] = stage2
    _accumulate(result, stage2)
    if not stage2.success:
        result.failed_stage = "system_design"
        result.failure_detail = stage2.failure_detail
        result.total_latency_seconds = time.time() - t0
        return result

    design: SystemDesign = stage2.data

    # --- Stage 3: Schema Generation (concurrent) ---
    schema_jobs = {
        "ui_schema": (generate_ui_schema, UISchema),
        "api_schema": (generate_api_schema, APISchema),
        "db_schema": (generate_db_schema, DBSchema),
        "auth_schema": (generate_auth_schema, AuthSchema),
    }

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
        futures = {
            name: executor.submit(validate_and_repair, fn, (design,), model, name)
            for name, (fn, model) in schema_jobs.items()
        }
        stage3_results = {name: fut.result() for name, fut in futures.items()}

    for name, sr in stage3_results.items():
        result.stage_results[name] = sr
        _accumulate(result, sr)

    failed = [name for name, sr in stage3_results.items() if not sr.success]
    if failed:
        result.failed_stage = f"schema_generation:{','.join(failed)}"
        result.failure_detail = "; ".join(
            f"{name}: {stage3_results[name].failure_detail}" for name in failed
        )
        result.total_latency_seconds = time.time() - t0
        return result

    ui: UISchema = stage3_results["ui_schema"].data
    api: APISchema = stage3_results["api_schema"].data
    db: DBSchema = stage3_results["db_schema"].data
    auth: AuthSchema = stage3_results["auth_schema"].data

    # --- Stage 4: Refinement ---
    refinement_report = refine(ui, api, db, auth)
    result.refinement_report = refinement_report

    # --- Assemble final config ---
    result.config = AppConfig(
        intent=intent,
        design=design,
        ui=ui,
        api=api,
        db=db,
        auth=auth,
        assumptions_made=intent.ambiguous_points,
        consistency_issues_fixed=refinement_report.issues_fixed,
    )
    result.success = True
    result.total_latency_seconds = time.time() - t0
    return result


def _accumulate(result: PipelineResult, stage: StageResult) -> None:
    result.total_attempts += stage.attempts
    result.total_repairs += stage.repairs_used
    result.total_regenerations += stage.full_regenerations
