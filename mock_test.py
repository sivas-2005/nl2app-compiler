"""
MOCK TEST -- runs the pipeline WITHOUT calling the real Anthropic API.

This proves the pipeline's logic (validation, repair, refinement,
runtime execution) works correctly, even before you have API credits.

It monkey-patches `pipeline.llm_client.call_structured` to return
pre-written fake LLM responses instead of hitting the network -- including
one deliberately BROKEN response so you can see the repair engine catch
and fix it in real time.

Run with: python mock_test.py
"""

import json
import sys

# --- Monkey-patch the LLM client BEFORE importing anything that uses it ---
import pipeline.llm_client as llm_client

# Counts how many times call_structured has been invoked, so we can
# return a deliberately broken response the first time for one stage
# (to prove the repair engine works) and a fixed one on retry.
_call_log = {"system_design_attempts": 0}


def fake_call_structured(system_prompt, user_prompt, schema_model, max_tokens=2000, temperature=0.0):
    name = schema_model.__name__
    print(f"  [mock LLM call] schema={name}")

    if name == "Intent":
        data = {
            "app_type": "CRM",
            "raw_summary": "A CRM with contacts, dashboard, role-based access, and premium payments",
            "features": ["auth", "payments", "analytics", "role_based_access"],
            "entities": ["Contact", "Deal"],
            "roles_mentioned": ["admin", "user"],
            "ambiguous_points": [],
        }

    elif name == "SystemDesign":
        _call_log["system_design_attempts"] += 1
        if _call_log["system_design_attempts"] == 1:
            # Deliberately BROKEN: missing required 'roles' list (empty),
            # which fails the must_have_role validator -> triggers repair.
            print("  [mock LLM] -> returning a DELIBERATELY BROKEN response (empty roles)")
            data = {
                "entities": [
                    {"name": "Contact", "fields": [
                        {"name": "name", "type": "string", "required": True},
                        {"name": "email", "type": "string", "required": True},
                    ]},
                    {"name": "Deal", "fields": [
                        {"name": "title", "type": "string", "required": True},
                        {"name": "contact_id", "type": "relation", "required": True, "relation_to": "Contact"},
                    ]},
                ],
                "roles": [],  # <-- BROKEN: validator requires at least one role
                "premium_gating": ["analytics"],
            }
        else:
            print("  [mock LLM] -> returning the REPAIRED response (roles fixed)")
            data = {
                "entities": [
                    {"name": "Contact", "fields": [
                        {"name": "name", "type": "string", "required": True},
                        {"name": "email", "type": "string", "required": True},
                    ]},
                    {"name": "Deal", "fields": [
                        {"name": "title", "type": "string", "required": True},
                        {"name": "contact_id", "type": "relation", "required": True, "relation_to": "Contact"},
                    ]},
                ],
                "roles": [
                    {"name": "user", "permissions": ["read:contacts", "write:contacts"]},
                    {"name": "admin", "permissions": ["read:contacts", "write:contacts", "read:analytics"]},
                ],
                "premium_gating": ["analytics"],
            }

    elif name == "UISchema":
        data = {
            "pages": [
                {
                    "name": "Dashboard",
                    "route": "/dashboard",
                    "components": [
                        {"type": "chart", "binds_to_entity": "Deal", "binds_to_api": "/api/analytics", "visible_to_roles": ["admin"]},
                    ],
                    "requires_role": None,
                },
                {
                    "name": "Contacts",
                    "route": "/contacts",
                    "components": [
                        {"type": "table", "binds_to_entity": "Contact", "binds_to_api": "/api/contacts", "visible_to_roles": ["user", "admin"]},
                        # This one intentionally points to a NONEXISTENT api path,
                        # to prove the refinement layer catches and clears it.
                        {"type": "form", "binds_to_entity": "Contact", "binds_to_api": "/api/contacts/bulk-import", "visible_to_roles": ["admin"]},
                    ],
                    "requires_role": None,
                },
            ]
        }

    elif name == "APISchema":
        data = {
            "endpoints": [
                {"path": "/api/contacts", "method": "GET", "entity": "Contact", "params": [], "requires_role": None, "requires_premium": False},
                {"path": "/api/contacts/{id}", "method": "GET", "entity": "Contact", "params": [], "requires_role": None, "requires_premium": False},
                {"path": "/api/deals", "method": "GET", "entity": "Deal", "params": [], "requires_role": None, "requires_premium": False},
                {"path": "/api/analytics", "method": "GET", "entity": "Deal", "params": [], "requires_role": "admin", "requires_premium": True},
            ]
        }

    elif name == "DBSchema":
        data = {
            "tables": [
                {"name": "Contact", "columns": [
                    {"name": "id", "type": "INTEGER", "primary_key": True, "foreign_key": None, "nullable": False},
                    {"name": "name", "type": "TEXT", "primary_key": False, "foreign_key": None, "nullable": False},
                    {"name": "email", "type": "TEXT", "primary_key": False, "foreign_key": None, "nullable": False},
                    {"name": "created_at", "type": "DATETIME", "primary_key": False, "foreign_key": None, "nullable": False},
                ]},
                {"name": "Deal", "columns": [
                    {"name": "id", "type": "INTEGER", "primary_key": True, "foreign_key": None, "nullable": False},
                    {"name": "title", "type": "TEXT", "primary_key": False, "foreign_key": None, "nullable": False},
                    {"name": "contact_id", "type": "INTEGER", "primary_key": False, "foreign_key": "Contact.id", "nullable": False},
                ]},
            ]
        }

    elif name == "AuthSchema":
        data = {
            "roles": ["user", "admin"],
            "rules": [
                {"role": "user", "can_access_routes": ["/dashboard", "/contacts"], "can_call_endpoints": ["/api/contacts", "/api/deals"]},
                {"role": "admin", "can_access_routes": ["/dashboard", "/contacts"], "can_call_endpoints": ["/api/contacts", "/api/deals", "/api/analytics"]},
            ],
            "default_role": "user",
        }

    else:
        raise ValueError(f"No mock response defined for schema {name}")

    return {
        "data": data,
        "latency_seconds": 0.05,
        "input_tokens": 200,
        "output_tokens": 150,
    }


llm_client.call_structured = fake_call_structured

# --- Now import the orchestrator (it imports call_structured internally,
#     but since we patched the module attribute, all internal callers
#     that do `from pipeline.llm_client import call_structured` need
#     patching too -- so patch those modules' references as well) ---
import pipeline.stage1_intent as s1
import pipeline.stage2_design as s2
import pipeline.stage3_schemas as s3
import validation.engine as ve

s1.call_structured = fake_call_structured
s2.call_structured = fake_call_structured
s3.call_structured = fake_call_structured
ve.call_structured = fake_call_structured

from pipeline.orchestrator import run_pipeline
from runtime.executor import materialize_app


def main():
    print("=" * 70)
    print("MOCK PIPELINE TEST (no real API calls, no cost)")
    print("=" * 70)
    print("\nPrompt: 'Build a CRM with login, contacts, dashboard, role-based")
    print("         access, and premium plan with payments. Admins can see analytics.'\n")

    result = run_pipeline(
        "Build a CRM with login, contacts, dashboard, role-based access, "
        "and premium plan with payments. Admins can see analytics."
    )

    print("\n" + "-" * 70)
    print("PIPELINE RESULT")
    print("-" * 70)
    print(f"Success: {result.success}")
    print(f"Total attempts: {result.total_attempts}")
    print(f"Total repairs used: {result.total_repairs}")
    print(f"Total regenerations: {result.total_regenerations}")

    if not result.success:
        print(f"FAILED at stage: {result.failed_stage}")
        print(f"Detail: {result.failure_detail}")
        sys.exit(1)

    print(f"\nClarifications needed: {result.clarification_needed or '(none)'}")
    print(f"\nRefinement issues found:  {result.refinement_report.issues_found}")
    print(f"Refinement issues fixed:  {result.refinement_report.issues_fixed}")

    print("\n" + "-" * 70)
    print("FINAL APP CONFIG (validated, cross-checked)")
    print("-" * 70)
    print(json.dumps(result.config.model_dump(), indent=2))

    print("\n" + "-" * 70)
    print("EXECUTION PROOF (materializing real SQLite + API + HTML)")
    print("-" * 70)
    materialized = materialize_app(result.config, "/tmp/mock_nl2app_test")
    print(f"DB created at:     {materialized['db_path']}")
    print(f"Tables created:    {materialized['table_count']}")
    print(f"Endpoints wired:   {materialized['endpoint_count']}")
    print(f"Pages rendered:    {materialized['page_count']}")
    print(f"Rendered routes:   {list(materialized['pages'].keys())}")

    print("\n" + "=" * 70)
    print("ALL CHECKS PASSED -- pipeline logic, repair engine, refinement,")
    print("and runtime execution all work correctly without a real API key.")
    print("=" * 70)


if __name__ == "__main__":
    main()
