"""
Thin wrapper around the Anthropic API that forces structured JSON output.

Why this exists: raw LLM calls return free text. Every stage of the
compiler needs guaranteed-parseable JSON matching a specific Pydantic
shape. This wrapper:
  1. Injects the target JSON schema into the system prompt
  2. Strips markdown fences if the model wraps output in ```json
  3. Returns raw dict (validation happens one layer up, in validation/engine.py)

Determinism: temperature=0 + schema-locked prompts get us "same input ->
same shape of output" (exact byte-for-byte determinism isn't realistic
with current LLM APIs, but field presence/types stay stable).
"""

import os
import json
import time
from typing import Type, TypeVar
from pydantic import BaseModel
import anthropic

MODEL = "claude-sonnet-4-6"
T = TypeVar("T", bound=BaseModel)

_client = None


def get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if not api_key:
            raise RuntimeError(
                "ANTHROPIC_API_KEY not set. Copy .env.example to .env and add your key."
            )
        _client = anthropic.Anthropic(api_key=api_key)
    return _client


def _strip_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("```")[1]
        if text.startswith("json"):
            text = text[4:]
    if text.endswith("```"):
        text = text.rsplit("```", 1)[0]
    return text.strip()


def call_structured(
    system_prompt: str,
    user_prompt: str,
    schema_model: Type[T],
    max_tokens: int = 2000,
    temperature: float = 0.0,
) -> dict:
    """
    Calls the LLM and returns a raw dict parsed from its JSON output.
    Does NOT validate against schema_model here -- that's the job of
    validation/engine.py, which needs to catch ValidationErrors to
    trigger repair. This function only guarantees "valid JSON came back",
    not "valid according to our schema".
    """
    client = get_client()

    schema_json = json.dumps(schema_model.model_json_schema(), indent=2)
    full_system = (
        f"{system_prompt}\n\n"
        f"You MUST respond with ONLY valid JSON matching this exact JSON schema. "
        f"No prose, no markdown fences, no explanation -- just the raw JSON object.\n\n"
        f"SCHEMA:\n{schema_json}"
    )

    start = time.time()
    response = client.messages.create(
        model=MODEL,
        max_tokens=max_tokens,
        temperature=temperature,
        system=full_system,
        messages=[{"role": "user", "content": user_prompt}],
    )
    latency = time.time() - start

    raw_text = "".join(
        block.text for block in response.content if block.type == "text"
    )
    cleaned = _strip_fences(raw_text)

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as e:
        raise InvalidJSONError(f"LLM did not return valid JSON: {e}\nRaw: {raw_text[:500]}")

    return {
        "data": parsed,
        "latency_seconds": latency,
        "input_tokens": response.usage.input_tokens,
        "output_tokens": response.usage.output_tokens,
    }


class InvalidJSONError(Exception):
    """Raised when the LLM response can't even be parsed as JSON."""
    pass
