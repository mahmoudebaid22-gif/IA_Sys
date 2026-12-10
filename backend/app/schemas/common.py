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
    name_en: str = Field(default="", max_length=200)
    notes: str = Field(default="", max_length=1000)


class FactoryUpdate(BaseModel):
    code: str | None = Field(default=None, min_length=1, max_length=64)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    name_en: str | None = Field(default=None, max_length=200)
    notes: str | None = Field(default=None, max_length=1000)
    status: str | None = Field(default=None, pattern=r"^(active|inactive)$")


class FactoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    code: str
    name: str
    name_en: str = ""
    notes: str = ""
    status: str


class DepartmentCreate(BaseModel):
    factory_id: int
    name: str = Field(min_length=1, max_length=200)
    manager_name: str = Field(default="", max_length=200)
    manager_email: str = Field(default="", max_length=200)


class DepartmentUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    manager_name: str | None = Field(default=None, max_length=200)
    manager_email: str | None = Field(default=None, max_length=200)
    status: str | None = Field(default=None, pattern=r"^(active|inactive)$")


class DepartmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    factory_id: int
    name: str
    manager_name: str = ""
    manager_email: str = ""
    status: str


class ReferenceDocumentCreate(BaseModel):
    factory_id: int
    department_id: int
    doc_code: str = Field(min_length=1, max_length=120)
    doc_title: str = Field(min_length=1, max_length=300)
    issue_no: str = Field(default="1", max_length=32)
    rev_no: str = Field(default="0", max_length=32)


class ReferenceDocumentUpdate(BaseModel):
    doc_code: str | None = Field(default=None, min_length=1, max_length=120)
    doc_title: str | None = Field(default=None, min_length=1, max_length=300)
    issue_no: str | None = Field(default=None, max_length=32)
    rev_no: str | None = Field(default=None, max_length=32)
    status: str | None = Field(default=None, pattern=r"^(active|inactive)$")


class ReferenceDocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    factory_id: int
    department_id: int
    doc_code: str
    doc_title: str
    issue_no: str
    rev_no: str
    status: str
    created_at: datetime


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


class AuditPlanItemCreate(BaseModel):
    department_id: int
    auditor_name: str = Field(default="", max_length=200)
    auditor_dept: str = Field(default="", max_length=200)
    audit_number: str = Field(default="", max_length=64)
    planned_date: str = Field(default="", max_length=20)
    notes: str = Field(default="", max_length=1000)


class AuditPlanItemUpdate(BaseModel):
    auditor_name: str | None = Field(default=None, max_length=200)
    auditor_dept: str | None = Field(default=None, max_length=200)
    audit_number: str | None = Field(default=None, max_length=64)
    planned_date: str | None = Field(default=None, max_length=20)
    actual_date: str | None = Field(default=None, max_length=20)
    status: str | None = Field(default=None, pattern=r"^(PLANNED|IN_PROGRESS|COMPLETED|CANCELLED)$")
    notes: str | None = Field(default=None, max_length=1000)


class AuditPlanItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    plan_id: int
    factory_id: int
    department_id: int
    auditor_name: str
    auditor_dept: str
    audit_number: str
    planned_date: str
    actual_date: str
    status: str
    linked_audit_id: int | None = None
    notes: str
    created_at: datetime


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


class SignatureSlotRef(BaseModel):
    form_code: str
    role_key: str


class AuditSignatureStatusOut(BaseModel):
    audit_id: int
    required: list[SignatureSlotRef]
    signed: list[SignatureSlotRef]
    missing: list[SignatureSlotRef]
    is_complete: bool


class AuditSignatureHistoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    audit_id: int
    reopen_log_id: int
    form_code: str
    role_key: str
    signer_user_id: int
    payload_hash: str
    signed_at: datetime
    archived_at: datetime


class CapaCreate(BaseModel):
    audit_id: int
    action_number: str = Field(min_length=1, max_length=64)
    description: str = Field(min_length=1, max_length=2000)
    responsible_person: str = Field(default="", max_length=200)
    owner_user_id: int | None = None
    due_date: str = Field(default="", max_length=20)
    initial_status: str = Field(default="OPEN", pattern=r"^(DRAFT|OPEN)$")


class CapaUpdate(BaseModel):
    root_cause: str | None = None
    corrective_action: str | None = None
    responsible_person: str | None = Field(default=None, max_length=200)
    owner_user_id: int | None = None
    due_date: str | None = Field(default=None, max_length=20)
    voe_status: str | None = Field(default=None, pattern=r"^(NOT_APPLICABLE|PENDING|EFFECTIVE|NOT_EFFECTIVE)$")
    voe_notes: str | None = Field(default=None, max_length=2000)
    status: str | None = Field(
        default=None,
        pattern=r"^(DRAFT|OPEN|IN_PROGRESS|PENDING_VERIFICATION|REOPENED|CLOSED|CANCELLED)$",
    )


class CapaVerify(BaseModel):
    voe_status: str = Field(pattern=r"^(EFFECTIVE|NOT_EFFECTIVE)$")
    voe_notes: str = Field(min_length=1, max_length=2000)


class CapaCompleteExecution(BaseModel):
    voe_due_date: str = Field(min_length=10, max_length=20)


class CapaActionItemCreate(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    assignee_user_id: int | None = None
    due_date: str = Field(default="", max_length=20)


class CapaActionItemUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    assignee_user_id: int | None = None
    due_date: str | None = Field(default=None, max_length=20)
    status: str | None = Field(default=None, pattern=r"^(OPEN|IN_PROGRESS|DONE)$")


class CapaActionItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    capa_id: int
    title: str
    assignee_user_id: int | None = None
    due_date: str = ""
    status: str
    completed_at: datetime | None = None
    created_at: datetime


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
    responsible_person: str = ""
    owner_user_id: int | None = None
    due_date: str = ""
    voe_due_date: str = ""
    implemented_at: datetime | None = None
    reopen_count: int = 0
    voe_status: str = "PENDING"
    voe_notes: str = ""
    voe_verified_by_user_id: int | None = None
    voe_verified_at: datetime | None = None
    status: str
    closed_at: datetime | None = None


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


class AuditResponseBulkIn(BaseModel):
    responses: list[AuditResponseUpsert] = Field(min_length=1)
    auto_sync_capa: bool = True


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
    password: str | None = Field(default=None, min_length=8, max_length=200)
    scopes: list[ScopeAssignmentIn] | None = None


class AuditorCreate(BaseModel):
    factory_id: int | None = None
    full_name: str = Field(min_length=1, max_length=200)
    emp_code: str = Field(default="", max_length=64)
    job_title: str = Field(default="", max_length=200)
    auditor_dept: str = Field(default="", max_length=200)
    team_role: str = Field(default="عضو", max_length=64)
    qualification_degree: str = Field(default="", max_length=200)
    approval_date: str = Field(default="", max_length=20)
    audit_scopes: str = Field(default="", max_length=1000)
    qualification_status: str = Field(default="مؤهل", max_length=64)


class AuditorUpdate(BaseModel):
    factory_id: int | None = None
    full_name: str | None = Field(default=None, min_length=1, max_length=200)
    emp_code: str | None = Field(default=None, max_length=64)
    job_title: str | None = Field(default=None, max_length=200)
    auditor_dept: str | None = Field(default=None, max_length=200)
    team_role: str | None = Field(default=None, max_length=64)
    qualification_degree: str | None = Field(default=None, max_length=200)
    approval_date: str | None = Field(default=None, max_length=20)
    audit_scopes: str | None = Field(default=None, max_length=1000)
    qualification_status: str | None = Field(default=None, max_length=64)


class AuditorCertificateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    auditor_id: int
    cert_title: str
    issuer: str
    issue_date: str
    expiry_date: str
    stored_file_id: int | None = None
    expiry_state: str = "NO_EXPIRY"
    days_remaining: int | None = None
    created_at: datetime


class AuditorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    factory_id: int | None = None
    full_name: str
    emp_code: str
    job_title: str
    auditor_dept: str
    team_role: str
    qualification_degree: str
    approval_date: str
    audit_scopes: str
    qualification_status: str
    certificates_count: int = 0
    created_at: datetime


class CertificateAlertOut(BaseModel):
    certificate_id: int
    auditor_id: int
    auditor_name: str
    cert_title: str
    issuer: str
    expiry_date: str
    expiry_state: str
    days_remaining: int | None = None
