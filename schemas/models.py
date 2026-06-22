"""
Strict Pydantic contracts for every stage of the pipeline.
If the LLM output doesn't match these shapes exactly -> ValidationError ->
the validation/repair engine kicks in (see validation/engine.py).

These are deliberately STRICT (extra="forbid") so hallucinated fields are
caught immediately instead of silently passing through.
"""

from __future__ import annotations
from enum import Enum
from typing import List, Optional
from pydantic import BaseModel, Field, field_validator


# ---------------------------------------------------------------------------
# Stage 1: Intent Extraction
# ---------------------------------------------------------------------------

class FeatureFlag(str, Enum):
    AUTH = "auth"
    PAYMENTS = "payments"
    ANALYTICS = "analytics"
    ROLE_BASED_ACCESS = "role_based_access"
    NOTIFICATIONS = "notifications"
    SEARCH = "search"
    FILE_UPLOAD = "file_upload"


class Intent(BaseModel):
    model_config = {"extra": "forbid"}

    app_type: str = Field(..., description="e.g. 'CRM', 'todo app', 'marketplace'")
    raw_summary: str = Field(..., description="One-line restatement of what the user wants")
    features: List[FeatureFlag] = Field(default_factory=list)
    entities: List[str] = Field(..., description="Core nouns/data objects, e.g. ['Contact','Deal']")
    roles_mentioned: List[str] = Field(default_factory=list)
    ambiguous_points: List[str] = Field(
        default_factory=list,
        description="Anything underspecified that required an assumption",
    )

    @field_validator("entities")
    @classmethod
    def must_have_entities(cls, v):
        if not v:
            raise ValueError("at least one entity is required, app must store something")
        return v


# ---------------------------------------------------------------------------
# Stage 2: System Design
# ---------------------------------------------------------------------------

class Role(BaseModel):
    model_config = {"extra": "forbid"}
    name: str
    permissions: List[str] = Field(..., description="e.g. ['read:contacts','write:contacts']")


class EntityField(BaseModel):
    model_config = {"extra": "forbid"}
    name: str
    type: str = Field(..., description="string|int|float|bool|datetime|enum|relation")
    required: bool = True
    relation_to: Optional[str] = Field(None, description="entity name if type == relation")


class Entity(BaseModel):
    model_config = {"extra": "forbid"}
    name: str
    fields: List[EntityField]


class SystemDesign(BaseModel):
    model_config = {"extra": "forbid"}
    entities: List[Entity]
    roles: List[Role]
    premium_gating: List[str] = Field(
        default_factory=list, description="features that require a paid plan"
    )

    @field_validator("roles")
    @classmethod
    def must_have_role(cls, v):
        if not v:
            raise ValueError("at least one role is required (default: 'user')")
        return v


# ---------------------------------------------------------------------------
# Stage 3a: UI Schema
# ---------------------------------------------------------------------------

class ComponentType(str, Enum):
    TABLE = "table"
    FORM = "form"
    CARD = "card"
    CHART = "chart"
    NAV = "nav"
    BUTTON = "button"


class UIComponent(BaseModel):
    model_config = {"extra": "forbid"}
    type: ComponentType
    binds_to_entity: Optional[str] = None
    binds_to_api: Optional[str] = Field(None, description="API endpoint path this component calls")
    visible_to_roles: List[str] = Field(default_factory=lambda: ["user"])


class UIPage(BaseModel):
    model_config = {"extra": "forbid"}
    name: str
    route: str = Field(..., pattern=r"^/[a-zA-Z0-9\-/_]*$")
    components: List[UIComponent]
    requires_role: Optional[str] = None


class UISchema(BaseModel):
    model_config = {"extra": "forbid"}
    pages: List[UIPage]


# ---------------------------------------------------------------------------
# Stage 3b: API Schema
# ---------------------------------------------------------------------------

class HTTPMethod(str, Enum):
    GET = "GET"
    POST = "POST"
    PUT = "PUT"
    DELETE = "DELETE"


class APIParam(BaseModel):
    model_config = {"extra": "forbid"}
    name: str
    type: str
    required: bool = True


class APIEndpoint(BaseModel):
    model_config = {"extra": "forbid"}
    path: str = Field(..., pattern=r"^/[a-zA-Z0-9\-/_{}]*$")
    method: HTTPMethod
    entity: str = Field(..., description="which entity this endpoint operates on")
    params: List[APIParam] = Field(default_factory=list)
    requires_role: Optional[str] = None
    requires_premium: bool = False


class APISchema(BaseModel):
    model_config = {"extra": "forbid"}
    endpoints: List[APIEndpoint]


# ---------------------------------------------------------------------------
# Stage 3c: DB Schema
# ---------------------------------------------------------------------------

class DBColumn(BaseModel):
    model_config = {"extra": "forbid"}
    name: str
    type: str = Field(..., description="TEXT|INTEGER|REAL|BOOLEAN|DATETIME")
    primary_key: bool = False
    foreign_key: Optional[str] = Field(None, description="'OtherTable.id' if FK")
    nullable: bool = True


class DBTable(BaseModel):
    model_config = {"extra": "forbid"}
    name: str
    columns: List[DBColumn]


class DBSchema(BaseModel):
    model_config = {"extra": "forbid"}
    tables: List[DBTable]


# ---------------------------------------------------------------------------
# Stage 3d: Auth Schema
# ---------------------------------------------------------------------------

class AuthRule(BaseModel):
    model_config = {"extra": "forbid"}
    role: str
    can_access_routes: List[str]
    can_call_endpoints: List[str]


class AuthSchema(BaseModel):
    model_config = {"extra": "forbid"}
    roles: List[str]
    rules: List[AuthRule]
    default_role: str = "user"


# ---------------------------------------------------------------------------
# Final combined output (after refinement)
# ---------------------------------------------------------------------------

class AppConfig(BaseModel):
    model_config = {"extra": "forbid"}
    intent: Intent
    design: SystemDesign
    ui: UISchema
    api: APISchema
    db: DBSchema
    auth: AuthSchema
    assumptions_made: List[str] = Field(default_factory=list)
    consistency_issues_fixed: List[str] = Field(default_factory=list)
