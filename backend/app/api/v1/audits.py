from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.api.deps import (
    AuthenticatedUser,
    assert_in_scope,
    get_db,
    record_audit_event,
    require_permission,
    user_in_scope,
)
from backend.app.models.entities import (
    Audit,
    AuditPlan,
    AuditPlanItem,
    AuditReopenLog,
    AuditSignature,
    AuditSignatureHistory,
    Department,
)
from backend.app.schemas.common import (
    AuditCreate,
    AuditDraftUpdate,
    AuditOut,
    AuditReopenLogOut,
    AuditReopenRequest,
    AuditSignatureCreate,
    AuditSignatureHistoryOut,
    AuditSignatureOut,
    AuditSignatureStatusOut,
)
from backend.app.services.audit_workflow import (
    assert_audit_mutable,
    build_canonical_audit_snapshot,
    compute_canonical_hash,
    get_signature_status,
    transition_close_atomic,
    transition_reopen_atomic,
    validate_transition,
)
from backend.app.services.signature_rules import assert_can_sign, record_sign_denied

router = APIRouter(prefix="/audits", tags=["audits"])


@router.get("", response_model=list[AuditOut])
def list_audits(
    current_user: AuthenticatedUser = Depends(require_permission("audit.view")),
    db: Session = Depends(get_db),
):
    rows = db.execute(select(Audit).where(Audit.organization_id == current_user.organization_id)).scalars().all()
    return [
        a
        for a in rows
        if user_in_scope(
            current_user,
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
    if payload.plan_id is not None:
        plan = db.get(AuditPlan, payload.plan_id)
        if (
            plan is None
            or int(plan.organization_id) != int(current_user.organization_id)
            or int(plan.factory_id) != int(dept.factory_id)
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Audit plan is missing or outside the authorized organization/factory scope.",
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
    assert_audit_mutable(db, audit)
    if int(audit.version) != int(payload.expected_version):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Version conflict: expected {payload.expected_version}, current is {audit.version}.",
        )

    if audit.status == "DRAFT":
        validate_transition(audit.status, "IN_PROGRESS")
        audit.status = "IN_PROGRESS"
    audit.summary_notes = payload.summary_notes
    audit.version += 1
    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="UPDATE_AUDIT_DRAFT",
        entity_type="audit",
        entity_id=audit.id,
        details={"version": audit.version, "status": audit.status},
    )
    db.commit()
    db.refresh(audit)
    return audit


@router.get("/{audit_id}/signatures", response_model=list[AuditSignatureOut])
def list_audit_signatures(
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
    rows = (
        db.execute(select(AuditSignature).where(AuditSignature.audit_id == audit.id).order_by(AuditSignature.id.asc()))
        .scalars()
        .all()
    )
    return list(rows)


@router.get("/{audit_id}/signature-status", response_model=AuditSignatureStatusOut)
def read_audit_signature_status(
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
    return get_signature_status(db, audit.id)


@router.post("/{audit_id}/signatures", response_model=AuditSignatureOut, status_code=status.HTTP_201_CREATED)
def sign_audit(
    audit_id: int,
    payload: AuditSignatureCreate,
    current_user: AuthenticatedUser = Depends(require_permission("audit.sign")),
    db: Session = Depends(get_db),
):
    """Sign an audit using strictly the authenticated session identity and canonical snapshot hash."""
    audit = db.get(Audit, audit_id)
    if audit is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Audit not found.")
    assert_can_sign(db, current_user, audit, payload.role_key, form_code=payload.form_code)
    validate_transition(audit.status, "PENDING_SIGNATURES")

    snapshot = build_canonical_audit_snapshot(db, audit, payload.form_code)
    p_hash = compute_canonical_hash(snapshot)
    sig = AuditSignature(
        organization_id=audit.organization_id,
        audit_id=audit.id,
        form_code=payload.form_code,
        role_key=payload.role_key,
        signer_user_id=current_user.id,
        payload_hash=p_hash,
    )
    db.add(sig)
    audit.status = "PENDING_SIGNATURES"
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        record_sign_denied(
            db,
            user=current_user,
            audit=audit,
            role_key=payload.role_key,
            form_code=payload.form_code,
            reason="SLOT_ALREADY_SIGNED",
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Signature slot is already signed; reopen the audit to replace signatures.",
        )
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
    audit = transition_close_atomic(db, audit)
    # Sync any linked distribution plan row to COMPLETED with actual_date
    linked_items = (
        db.execute(select(AuditPlanItem).where(AuditPlanItem.linked_audit_id == audit.id)).scalars().all()
    )
    today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    for p_item in linked_items:
        p_item.status = "COMPLETED"
        if not p_item.actual_date:
            p_item.actual_date = today_iso
    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="CLOSE_AUDIT",
        entity_type="audit",
        entity_id=audit.id,
        details={"version": audit.version},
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
    prev_ver = int(audit.version)
    audit = transition_reopen_atomic(db, audit, actor_user_id=current_user.id, reason=payload.reason)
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


@router.get("/{audit_id}/reopen-logs", response_model=list[AuditReopenLogOut])
def list_reopen_logs(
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
    rows = (
        db.execute(select(AuditReopenLog).where(AuditReopenLog.audit_id == audit.id).order_by(AuditReopenLog.id.asc()))
        .scalars()
        .all()
    )
    return list(rows)


@router.get("/{audit_id}/signature-history", response_model=list[AuditSignatureHistoryOut])
def list_signature_history(
    audit_id: int,
    current_user: AuthenticatedUser = Depends(require_permission("audit_log.view")),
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
    rows = (
        db.execute(
            select(AuditSignatureHistory)
            .where(
                AuditSignatureHistory.organization_id == current_user.organization_id,
                AuditSignatureHistory.audit_id == audit.id,
            )
            .order_by(AuditSignatureHistory.id.asc())
        )
        .scalars()
        .all()
    )
    return list(rows)
