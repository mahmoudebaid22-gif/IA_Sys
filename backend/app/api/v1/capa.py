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
from backend.app.models.entities import Audit, CapaAction
from backend.app.schemas.common import CapaCreate, CapaOut, CapaUpdate, CapaVerify
from backend.app.services.capa_service import create_capa_record, update_capa_record, verify_capa_voe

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
        due_date=payload.due_date,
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
    capa = update_capa_record(
        db,
        current_user=current_user,
        capa=capa,
        root_cause=payload.root_cause,
        corrective_action=payload.corrective_action,
        responsible_person=payload.responsible_person,
        due_date=payload.due_date,
        voe_status=payload.voe_status,
        voe_notes=payload.voe_notes,
        new_status=payload.status,
    )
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
    capa = db.get(CapaAction, capa_id)
    if capa is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="CAPA not found.")
    assert_in_scope(
        current_user,
        target_org_id=capa.organization_id,
        target_factory_id=capa.factory_id,
        target_department_id=capa.department_id,
    )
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
