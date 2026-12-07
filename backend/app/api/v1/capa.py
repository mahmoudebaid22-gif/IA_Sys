from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.api.deps import AuthenticatedUser, assert_in_scope, get_db, record_audit_event, require_permission
from backend.app.core.permissions import scope_allows
from backend.app.models.entities import Audit, CapaAction
from backend.app.schemas.common import CapaCreate, CapaOut, CapaUpdate
from backend.app.services.outbox import enqueue_notification

router = APIRouter(prefix="/capa-actions", tags=["capa"])


@router.get("", response_model=list[CapaOut])
def list_capa_actions(
    current_user: AuthenticatedUser = Depends(require_permission("capa.view")),
    db: Session = Depends(get_db),
):
    rows = db.execute(select(CapaAction).where(CapaAction.organization_id == current_user.organization_id)).scalars().all()
    return [
        c
        for c in rows
        if scope_allows(
            user_org_id=current_user.organization_id,
            scope_mode=current_user.scope_mode,
            allowed_factory_ids=current_user.allowed_factory_ids,
            allowed_department_ids=current_user.allowed_department_ids,
            target_org_id=c.organization_id,
            target_factory_id=c.factory_id,
            target_department_id=c.department_id,
        )
    ]


@router.post("", response_model=CapaOut, status_code=status.HTTP_201_CREATED)
def create_capa(
    payload: CapaCreate,
    current_user: AuthenticatedUser = Depends(require_permission("capa.manage")),
    db: Session = Depends(get_db),
):
    audit = db.get(Audit, payload.audit_id)
    if audit is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Audit not found.")
    assert_in_scope(
        current_user,
        target_org_id=audit.organization_id,
        target_factory_id=audit.factory_id,
        target_department_id=audit.department_id,
    )

    capa = CapaAction(
        organization_id=audit.organization_id,
        audit_id=audit.id,
        factory_id=audit.factory_id,
        department_id=audit.department_id,
        action_number=payload.action_number.strip(),
        description=payload.description.strip(),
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
        details={"action_number": capa.action_number},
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
    db.commit()
    db.refresh(capa)
    return capa


@router.patch("/{capa_id}", response_model=CapaOut)
def update_capa(
    capa_id: int,
    payload: CapaUpdate,
    current_user: AuthenticatedUser = Depends(require_permission("capa.manage")),
    db: Session = Depends(get_db),
):
    capa = db.get(CapaAction, capa_id)
    if capa is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="CAPA not found.")
    assert_in_scope(
        current_user,
        target_org_id=capa.organization_id,
        target_factory_id=capa.factory_id,
        target_department_id=capa.department_id,
    )

    if payload.status == "CLOSED":
        from backend.app.core.permissions import has_role_permission

        if not has_role_permission(current_user.role_key, "capa.verify"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Missing permission: capa.verify")

    if payload.root_cause is not None:
        capa.root_cause = payload.root_cause
    if payload.corrective_action is not None:
        capa.corrective_action = payload.corrective_action
    if payload.status is not None:
        capa.status = payload.status

    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="UPDATE_CAPA",
        entity_type="capa",
        entity_id=capa.id,
        details={"status": capa.status},
    )
    db.commit()
    db.refresh(capa)
    return capa
