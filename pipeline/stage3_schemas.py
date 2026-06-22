"""
STAGE 3: Schema Generation

Input:  SystemDesign (from Stage 2)
Output: UISchema, APISchema, DBSchema, AuthSchema -- FOUR INDEPENDENT calls.

Why independent calls instead of one big call:
  1. Smaller, focused prompts -> lower hallucination rate per call
  2. If API schema generation fails validation, we repair/regenerate ONLY
     the API schema -- not UI/DB/Auth too. Blind full-retry is wasteful
     and just as likely to fail again.
  3. These can run concurrently (see orchestrator.py) -- 4 smaller calls
     in parallel are often faster wall-clock than 1 giant call.

Cross-layer consistency (UI field -> API endpoint -> DB column) is NOT
guaranteed at this stage -- that's Stage 4's job (refinement).
"""

from schemas.models import SystemDesign, UISchema, APISchema, DBSchema, AuthSchema
from pipeline.llm_client import call_structured

UI_PROMPT = """You are the UI Schema generator. Given a system design, produce pages
and components. Every page needs a route. Components that show/edit data
must set binds_to_entity. Respect role visibility from the design's roles list.
Do not invent entities or roles not present in the system design."""

API_PROMPT = """You are the API Schema generator. Given a system design, produce REST
endpoints for each entity (typically GET list, GET one, POST, PUT, DELETE).
Set requires_role and requires_premium based on the design's roles and
premium_gating. Do not invent entities not present in the system design."""

DB_PROMPT = """You are the DB Schema generator. Given a system design, produce SQL
table definitions. Every entity becomes a table. Every entity gets an
'id' column (INTEGER, primary_key=true). Relation fields become foreign_key
columns (format: 'TableName.id'). Do not invent tables not present in the
system design's entities list."""

AUTH_PROMPT = """You are the Auth Schema generator. Given a system design, produce
auth rules per role: which routes and endpoints each role can access.
The 'admin' role (if present) should have access to everything. Do not
invent roles not present in the system design's roles list."""


def generate_ui_schema(design: SystemDesign) -> dict:
    return call_structured(UI_PROMPT, design.model_dump_json(indent=2), UISchema, max_tokens=1500)


def generate_api_schema(design: SystemDesign) -> dict:
    return call_structured(API_PROMPT, design.model_dump_json(indent=2), APISchema, max_tokens=1500)


def generate_db_schema(design: SystemDesign) -> dict:
    return call_structured(DB_PROMPT, design.model_dump_json(indent=2), DBSchema, max_tokens=1500)


def generate_auth_schema(design: SystemDesign) -> dict:
    return call_structured(AUTH_PROMPT, design.model_dump_json(indent=2), AuthSchema, max_tokens=1200)
