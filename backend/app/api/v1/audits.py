import hashlib
import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from backend.app.api.deps import AuthenticatedUser, assert_in_scope, get_db, record_audit_event, require_permission
from backend.app.core.permissions import scope_allows
from backend.app.models.entities import Audit, AuditReopenLog, AuditSignature, Department
from backend.app.schemas.common import (
    AuditCreate,
    AuditDraftUpdate,
    AuditOut,
    AuditReopenRequest,
    AuditSignatureCreate,
    AuditSignatureOut,
)

router = APIRouter(prefix="/audits", tags=["audits"])


def _canonical_audit_hash(audit: Audit, form_code: str) -> str:
    payload = {
        "form_code": form_code,
        "audit_id": audit.id,
        "organization_id": audit.organization_id,
        "factory_id": audit.factory_id,
        "department_id": audit.department_id,
        "audit_number": audit.audit_number,
        "summary_notes": audit.summary_notes,
        "version": audit.version,
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


@router.get("", response_model=list[AuditOut])
def list_audits(
    current_user: AuthenticatedUser = Depends(require_permission("audit.view")),
    db: Session = Depends(get_db),
):
    rows = db.execute(select(Audit).where(Audit.organization_id == current_user.organization_id)).scalars().all()
    return [
        a
        for a in rows
        if scope_allows(
            user_org_id=current_user.organization_id,
            scope_mode=current_user.scope_mode,
            allowed_factory_ids=current_user.allowed_factory_ids,
            allowed_department_ids=current_user.allowed_department_ids,
            target_org_id=a.organization_id,
            target_factory_id=a.factory_id,
            target_department_id=a.department_id,
        )
    ]


@router.post("", response_model=AuditOut, status_code=status.HTTP_201_CREATED)
def create_audit(
    payload: AuditCreate,
    current_user: AuthenticatedUser = Depends(require_permission("audit.execute")),
    db: Session = Depends(get_db),
):
    dept = db.get(Department, payload.department_id)
    if dept is None or int(dept.factory_id) != int(payload.factory_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Department/Factory mismatch or not found.")
    assert_in_scope(
        current_user,
        target_org_id=dept.organization_id,
        target_factory_id=dept.factory_id,
        target_department_id=dept.id,
    )

    audit = Audit(
        organization_id=current_user.organization_id,
        factory_id=dept.factory_id,
        department_id=dept.id,
        plan_id=payload.plan_id,
        audit_number=payload.audit_number.strip(),
        status="DRAFT",
        summary_notes=payload.summary_notes,
        version=1,
    )
    db.add(audit)
    db.flush()
    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="CREATE_AUDIT",
        entity_type="audit",
        entity_id=audit.id,
        details={"audit_number": audit.audit_number},
    )
    db.commit()
    db.refresh(audit)
    return audit


@router.get("/{audit_id}", response_model=AuditOut)
def get_audit(
    audit_id: int,
    current_user: AuthenticatedUser = Depends(require_permission("audit.view")),
    db: Session = Depends(get_db),
):
    audit = db.get(Audit, audit_id)
    if audit is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Audit not found.")
    assert_in_scope(
        current_user,
        target_org_id=audit.organization_id,
        target_factory_id=audit.factory_id,
        target_department_id=audit.department_id,
    )
    return audit


@router.put("/{audit_id}/draft", response_model=AuditOut)
def update_audit_draft(
    audit_id: int,
    payload: AuditDraftUpdate,
    current_user: AuthenticatedUser = Depends(require_permission("audit.execute")),
    db: Session = Depends(get_db),
):
    audit = db.get(Audit, audit_id)
    if audit is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Audit not found.")
    assert_in_scope(
        current_user,
        target_org_id=audit.organization_id,
        target_factory_id=audit.factory_id,
        target_department_id=audit.department_id,
    )
    if audit.status == "CLOSED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Closed audit cannot be modified.")
    if int(audit.version) != int(payload.expected_version):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Version conflict: expected {payload.expected_version}, current is {audit.version}.",
        )

    audit.summary_notes = payload.summary_notes
    audit.version += 1
    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="UPDATE_AUDIT_DRAFT",
        entity_type="audit",
        entity_id=audit.id,
        details={"version": audit.version},
    )
    db.commit()
    db.refresh(audit)
    return audit


@router.post("/{audit_id}/signatures", response_model=AuditSignatureOut, status_code=status.HTTP_201_CREATED)
def sign_audit(
    audit_id: int,
    payload: AuditSignatureCreate,
    current_user: AuthenticatedUser = Depends(require_permission("audit.sign")),
    db: Session = Depends(get_db),
):
    """Sign an audit using strictly the authenticated session identity (never client-supplied signer_id)."""
    audit = db.get(Audit, audit_id)
    if audit is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Audit not found.")
    assert_in_scope(
        current_user,
        target_org_id=audit.organization_id,
        target_factory_id=audit.factory_id,
        target_department_id=audit.department_id,
    )
    if audit.status == "CLOSED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Closed audit cannot be signed.")

    p_hash = _canonical_audit_hash(audit, payload.form_code)
    existing = db.execute(
        select(AuditSignature).where(
            AuditSignature.audit_id == audit.id,
            AuditSignature.form_code == payload.form_code,
            AuditSignature.role_key == payload.role_key,
        )
    ).scalar_one_or_none()

    if existing:
        existing.signer_user_id = current_user.id
        existing.payload_hash = p_hash
        existing.signed_at = datetime.now(timezone.utc)
        sig = existing
    else:
        sig = AuditSignature(
            organization_id=audit.organization_id,
            audit_id=audit.id,
            form_code=payload.form_code,
            role_key=payload.role_key,
            signer_user_id=current_user.id,
            payload_hash=p_hash,
        )
        db.add(sig)
    db.flush()
    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="SIGN_AUDIT",
        entity_type="audit_signature",
        entity_id=sig.id,
        details={"audit_id": audit.id, "form_code": payload.form_code, "role_key": payload.role_key},
    )
    db.commit()
    db.refresh(sig)
    return sig


@router.post("/{audit_id}/close", response_model=AuditOut)
def close_audit(
    audit_id: int,
    current_user: AuthenticatedUser = Depends(require_permission("audit.close")),
    db: Session = Depends(get_db),
):
    audit = db.get(Audit, audit_id)
    if audit is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Audit not found.")
    assert_in_scope(
        current_user,
        target_org_id=audit.organization_id,
        target_factory_id=audit.factory_id,
        target_department_id=audit.department_id,
    )
    if audit.status == "CLOSED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Audit is already closed.")

    sigs = db.execute(select(AuditSignature).where(AuditSignature.audit_id == audit.id)).scalars().all()
    if not sigs:
        raise HTTPException(
            status_code=422,
            detail="At least one signature is required before closing an audit.",
        )

    audit.status = "CLOSED"
    audit.closed_at = datetime.now(timezone.utc)
    audit.version += 1
    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="CLOSE_AUDIT",
        entity_type="audit",
        entity_id=audit.id,
    )
    db.commit()
    db.refresh(audit)
    return audit


@router.post("/{audit_id}/reopen", response_model=AuditOut)
def reopen_audit(
    audit_id: int,
    payload: AuditReopenRequest,
    current_user: AuthenticatedUser = Depends(require_permission("audit.reopen")),
    db: Session = Depends(get_db),
):
    """Controlled reopen: requires audit.reopen permission + reason, invalidates old signatures, and logs history."""
    audit = db.get(Audit, audit_id)
    if audit is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Audit not found.")
    assert_in_scope(
        current_user,
        target_org_id=audit.organization_id,
        target_factory_id=audit.factory_id,
        target_department_id=audit.department_id,
    )
    if audit.status != "CLOSED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Only CLOSED audits can be reopened.")

    prev_ver = int(audit.version)
    db.add(
        AuditReopenLog(
            organization_id=audit.organization_id,
            audit_id=audit.id,
            reopened_by_user_id=current_user.id,
            reason=payload.reason.strip(),
            previous_version=prev_ver,
        )
    )
    # Invalidate prior signatures so re-closing requires fresh verification & sign-off
    db.execute(delete(AuditSignature).where(AuditSignature.audit_id == audit.id))
    audit.status = "REOPENED"
    audit.closed_at = None
    audit.version = prev_ver + 1

    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="REOPEN_AUDIT",
        entity_type="audit",
        entity_id=audit.id,
        details={"previous_version": prev_ver, "reason": payload.reason.strip()},
    )
    db.commit()
    db.refresh(audit)
    return audit
