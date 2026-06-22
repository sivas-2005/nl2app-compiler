"""
STAGE 2: System Design

Input:  Intent (from Stage 1)
Output: SystemDesign (entities with fields, roles with permissions, premium gating)

This is the "architecture" step. It decides HOW the app's data model
and access model look, but does not yet touch UI/API/DB specifics --
those are generated independently in Stage 3 and reconciled in Stage 4.
Keeping design separate from schema generation lets us regenerate just
the API schema later without re-deciding the whole architecture.
"""

from schemas.models import SystemDesign, Intent
from pipeline.llm_client import call_structured

SYSTEM_PROMPT = """You are the System Design stage of a compiler that turns natural
language into software. You receive structured intent and must produce
a concrete architecture: entities with typed fields, roles with permissions,
and which features are premium-gated.

Rules:
- Every entity needs an 'id' field implicitly (don't list it, the DB stage adds it).
- Use 'relation' type fields to link entities (e.g. Deal.contact_id relation_to Contact).
- Always include at least a 'user' role even if not explicitly mentioned.
- If the intent mentions admin/analytics, create an 'admin' role with broader permissions.
- premium_gating should list feature names from intent.features that require payment,
  only if intent implies a paid plan exists.
"""


def design_system(intent: Intent) -> dict:
    return call_structured(
        system_prompt=SYSTEM_PROMPT,
        user_prompt=f"Structured intent:\n{intent.model_dump_json(indent=2)}",
        schema_model=SystemDesign,
        max_tokens=1500,
    )
