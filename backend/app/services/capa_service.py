"""Centralized CAPA Lifecycle Service — foreign-key bound, history-preserving (never deletes CAPA history)."""

from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from backend.app.api.deps import AuthenticatedUser, record_audit_event
from backend.app.core.permissions import has_role_permission
from backend.app.models.entities import Audit, CapaAction
from backend.app.services.outbox import enqueue_notification

ALLOWED_CAPA_TRANSITIONS: dict[str, set[str]] = {
    "OPEN": {"OPEN", "IN_PROGRESS", "CLOSED", "CANCELLED"},
    "IN_PROGRESS": {"IN_PROGRESS", "CLOSED", "CANCELLED"},
    "CLOSED": set(),       # Terminal: history preserved
    "CANCELLED": set(),    # Terminal: soft-cancelled instead of destructive delete
}


def create_capa_record(
    db: Session,
    *,
    current_user: AuthenticatedUser,
    audit: Audit,
    action_number: str,
    description: str,
    responsible_person: str = "",
    due_date: str = "",
) -> CapaAction:
    capa = CapaAction(
        organization_id=audit.organization_id,
        audit_id=audit.id,
        factory_id=audit.factory_id,
        department_id=audit.department_id,
        action_number=action_number.strip(),
        description=description.strip(),
        responsible_person=str(responsible_person or "").strip(),
        due_date=str(due_date or "").strip(),
        voe_status="PENDING",
        status="OPEN",
    )
    db.add(capa)
    db.flush()
    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="CREATE_CAPA",
        entity_type="capa",
        entity_id=capa.id,
        details={"action_number": capa.action_number, "audit_id": audit.id},
    )
    enqueue_notification(
        db,
        organization_id=current_user.organization_id,
        event_type="CAPA_CREATED",
        recipient_email=current_user.email or "qms-alerts@example.local",
        subject=f"CAPA Created: {capa.action_number}",
        body_html=f"<p>Action {capa.action_number} registered for audit #{audit.id}.</p>",
        idempotency_key=f"capa_created:{capa.id}",
    )
    return capa


def update_capa_record(
    db: Session,
    *,
    current_user: AuthenticatedUser,
    capa: CapaAction,
    root_cause: str | None = None,
    corrective_action: str | None = None,
    responsible_person: str | None = None,
    due_date: str | None = None,
    voe_status: str | None = None,
    voe_notes: str | None = None,
    new_status: str | None = None,
) -> CapaAction:
    if capa.status in ("CLOSED", "CANCELLED"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"CAPA in terminal status '{capa.status}' cannot be modified; history is preserved.",
        )

    if voe_status is not None and voe_status in ("EFFECTIVE", "NOT_EFFECTIVE"):
        if not has_role_permission(current_user.role_key, "capa.verify"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Missing permission: capa.verify")

    if new_status is not None:
        if new_status not in ALLOWED_CAPA_TRANSITIONS.get(capa.status, set()):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Invalid CAPA transition: {capa.status} -> {new_status}.",
            )
        if new_status in ("CLOSED", "CANCELLED") and not has_role_permission(current_user.role_key, "capa.verify"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Missing permission: capa.verify")

    effective_rc = root_cause if root_cause is not None else capa.root_cause
    effective_ca = corrective_action if corrective_action is not None else capa.corrective_action

    if new_status == "CLOSED":
        if not str(effective_rc or "").strip() or not str(effective_ca or "").strip():
            raise HTTPException(
                status_code=422,
                detail="Both root_cause and corrective_action are required before closing a CAPA.",
            )

    if root_cause is not None:
        capa.root_cause = root_cause
    if corrective_action is not None:
        capa.corrective_action = corrective_action
    if responsible_person is not None:
        capa.responsible_person = responsible_person.strip()
    if due_date is not None:
        capa.due_date = due_date.strip()
    if voe_notes is not None:
        capa.voe_notes = voe_notes.strip()
    if voe_status is not None:
        capa.voe_status = voe_status
        if voe_status in ("EFFECTIVE", "NOT_EFFECTIVE"):
            capa.voe_verified_by_user_id = current_user.id
            capa.voe_verified_at = datetime.now(timezone.utc)
    if new_status is not None:
        capa.status = new_status
        if new_status == "CLOSED":
            capa.closed_at = datetime.now(timezone.utc)
            if capa.voe_status == "PENDING":
                capa.voe_status = "EFFECTIVE"
                capa.voe_verified_by_user_id = current_user.id
                capa.voe_verified_at = capa.closed_at

    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="UPDATE_CAPA",
        entity_type="capa",
        entity_id=capa.id,
        details={"status": capa.status, "voe_status": capa.voe_status, "due_date": capa.due_date},
    )

    if new_status == "CLOSED":
        enqueue_notification(
            db,
            organization_id=current_user.organization_id,
            event_type="CAPA_CLOSED",
            recipient_email=current_user.email or "qms-alerts@example.local",
            subject=f"CAPA Verified & Closed: {capa.action_number}",
            body_html=f"<p>Action {capa.action_number} has been verified and closed.</p>",
            idempotency_key=f"capa_closed:{capa.id}",
        )

    return capa
