"""Centralized CAPA Lifecycle Service — foreign-key bound, history-preserving, 6-state QMS v2 lifecycle."""

from datetime import date, datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.api.deps import AuthenticatedUser, record_audit_event
from backend.app.core.permissions import has_role_permission
from backend.app.models.entities import Audit, CapaAction, CapaActionItem, User
from backend.app.services.outbox import enqueue_notification

MIN_VOE_NOTES_LEN = 20

ALLOWED_CAPA_TRANSITIONS: dict[str, set[str]] = {
    "DRAFT": {"DRAFT", "OPEN", "CANCELLED"},
    "OPEN": {"OPEN", "IN_PROGRESS", "CLOSED", "CANCELLED"},
    "IN_PROGRESS": {"IN_PROGRESS", "PENDING_VERIFICATION", "CLOSED", "CANCELLED"},
    "PENDING_VERIFICATION": {"PENDING_VERIFICATION", "REOPENED", "CLOSED", "CANCELLED"},
    "REOPENED": {"REOPENED", "IN_PROGRESS", "CANCELLED"},
    "CLOSED": set(),       # Terminal: history preserved
    "CANCELLED": set(),    # Terminal: soft-cancelled instead of destructive delete
}


def _assert_capa_mutable(capa: CapaAction) -> None:
    if capa.status in ("CLOSED", "CANCELLED"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"CAPA in terminal status '{capa.status}' cannot be modified; history is preserved.",
        )


def _validate_org_user(db: Session, *, org_id: int, user_id: int | None, field_name: str) -> int | None:
    if user_id is None:
        return None
    u = db.get(User, int(user_id))
    if u is None or int(u.organization_id) != int(org_id):
        raise HTTPException(status_code=422, detail=f"Invalid {field_name} for this organization.")
    return int(u.id)


def create_capa_record(
    db: Session,
    *,
    current_user: AuthenticatedUser,
    audit: Audit,
    action_number: str,
    description: str,
    responsible_person: str = "",
    owner_user_id: int | None = None,
    due_date: str = "",
    initial_status: str = "OPEN",
) -> CapaAction:
    valid_owner_id = _validate_org_user(db, org_id=audit.organization_id, user_id=owner_user_id, field_name="owner_user_id")
    init_status = initial_status if initial_status in ("DRAFT", "OPEN") else "OPEN"
    init_voe = "NOT_APPLICABLE" if init_status == "DRAFT" else "PENDING"

    capa = CapaAction(
        organization_id=audit.organization_id,
        audit_id=audit.id,
        factory_id=audit.factory_id,
        department_id=audit.department_id,
        action_number=action_number.strip(),
        description=description.strip(),
        responsible_person=str(responsible_person or "").strip(),
        owner_user_id=valid_owner_id,
        due_date=str(due_date or "").strip(),
        voe_status=init_voe,
        status=init_status,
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
        details={"action_number": capa.action_number, "audit_id": audit.id, "status": capa.status},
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


def create_capa_item(
    db: Session,
    *,
    current_user: AuthenticatedUser,
    capa: CapaAction,
    title: str,
    assignee_user_id: int | None = None,
    due_date: str = "",
) -> CapaActionItem:
    _assert_capa_mutable(capa)
    valid_assignee = _validate_org_user(
        db, org_id=capa.organization_id, user_id=assignee_user_id, field_name="assignee_user_id"
    )
    item = CapaActionItem(
        organization_id=capa.organization_id,
        capa_id=capa.id,
        title=title.strip(),
        assignee_user_id=valid_assignee,
        due_date=str(due_date or "").strip(),
        status="OPEN",
    )
    db.add(item)
    db.flush()
    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="CREATE_CAPA_ITEM",
        entity_type="capa",
        entity_id=capa.id,
        details={"item_id": item.id, "title": item.title},
    )
    return item


def update_capa_item(
    db: Session,
    *,
    current_user: AuthenticatedUser,
    capa: CapaAction,
    item: CapaActionItem,
    title: str | None = None,
    assignee_user_id: int | None = None,
    due_date: str | None = None,
    new_status: str | None = None,
) -> CapaActionItem:
    _assert_capa_mutable(capa)
    if title is not None:
        item.title = title.strip()
    if assignee_user_id is not None:
        item.assignee_user_id = _validate_org_user(
            db, org_id=capa.organization_id, user_id=assignee_user_id, field_name="assignee_user_id"
        )
    if due_date is not None:
        item.due_date = due_date.strip()
    if new_status is not None:
        item.status = new_status
        if new_status == "DONE":
            item.completed_at = datetime.now(timezone.utc)
        else:
            item.completed_at = None

    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="UPDATE_CAPA_ITEM",
        entity_type="capa",
        entity_id=capa.id,
        details={"item_id": item.id, "status": item.status},
    )
    return item


def submit_capa(
    db: Session,
    *,
    current_user: AuthenticatedUser,
    capa: CapaAction,
) -> CapaAction:
    _assert_capa_mutable(capa)
    if capa.status != "DRAFT":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"CAPA can only be submitted from DRAFT (current: {capa.status}).",
        )
    if not str(capa.description or "").strip() or capa.owner_user_id is None:
        raise HTTPException(
            status_code=422,
            detail="Both description and owner_user_id are required to submit a CAPA.",
        )
    from_status = capa.status
    capa.status = "OPEN"
    capa.voe_status = "NOT_APPLICABLE"
    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="SUBMIT_CAPA",
        entity_type="capa",
        entity_id=capa.id,
        details={"from_status": from_status, "to_status": capa.status, "owner_user_id": capa.owner_user_id},
    )
    return capa


def approve_capa_plan(
    db: Session,
    *,
    current_user: AuthenticatedUser,
    capa: CapaAction,
) -> CapaAction:
    _assert_capa_mutable(capa)
    if capa.status not in ("OPEN", "REOPENED"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"CAPA plan can only be approved from OPEN or REOPENED (current: {capa.status}).",
        )
    if not str(capa.root_cause or "").strip():
        raise HTTPException(status_code=422, detail="root_cause is required before approving the CAPA plan.")

    items = (
        db.execute(select(CapaActionItem).where(CapaActionItem.capa_id == capa.id))
        .scalars()
        .all()
    )
    if len(items) < 1:
        raise HTTPException(status_code=422, detail="At least one action item is required before approving the CAPA plan.")

    from_status = capa.status
    capa.status = "IN_PROGRESS"
    capa.voe_status = "NOT_APPLICABLE"
    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="APPROVE_CAPA_PLAN",
        entity_type="capa",
        entity_id=capa.id,
        details={"from_status": from_status, "to_status": capa.status, "action_item_count": len(items)},
    )
    return capa


def complete_capa_execution(
    db: Session,
    *,
    current_user: AuthenticatedUser,
    capa: CapaAction,
    voe_due_date: str,
) -> CapaAction:
    _assert_capa_mutable(capa)
    if capa.status != "IN_PROGRESS":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"CAPA execution can only be completed from IN_PROGRESS (current: {capa.status}).",
        )
    items = (
        db.execute(select(CapaActionItem).where(CapaActionItem.capa_id == capa.id))
        .scalars()
        .all()
    )
    if not items or any(it.status != "DONE" for it in items):
        raise HTTPException(
            status_code=422,
            detail="All CAPA action items must be DONE before completing execution.",
        )

    clean_due = str(voe_due_date or "").strip()[:10]
    try:
        parsed_due = date.fromisoformat(clean_due)
    except ValueError:
        raise HTTPException(status_code=422, detail="voe_due_date must be a valid ISO date (YYYY-MM-DD).")
    today_utc = datetime.now(timezone.utc).date()
    if parsed_due <= today_utc:
        raise HTTPException(status_code=422, detail="voe_due_date must be a future date.")

    from_status = capa.status
    capa.status = "PENDING_VERIFICATION"
    capa.voe_status = "PENDING"
    capa.voe_due_date = clean_due
    capa.implemented_at = datetime.now(timezone.utc)
    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="COMPLETE_CAPA_EXECUTION",
        entity_type="capa",
        entity_id=capa.id,
        details={"from_status": from_status, "to_status": capa.status, "voe_due_date": clean_due},
    )
    return capa


def verify_capa_voe(
    db: Session,
    *,
    current_user: AuthenticatedUser,
    capa: CapaAction,
    voe_status: str,
    voe_notes: str,
) -> CapaAction:
    """Explicit Verification of Effectiveness (VoE) action — the ONLY path allowed to set EFFECTIVE/NOT_EFFECTIVE."""
    _assert_capa_mutable(capa)
    if not has_role_permission(current_user.role_key, "capa.verify"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Missing permission: capa.verify")
    if capa.owner_user_id is not None and int(current_user.id) == int(capa.owner_user_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Segregation of duties: CAPA owner cannot verify effectiveness of their own CAPA.",
        )
    if voe_status not in ("EFFECTIVE", "NOT_EFFECTIVE"):
        raise HTTPException(status_code=422, detail="voe_status must be EFFECTIVE or NOT_EFFECTIVE.")

    clean_notes = str(voe_notes or "").strip()
    if len(clean_notes) < MIN_VOE_NOTES_LEN:
        raise HTTPException(
            status_code=422,
            detail=f"voe_notes is required and must be at least {MIN_VOE_NOTES_LEN} characters.",
        )

    from_status = capa.status
    capa.voe_status = voe_status
    capa.voe_notes = clean_notes
    capa.voe_verified_by_user_id = current_user.id
    capa.voe_verified_at = datetime.now(timezone.utc)

    if voe_status == "NOT_EFFECTIVE":
        capa.status = "REOPENED"
        capa.reopen_count = int(capa.reopen_count or 0) + 1

    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="VERIFY_CAPA_VOE",
        entity_type="capa",
        entity_id=capa.id,
        details={
            "from_status": from_status,
            "to_status": capa.status,
            "voe_status": capa.voe_status,
            "reopen_count": capa.reopen_count,
            "voe_notes": capa.voe_notes,
        },
    )
    return capa


def close_capa(
    db: Session,
    *,
    current_user: AuthenticatedUser,
    capa: CapaAction,
) -> CapaAction:
    _assert_capa_mutable(capa)
    if not has_role_permission(current_user.role_key, "capa.close"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Missing permission: capa.close")
    if capa.status in ("DRAFT", "REOPENED"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"CAPA cannot be closed from status '{capa.status}'.",
        )
    if (
        capa.voe_status != "EFFECTIVE"
        or capa.voe_verified_by_user_id is None
        or capa.voe_verified_at is None
        or len(str(capa.voe_notes or "").strip()) < MIN_VOE_NOTES_LEN
    ):
        raise HTTPException(
            status_code=422,
            detail=(
                f"CAPA cannot be closed while VoE status is '{capa.voe_status}'; "
                "explicit EFFECTIVE verification with notes is required first."
            ),
        )

    from_status = capa.status
    capa.status = "CLOSED"
    capa.closed_at = datetime.now(timezone.utc)

    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="CLOSE_CAPA",
        entity_type="capa",
        entity_id=capa.id,
        details={"from_status": from_status, "to_status": capa.status, "voe_status": capa.voe_status},
    )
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


def update_capa_record(
    db: Session,
    *,
    current_user: AuthenticatedUser,
    capa: CapaAction,
    root_cause: str | None = None,
    corrective_action: str | None = None,
    responsible_person: str | None = None,
    owner_user_id: int | None = None,
    due_date: str | None = None,
    voe_status: str | None = None,
    voe_notes: str | None = None,
    new_status: str | None = None,
) -> CapaAction:
    _assert_capa_mutable(capa)

    if voe_status is not None:
        raise HTTPException(
            status_code=422,
            detail="VoE status cannot be modified via PATCH; use POST /api/v1/capa-actions/{id}/verify.",
        )

    if new_status is not None:
        if new_status not in ALLOWED_CAPA_TRANSITIONS.get(capa.status, set()):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Invalid CAPA transition: {capa.status} -> {new_status}.",
            )
        if new_status == "CLOSED" and not has_role_permission(current_user.role_key, "capa.close"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Missing permission: capa.close")
        if new_status == "CANCELLED" and not has_role_permission(current_user.role_key, "capa.verify"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Missing permission: capa.verify")

    effective_rc = root_cause if root_cause is not None else capa.root_cause
    effective_ca = corrective_action if corrective_action is not None else capa.corrective_action

    if new_status == "CLOSED":
        if not str(effective_rc or "").strip() or not str(effective_ca or "").strip():
            raise HTTPException(
                status_code=422,
                detail="Both root_cause and corrective_action are required before closing a CAPA.",
            )
        if (
            capa.voe_status != "EFFECTIVE"
            or capa.voe_verified_by_user_id is None
            or capa.voe_verified_at is None
            or len(str(capa.voe_notes or "").strip()) < MIN_VOE_NOTES_LEN
        ):
            raise HTTPException(
                status_code=422,
                detail=(
                    f"CAPA cannot be closed while VoE status is '{capa.voe_status}'; "
                    "explicit EFFECTIVE verification with notes is required first."
                ),
            )

    if root_cause is not None:
        capa.root_cause = root_cause
    if corrective_action is not None:
        capa.corrective_action = corrective_action
    if responsible_person is not None:
        capa.responsible_person = responsible_person.strip()
    if owner_user_id is not None:
        capa.owner_user_id = _validate_org_user(
            db, org_id=capa.organization_id, user_id=owner_user_id, field_name="owner_user_id"
        )
    if due_date is not None:
        capa.due_date = due_date.strip()
    if voe_notes is not None:
        capa.voe_notes = voe_notes.strip()
    if new_status is not None:
        capa.status = new_status
        if new_status == "CLOSED":
            capa.closed_at = datetime.now(timezone.utc)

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


def escalate_overdue_capa_voe(
    db: Session,
    *,
    organization_id: int,
    actor_user_id: int | None = None,
    allowed_capa_ids: set[int] | None = None,
    as_of_date: date | None = None,
) -> dict:
    """
    Scan PENDING_VERIFICATION CAPAs whose voe_due_date has passed and enqueue idempotent
    escalation alerts to quality_manager(s) without modifying CAPA status or voe_status.
    """
    today = as_of_date or datetime.now(timezone.utc).date()
    today_iso = today.isoformat()

    candidates = (
        db.execute(
            select(CapaAction).where(
                CapaAction.organization_id == organization_id,
                CapaAction.status == "PENDING_VERIFICATION",
                CapaAction.voe_status == "PENDING",
            )
        )
        .scalars()
        .all()
    )

    qm_emails = [
        str(u.email).strip().lower()
        for u in db.execute(
            select(User).where(
                User.organization_id == organization_id,
                User.role_key == "quality_manager",
                User.is_active.is_(True),
            )
        )
        .scalars()
        .all()
        if str(u.email or "").strip()
    ]
    if not qm_emails:
        qm_emails = [
            str(u.email).strip().lower()
            for u in db.execute(
                select(User).where(
                    User.organization_id == organization_id,
                    User.role_key == "admin",
                    User.is_active.is_(True),
                )
            )
            .scalars()
            .all()
            if str(u.email or "").strip()
        ]
    if not qm_emails:
        qm_emails = ["qms-alerts@example.local"]

    escalated: list[dict] = []
    for capa in candidates:
        if allowed_capa_ids is not None and capa.id not in allowed_capa_ids:
            continue
        due_str = str(capa.voe_due_date or "").strip()[:10]
        if not due_str:
            continue
        try:
            due_dt = date.fromisoformat(due_str)
        except ValueError:
            continue
        if due_dt >= today:
            continue

        days_overdue = (today - due_dt).days
        for email in qm_emails:
            enqueue_notification(
                db,
                organization_id=organization_id,
                event_type="CAPA_VOE_OVERDUE",
                recipient_email=email,
                subject=f"Overdue CAPA VoE: {capa.action_number} ({days_overdue}d overdue)",
                body_html=(
                    f"<p>CAPA <strong>{capa.action_number}</strong> has been awaiting Verification of "
                    f"Effectiveness since due date {due_str} ({days_overdue} days overdue). "
                    f"Status remains PENDING_VERIFICATION until explicitly verified.</p>"
                ),
                idempotency_key=f"capa_voe_overdue:{capa.id}:{today_iso}:{email}",
            )

        record_audit_event(
            db,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="ESCALATE_CAPA_VOE_OVERDUE",
            entity_type="capa",
            entity_id=capa.id,
            details={"voe_due_date": due_str, "days_overdue": days_overdue, "notified_emails": qm_emails},
        )
        escalated.append(
            {
                "capa_id": capa.id,
                "action_number": capa.action_number,
                "voe_due_date": due_str,
                "days_overdue": days_overdue,
                "notified_emails": qm_emails,
            }
        )

    return {
        "checked_date": today_iso,
        "overdue_count": len(escalated),
        "escalated": escalated,
    }
