"""
STAGE 1: Intent Extraction

Input:  raw natural language prompt from user
Output: structured Intent object (schemas.models.Intent)

This stage's only job is to understand WHAT the user wants, not how to
build it. Keeping this stage narrow (no architecture decisions here)
is what makes the pipeline modular -- each stage has one job, so when
something breaks we know exactly which stage to repair.
"""

from schemas.models import Intent
from pipeline.llm_client import call_structured

SYSTEM_PROMPT = """You are the Intent Extraction stage of a compiler that turns natural
language into software. Your ONLY job is to extract structured intent --
do not design the system, do not invent fields not implied by the prompt.

Rules:
- entities: list the core data objects a database would need (nouns the app stores)
- features: only include a feature flag if it's clearly implied
- ambiguous_points: if something is vague or underspecified, note it here
  instead of silently guessing. Be honest about what's unclear.
- Do not hallucinate features the user didn't ask for or imply.
"""


def extract_intent(user_prompt: str) -> dict:
    """
    Returns the raw LLM call result dict: {data, latency_seconds, input_tokens, output_tokens}
    Caller (orchestrator) is responsible for validating `data` against Intent.
    """
    return call_structured(
        system_prompt=SYSTEM_PROMPT,
        user_prompt=f"User request: {user_prompt}",
        schema_model=Intent,
        max_tokens=1000,
    )
