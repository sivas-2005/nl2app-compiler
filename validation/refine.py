"""
STAGE 4: Refinement Layer

Each of UI/API/DB/Auth schemas validated individually in Stage 3, but
nothing guarantees they AGREE with each other. This stage finds and
fixes cross-layer inconsistencies:

  - UI component references an API endpoint that doesn't exist
  - API endpoint operates on an entity with no matching DB table
  - DB foreign_key points to a table that was never created
  - Auth rule references a route/endpoint that doesn't exist anywhere

Repair strategy here is RULE-BASED, not another LLM call -- these are
referential integrity checks, which are deterministic and cheap to fix
in code. Only escalate to the LLM if a fix requires generating new
content (e.g. "this entity has no DB table" -> ask DB stage to add one).
"""

from dataclasses import dataclass, field
from typing import List
from schemas.models import UISchema, APISchema, DBSchema, AuthSchema, DBTable, DBColumn


@dataclass
class RefinementReport:
    issues_found: List[str] = field(default_factory=list)
    issues_fixed: List[str] = field(default_factory=list)


def refine(
    ui: UISchema, api: APISchema, db: DBSchema, auth: AuthSchema
) -> RefinementReport:
    report = RefinementReport()

    db_table_names = {t.name for t in db.tables}
    api_paths = {(e.path, e.method.value) for e in api.endpoints}
    api_entities = {e.entity for e in api.endpoints}
    valid_roles = set(auth.roles) | {"admin", "user"}

    # 1. Every API endpoint must operate on an entity with a DB table.
    #    If missing, auto-create a minimal table (id + created_at) rather
    #    than dropping the endpoint -- losing functionality silently is worse.
    for endpoint in api.endpoints:
        if endpoint.entity not in db_table_names:
            issue = f"API endpoint {endpoint.path} references entity '{endpoint.entity}' with no DB table"
            report.issues_found.append(issue)
            db.tables.append(
                DBTable(
                    name=endpoint.entity,
                    columns=[
                        DBColumn(name="id", type="INTEGER", primary_key=True, nullable=False),
                        DBColumn(name="created_at", type="DATETIME", nullable=False),
                    ],
                )
            )
            db_table_names.add(endpoint.entity)
            report.issues_fixed.append(f"Auto-created minimal table '{endpoint.entity}'")

    # 2. Every UI component's binds_to_api must point to a real endpoint path.
    #    If it points nowhere, drop the binding (degrade gracefully) rather
    #    than crash the page.
    for page in ui.pages:
        for component in page.components:
            if component.binds_to_api is not None:
                path_matches = any(
                    component.binds_to_api == p for (p, _) in api_paths
                )
                if not path_matches:
                    issue = (
                        f"UI page '{page.name}' component {component.type.value} "
                        f"binds to nonexistent API path '{component.binds_to_api}'"
                    )
                    report.issues_found.append(issue)
                    component.binds_to_api = None
                    report.issues_fixed.append(
                        f"Cleared dangling binds_to_api on {page.name}/{component.type.value}"
                    )

    # 3. Every DB foreign_key must reference an existing table.
    for table in db.tables:
        for col in table.columns:
            if col.foreign_key:
                target_table = col.foreign_key.split(".")[0]
                if target_table not in db_table_names:
                    issue = f"Table '{table.name}' column '{col.name}' has dangling FK to '{target_table}'"
                    report.issues_found.append(issue)
                    col.foreign_key = None
                    report.issues_fixed.append(
                        f"Removed dangling foreign_key on {table.name}.{col.name}"
                    )

    # 4. Every role referenced in UI requires_role / API requires_role must
    #    exist in auth.roles. If not, fall back to default_role.
    for page in ui.pages:
        if page.requires_role and page.requires_role not in valid_roles:
            issue = f"UI page '{page.name}' requires unknown role '{page.requires_role}'"
            report.issues_found.append(issue)
            page.requires_role = auth.default_role
            report.issues_fixed.append(f"Reset {page.name}.requires_role to '{auth.default_role}'")

    for endpoint in api.endpoints:
        if endpoint.requires_role and endpoint.requires_role not in valid_roles:
            issue = f"API endpoint '{endpoint.path}' requires unknown role '{endpoint.requires_role}'"
            report.issues_found.append(issue)
            endpoint.requires_role = auth.default_role
            report.issues_fixed.append(f"Reset {endpoint.path}.requires_role to '{auth.default_role}'")

    return report
