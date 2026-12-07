from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.api.deps import AuthenticatedUser, assert_in_scope, get_db, record_audit_event, require_permission
from backend.app.core.permissions import scope_allows
from backend.app.models.entities import Department, Factory
from backend.app.schemas.common import DepartmentCreate, DepartmentOut, FactoryCreate, FactoryOut

router = APIRouter(tags=["organization"])


@router.get("/factories", response_model=list[FactoryOut])
def list_factories(
    current_user: AuthenticatedUser = Depends(require_permission("org.view")),
    db: Session = Depends(get_db),
):
    rows = db.execute(select(Factory).where(Factory.organization_id == current_user.organization_id)).scalars().all()
    return [
        f
        for f in rows
        if scope_allows(
            user_org_id=current_user.organization_id,
            scope_mode=current_user.scope_mode,
            allowed_factory_ids=current_user.allowed_factory_ids,
            allowed_department_ids=current_user.allowed_department_ids,
            target_org_id=f.organization_id,
            target_factory_id=f.id,
        )
    ]


@router.post("/factories", response_model=FactoryOut, status_code=status.HTTP_201_CREATED)
def create_factory(
    payload: FactoryCreate,
    current_user: AuthenticatedUser = Depends(require_permission("org.manage")),
    db: Session = Depends(get_db),
):
    fac = Factory(
        organization_id=current_user.organization_id,
        code=payload.code.strip(),
        name=payload.name.strip(),
    )
    db.add(fac)
    db.flush()
    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="CREATE_FACTORY",
        entity_type="factory",
        entity_id=fac.id,
        details={"code": fac.code},
    )
    db.commit()
    db.refresh(fac)
    return fac


@router.get("/departments", response_model=list[DepartmentOut])
def list_departments(
    current_user: AuthenticatedUser = Depends(require_permission("org.view")),
    db: Session = Depends(get_db),
):
    rows = db.execute(select(Department).where(Department.organization_id == current_user.organization_id)).scalars().all()
    return [
        d
        for d in rows
        if scope_allows(
            user_org_id=current_user.organization_id,
            scope_mode=current_user.scope_mode,
            allowed_factory_ids=current_user.allowed_factory_ids,
            allowed_department_ids=current_user.allowed_department_ids,
            target_org_id=d.organization_id,
            target_factory_id=d.factory_id,
            target_department_id=d.id,
        )
    ]


@router.post("/departments", response_model=DepartmentOut, status_code=status.HTTP_201_CREATED)
def create_department(
    payload: DepartmentCreate,
    current_user: AuthenticatedUser = Depends(require_permission("org.manage")),
    db: Session = Depends(get_db),
):
    fac = db.get(Factory, payload.factory_id)
    if fac is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Factory not found.")
    assert_in_scope(current_user, target_org_id=fac.organization_id, target_factory_id=fac.id)

    dept = Department(
        organization_id=current_user.organization_id,
        factory_id=fac.id,
        name=payload.name.strip(),
    )
    db.add(dept)
    db.flush()
    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="CREATE_DEPARTMENT",
        entity_type="department",
        entity_id=dept.id,
        details={"factory_id": fac.id},
    )
    db.commit()
    db.refresh(dept)
    return dept
