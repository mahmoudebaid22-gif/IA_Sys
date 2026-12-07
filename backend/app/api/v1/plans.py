from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.api.deps import AuthenticatedUser, assert_in_scope, get_db, record_audit_event, require_permission
from backend.app.core.permissions import scope_allows
from backend.app.models.entities import AuditPlan, Factory
from backend.app.schemas.common import AuditPlanCreate, AuditPlanOut

router = APIRouter(prefix="/audit-plans", tags=["audit-plans"])


@router.get("", response_model=list[AuditPlanOut])
def list_audit_plans(
    current_user: AuthenticatedUser = Depends(require_permission("plan.view")),
    db: Session = Depends(get_db),
):
    rows = db.execute(select(AuditPlan).where(AuditPlan.organization_id == current_user.organization_id)).scalars().all()
    return [
        p
        for p in rows
        if scope_allows(
            user_org_id=current_user.organization_id,
            scope_mode=current_user.scope_mode,
            allowed_factory_ids=current_user.allowed_factory_ids,
            allowed_department_ids=current_user.allowed_department_ids,
            target_org_id=p.organization_id,
            target_factory_id=p.factory_id,
        )
    ]


@router.post("", response_model=AuditPlanOut, status_code=status.HTTP_201_CREATED)
def create_audit_plan(
    payload: AuditPlanCreate,
    current_user: AuthenticatedUser = Depends(require_permission("plan.edit")),
    db: Session = Depends(get_db),
):
    fac = db.get(Factory, payload.factory_id)
    if fac is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Factory not found.")
    assert_in_scope(current_user, target_org_id=fac.organization_id, target_factory_id=fac.id)

    plan = AuditPlan(
        organization_id=current_user.organization_id,
        factory_id=fac.id,
        year=payload.year,
        quarter=payload.quarter,
        status="OPEN",
    )
    db.add(plan)
    db.flush()
    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="CREATE_AUDIT_PLAN",
        entity_type="audit_plan",
        entity_id=plan.id,
        details={"year": plan.year, "quarter": plan.quarter},
    )
    db.commit()
    db.refresh(plan)
    return plan


@router.post("/{plan_id}/approve", response_model=AuditPlanOut)
def approve_audit_plan(
    plan_id: int,
    current_user: AuthenticatedUser = Depends(require_permission("plan.approve")),
    db: Session = Depends(get_db),
):
    plan = db.get(AuditPlan, plan_id)
    if plan is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Audit plan not found.")
    assert_in_scope(current_user, target_org_id=plan.organization_id, target_factory_id=plan.factory_id)

    plan.status = "APPROVED"
    plan.approved_at = datetime.now(timezone.utc)
    plan.approved_by_user_id = current_user.id
    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="APPROVE_AUDIT_PLAN",
        entity_type="audit_plan",
        entity_id=plan.id,
    )
    db.commit()
    db.refresh(plan)
    return plan
