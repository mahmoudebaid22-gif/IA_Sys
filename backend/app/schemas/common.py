from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field


class HealthResponse(BaseModel):
    status: str


class LoginRequest(BaseModel):
    organization_id: int
    username: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=1, max_length=200)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserProfileOut(BaseModel):
    """Explicit safe user schema — never exposes password_hash or internal secrets."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    username: str
    display_name: str
    email: str
    role_key: str
    scope_mode: str
    is_active: bool
    allowed_factory_ids: list[int] = []
    allowed_department_ids: list[int] = []


class FactoryCreate(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)


class FactoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    code: str
    name: str
    status: str


class DepartmentCreate(BaseModel):
    factory_id: int
    name: str = Field(min_length=1, max_length=200)


class DepartmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    factory_id: int
    name: str
    status: str


class AuditPlanCreate(BaseModel):
    factory_id: int
    year: int = Field(ge=2020, le=2100)
    quarter: str = Field(pattern=r"^Q[1-4]$")


class AuditPlanOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    factory_id: int
    year: int
    quarter: str
    status: str
    approved_at: datetime | None = None
    approved_by_user_id: int | None = None


class AuditCreate(BaseModel):
    factory_id: int
    department_id: int
    plan_id: int | None = None
    audit_number: str = Field(min_length=1, max_length=64)
    summary_notes: str = ""


class AuditDraftUpdate(BaseModel):
    summary_notes: str = ""
    expected_version: int = Field(ge=1)


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    factory_id: int
    department_id: int
    plan_id: int | None = None
    audit_number: str
    status: str
    summary_notes: str
    version: int
    closed_at: datetime | None = None


class AuditSignatureCreate(BaseModel):
    form_code: str = Field(pattern=r"^IMP-IA-F0[234]$")
    role_key: str = Field(pattern=r"^(auditor|auditee|qa_manager)$")


class AuditSignatureOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    audit_id: int
    form_code: str
    role_key: str
    signer_user_id: int
    payload_hash: str
    signed_at: datetime


class CapaCreate(BaseModel):
    audit_id: int
    action_number: str = Field(min_length=1, max_length=64)
    description: str = Field(min_length=1, max_length=2000)


class CapaUpdate(BaseModel):
    root_cause: str | None = None
    corrective_action: str | None = None
    status: str | None = Field(default=None, pattern=r"^(OPEN|IN_PROGRESS|CLOSED|CANCELLED)$")


class CapaOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    audit_id: int
    factory_id: int
    department_id: int
    action_number: str
    description: str
    root_cause: str
    corrective_action: str
    status: str


class AuditEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    actor_user_id: int | None
    action: str
    entity_type: str
    entity_id: str
    details_json: str
    occurred_at: datetime


class OutboxItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    event_type: str
    recipient_email: str
    subject: str
    idempotency_key: str
    status: str
    attempts: int
    last_error: str
    created_at: datetime
    sent_at: datetime | None = None


class ChecklistItemCreate(BaseModel):
    clause_ref: str = Field(min_length=1, max_length=120)
    question: str = Field(min_length=1, max_length=2000)
    sort_order: int = Field(default=1, ge=1)


class ChecklistItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    template_id: int
    clause_ref: str
    question: str
    sort_order: int


class ChecklistTemplateCreate(BaseModel):
    factory_id: int
    department_id: int
    title: str = Field(min_length=1, max_length=200)
    items: list[ChecklistItemCreate] = Field(min_length=1)


class ChecklistTemplateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    factory_id: int
    department_id: int
    title: str
    version: int
    status: str
    items: list[ChecklistItemOut] = []


class AuditResponseUpsert(BaseModel):
    checklist_item_id: int
    result: str = Field(pattern=r"^(COMPLIANT|NON_COMPLIANT|NOT_APPLICABLE)$")
    evidence_note: str = ""
    action_number: str = ""


class AuditResponseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    audit_id: int
    checklist_item_id: int
    result: str
    evidence_note: str
    action_number: str


class StoredFileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    factory_id: int
    department_id: int | None
    entity_type: str
    entity_id: str
    original_name: str
    content_type: str
    size_bytes: int
    sha256_checksum: str
    uploaded_by_user_id: int
    created_at: datetime


class AuditReopenRequest(BaseModel):
    reason: str = Field(min_length=5, max_length=1000)


class AuditReopenLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    audit_id: int
    reopened_by_user_id: int
    reason: str
    previous_version: int
    reopened_at: datetime


class LogoutResponse(BaseModel):
    status: str = "revoked"


class ScopeAssignmentIn(BaseModel):
    factory_id: int | None = None
    department_id: int | None = None


class UserCreate(BaseModel):
    username: str = Field(min_length=2, max_length=120)
    display_name: str = Field(min_length=1, max_length=200)
    email: str = Field(default="", max_length=200)
    role_key: str = Field(pattern=r"^(admin|quality_manager|auditor|auditee|viewer)$")
    scope_mode: str = Field(pattern=r"^(all|factories|factory_dept)$")
    password: str = Field(min_length=8, max_length=200)
    scopes: list[ScopeAssignmentIn] = []


class UserUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=200)
    email: str | None = Field(default=None, max_length=200)
    role_key: str | None = Field(default=None, pattern=r"^(admin|quality_manager|auditor|auditee|viewer)$")
    scope_mode: str | None = Field(default=None, pattern=r"^(all|factories|factory_dept)$")
    is_active: bool | None = None
    scopes: list[ScopeAssignmentIn] | None = None
