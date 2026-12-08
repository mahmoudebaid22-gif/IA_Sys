from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.api.deps import (
    AuthenticatedUser,
    assert_in_scope,
    get_db,
    require_permission,
    user_in_scope,
)
from backend.app.models.entities import Audit, CapaAction, CapaActionItem
from backend.app.schemas.common import (
    CapaActionItemCreate,
    CapaActionItemOut,
    CapaActionItemUpdate,
    CapaCompleteExecution,
    CapaCreate,
    CapaOut,
    CapaUpdate,
    CapaVerify,
)
from backend.app.services.capa_service import (
    approve_capa_plan,
    close_capa,
    complete_capa_execution,
    create_capa_item,
    create_capa_record,
    escalate_overdue_capa_voe,
    submit_capa,
    update_capa_item,
    update_capa_record,
    verify_capa_voe,
)

router = APIRouter(prefix="/capa-actions", tags=["capa"])


def _get_scoped_capa(db: Session, capa_id: int, current_user: AuthenticatedUser) -> CapaAction:
    capa = db.get(CapaAction, capa_id)
    if capa is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="CAPA not found.")
    assert_in_scope(
        current_user,
        target_org_id=capa.organization_id,
        target_factory_id=capa.factory_id,
        target_department_id=capa.department_id,
    )
    return capa


@router.get("", response_model=list[CapaOut])
def list_capa_actions(
    current_user: AuthenticatedUser = Depends(require_permission("capa.view")),
    db: Session = Depends(get_db),
):
    rows = db.execute(select(CapaAction).where(CapaAction.organization_id == current_user.organization_id)).scalars().all()
    return [
        c
        for c in rows
        if user_in_scope(
            current_user,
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
    capa = create_capa_record(
        db,
        current_user=current_user,
        audit=audit,
        action_number=payload.action_number,
        description=payload.description,
        responsible_person=payload.responsible_person,
        owner_user_id=payload.owner_user_id,
        due_date=payload.due_date,
        initial_status=payload.initial_status,
    )
    db.commit()
    db.refresh(capa)
    return capa


@router.post("/escalate-overdue-voe")
def escalate_overdue_voe_endpoint(
    current_user: AuthenticatedUser = Depends(require_permission("capa.close")),
    db: Session = Depends(get_db),
):
    rows = db.execute(select(CapaAction).where(CapaAction.organization_id == current_user.organization_id)).scalars().all()
    scoped_ids = {
        c.id
        for c in rows
        if user_in_scope(
            current_user,
            target_org_id=c.organization_id,
            target_factory_id=c.factory_id,
            target_department_id=c.department_id,
        )
    }
    result = escalate_overdue_capa_voe(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        allowed_capa_ids=scoped_ids,
    )
    db.commit()
    return result


@router.patch("/{capa_id}", response_model=CapaOut)
def update_capa(
    capa_id: int,
    payload: CapaUpdate,
    current_user: AuthenticatedUser = Depends(require_permission("capa.manage")),
    db: Session = Depends(get_db),
):
    capa = _get_scoped_capa(db, capa_id, current_user)
    capa = update_capa_record(
        db,
        current_user=current_user,
        capa=capa,
        root_cause=payload.root_cause,
        corrective_action=payload.corrective_action,
        responsible_person=payload.responsible_person,
        owner_user_id=payload.owner_user_id,
        due_date=payload.due_date,
        voe_status=payload.voe_status,
        voe_notes=payload.voe_notes,
        new_status=payload.status,
    )
    db.commit()
    db.refresh(capa)
    return capa


@router.get("/{capa_id}/items", response_model=list[CapaActionItemOut])
def list_capa_items(
    capa_id: int,
    current_user: AuthenticatedUser = Depends(require_permission("capa.view")),
    db: Session = Depends(get_db),
):
    capa = _get_scoped_capa(db, capa_id, current_user)
    return (
        db.execute(
            select(CapaActionItem)
            .where(CapaActionItem.capa_id == capa.id)
            .order_by(CapaActionItem.id.asc())
        )
        .scalars()
        .all()
    )


@router.post("/{capa_id}/items", response_model=CapaActionItemOut, status_code=status.HTTP_201_CREATED)
def add_capa_item(
    capa_id: int,
    payload: CapaActionItemCreate,
    current_user: AuthenticatedUser = Depends(require_permission("capa.execute")),
    db: Session = Depends(get_db),
):
    capa = _get_scoped_capa(db, capa_id, current_user)
    item = create_capa_item(
        db,
        current_user=current_user,
        capa=capa,
        title=payload.title,
        assignee_user_id=payload.assignee_user_id,
        due_date=payload.due_date,
    )
    db.commit()
    db.refresh(item)
    return item


@router.patch("/{capa_id}/items/{item_id}", response_model=CapaActionItemOut)
def patch_capa_item(
    capa_id: int,
    item_id: int,
    payload: CapaActionItemUpdate,
    current_user: AuthenticatedUser = Depends(require_permission("capa.execute")),
    db: Session = Depends(get_db),
):
    capa = _get_scoped_capa(db, capa_id, current_user)
    item = db.get(CapaActionItem, item_id)
    if item is None or int(item.capa_id) != int(capa.id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="CAPA action item not found.")
    item = update_capa_item(
        db,
        current_user=current_user,
        capa=capa,
        item=item,
        title=payload.title,
        assignee_user_id=payload.assignee_user_id,
        due_date=payload.due_date,
        new_status=payload.status,
    )
    db.commit()
    db.refresh(item)
    return item


@router.post("/{capa_id}/submit", response_model=CapaOut)
def submit_capa_endpoint(
    capa_id: int,
    current_user: AuthenticatedUser = Depends(require_permission("capa.create")),
    db: Session = Depends(get_db),
):
    capa = _get_scoped_capa(db, capa_id, current_user)
    capa = submit_capa(db, current_user=current_user, capa=capa)
    db.commit()
    db.refresh(capa)
    return capa


@router.post("/{capa_id}/approve-plan", response_model=CapaOut)
def approve_capa_plan_endpoint(
    capa_id: int,
    current_user: AuthenticatedUser = Depends(require_permission("capa.approve_plan")),
    db: Session = Depends(get_db),
):
    capa = _get_scoped_capa(db, capa_id, current_user)
    capa = approve_capa_plan(db, current_user=current_user, capa=capa)
    db.commit()
    db.refresh(capa)
    return capa


@router.post("/{capa_id}/complete-execution", response_model=CapaOut)
def complete_capa_execution_endpoint(
    capa_id: int,
    payload: CapaCompleteExecution,
    current_user: AuthenticatedUser = Depends(require_permission("capa.execute")),
    db: Session = Depends(get_db),
):
    capa = _get_scoped_capa(db, capa_id, current_user)
    capa = complete_capa_execution(db, current_user=current_user, capa=capa, voe_due_date=payload.voe_due_date)
    db.commit()
    db.refresh(capa)
    return capa


@router.post("/{capa_id}/verify", response_model=CapaOut)
def verify_capa(
    capa_id: int,
    payload: CapaVerify,
    current_user: AuthenticatedUser = Depends(require_permission("capa.verify")),
    db: Session = Depends(get_db),
):
    capa = _get_scoped_capa(db, capa_id, current_user)
    capa = verify_capa_voe(
        db,
        current_user=current_user,
        capa=capa,
        voe_status=payload.voe_status,
        voe_notes=payload.voe_notes,
    )
    db.commit()
    db.refresh(capa)
    return capa


@router.post("/{capa_id}/close", response_model=CapaOut)
def close_capa_endpoint(
    capa_id: int,
    current_user: AuthenticatedUser = Depends(require_permission("capa.close")),
    db: Session = Depends(get_db),
):
    capa = _get_scoped_capa(db, capa_id, current_user)
    capa = close_capa(db, current_user=current_user, capa=capa)
    db.commit()
    db.refresh(capa)
    return capa
