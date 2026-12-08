from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.api.deps import (
    AuthenticatedUser,
    assert_in_scope,
    get_db,
    record_audit_event,
    require_permission,
    user_in_scope,
)
from backend.app.models.entities import Audit, AuditPlan, AuditPlanItem, Department, Factory
from backend.app.schemas.common import (
    AuditOut,
    AuditPlanCreate,
    AuditPlanItemCreate,
    AuditPlanItemOut,
    AuditPlanItemUpdate,
    AuditPlanOut,
)

router = APIRouter(prefix="/audit-plans", tags=["audit-plans"])


@router.get("", response_model=list[AuditPlanOut])
def list_audit_plans(
    current_user: AuthenticatedUser = Depends(require_permission("plan.view")),
    db: Session = Depends(get_db),
):
    rows = (
        db.execute(
            select(AuditPlan)
            .where(AuditPlan.organization_id == current_user.organization_id)
            .order_by(AuditPlan.year.desc(), AuditPlan.id.desc())
        )
        .scalars()
        .all()
    )
    return [
        p
        for p in rows
        if user_in_scope(
            current_user,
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


@router.get("/{plan_id}/items", response_model=list[AuditPlanItemOut])
def list_plan_items(
    plan_id: int,
    current_user: AuthenticatedUser = Depends(require_permission("plan.view")),
    db: Session = Depends(get_db),
):
    plan = db.get(AuditPlan, plan_id)
    if plan is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Audit plan not found.")
    assert_in_scope(current_user, target_org_id=plan.organization_id, target_factory_id=plan.factory_id)

    rows = (
        db.execute(
            select(AuditPlanItem)
            .where(
                AuditPlanItem.organization_id == plan.organization_id,
                AuditPlanItem.plan_id == plan.id,
            )
            .order_by(AuditPlanItem.planned_date.asc(), AuditPlanItem.id.asc())
        )
        .scalars()
        .all()
    )
    return [
        it
        for it in rows
        if user_in_scope(
            current_user,
            target_org_id=it.organization_id,
            target_factory_id=it.factory_id,
            target_department_id=it.department_id,
        )
    ]


@router.post("/{plan_id}/items", response_model=AuditPlanItemOut, status_code=status.HTTP_201_CREATED)
def create_plan_item(
    plan_id: int,
    payload: AuditPlanItemCreate,
    current_user: AuthenticatedUser = Depends(require_permission("plan.edit")),
    db: Session = Depends(get_db),
):
    plan = db.get(AuditPlan, plan_id)
    if plan is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Audit plan not found.")
    assert_in_scope(current_user, target_org_id=plan.organization_id, target_factory_id=plan.factory_id)
    if plan.status == "APPROVED":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot add plan items to an APPROVED plan.",
        )

    dept = db.get(Department, payload.department_id)
    if dept is None or int(dept.factory_id) != int(plan.factory_id) or int(dept.organization_id) != int(plan.organization_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Department not found in the plan's factory.",
        )
    assert_in_scope(
        current_user,
        target_org_id=dept.organization_id,
        target_factory_id=dept.factory_id,
        target_department_id=dept.id,
    )

    item = AuditPlanItem(
        organization_id=plan.organization_id,
        plan_id=plan.id,
        factory_id=plan.factory_id,
        department_id=dept.id,
        auditor_name=payload.auditor_name.strip(),
        auditor_dept=payload.auditor_dept.strip(),
        audit_number=payload.audit_number.strip(),
        planned_date=payload.planned_date.strip(),
        status="PLANNED",
        notes=payload.notes.strip(),
    )
    db.add(item)
    db.flush()
    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="CREATE_PLAN_ITEM",
        entity_type="audit_plan_item",
        entity_id=item.id,
        details={"plan_id": plan.id, "department_id": dept.id, "audit_number": item.audit_number},
    )
    db.commit()
    db.refresh(item)
    return item


@router.patch("/{plan_id}/items/{item_id}", response_model=AuditPlanItemOut)
def update_plan_item(
    plan_id: int,
    item_id: int,
    payload: AuditPlanItemUpdate,
    current_user: AuthenticatedUser = Depends(require_permission("plan.edit")),
    db: Session = Depends(get_db),
):
    item = db.get(AuditPlanItem, item_id)
    if item is None or int(item.plan_id) != int(plan_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plan item not found.")
    assert_in_scope(
        current_user,
        target_org_id=item.organization_id,
        target_factory_id=item.factory_id,
        target_department_id=item.department_id,
    )
    plan = db.get(AuditPlan, item.plan_id)
    if plan and plan.status == "APPROVED":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot modify plan items of an APPROVED plan.",
        )

    if payload.auditor_name is not None:
        item.auditor_name = payload.auditor_name.strip()
    if payload.auditor_dept is not None:
        item.auditor_dept = payload.auditor_dept.strip()
    if payload.audit_number is not None:
        item.audit_number = payload.audit_number.strip()
    if payload.planned_date is not None:
        item.planned_date = payload.planned_date.strip()
    if payload.actual_date is not None:
        item.actual_date = payload.actual_date.strip()
    if payload.status is not None:
        item.status = payload.status
    if payload.notes is not None:
        item.notes = payload.notes.strip()

    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="UPDATE_PLAN_ITEM",
        entity_type="audit_plan_item",
        entity_id=item.id,
        details={"status": item.status, "planned_date": item.planned_date},
    )
    db.commit()
    db.refresh(item)
    return item


@router.delete("/{plan_id}/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_plan_item(
    plan_id: int,
    item_id: int,
    current_user: AuthenticatedUser = Depends(require_permission("plan.edit")),
    db: Session = Depends(get_db),
):
    item = db.get(AuditPlanItem, item_id)
    if item is None or int(item.plan_id) != int(plan_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plan item not found.")
    assert_in_scope(
        current_user,
        target_org_id=item.organization_id,
        target_factory_id=item.factory_id,
        target_department_id=item.department_id,
    )
    plan = db.get(AuditPlan, plan_id)
    if plan and plan.status == "APPROVED":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot delete plan items from an APPROVED plan.",
        )
    if item.linked_audit_id is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot delete a plan item that is already linked to an audit.",
        )

    db.delete(item)
    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="DELETE_PLAN_ITEM",
        entity_type="audit_plan_item",
        entity_id=item_id,
        details={"plan_id": plan_id},
    )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{plan_id}/items/{item_id}/start-audit", response_model=AuditOut, status_code=status.HTTP_201_CREATED)
def start_audit_from_plan_item(
    plan_id: int,
    item_id: int,
    current_user: AuthenticatedUser = Depends(require_permission("audit.execute")),
    db: Session = Depends(get_db),
):
    """Launch an Audit directly from a distribution plan row and link them atomically."""
    item = db.get(AuditPlanItem, item_id)
    if item is None or int(item.plan_id) != int(plan_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plan item not found.")
    assert_in_scope(
        current_user,
        target_org_id=item.organization_id,
        target_factory_id=item.factory_id,
        target_department_id=item.department_id,
    )
    if item.linked_audit_id is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Plan item is already linked to audit #{item.linked_audit_id}.",
        )

    plan = db.get(AuditPlan, plan_id)
    audit_num = item.audit_number.strip() or f"IA-{plan.year if plan else 2026}-{plan.quarter if plan else 'Q1'}-{item.id}"
    audit = Audit(
        organization_id=item.organization_id,
        factory_id=item.factory_id,
        department_id=item.department_id,
        plan_id=item.plan_id,
        audit_number=audit_num,
        status="DRAFT",
        summary_notes=item.notes or "",
        version=1,
    )
    db.add(audit)
    db.flush()

    item.linked_audit_id = audit.id
    item.status = "IN_PROGRESS"
    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="START_AUDIT_FROM_PLAN_ITEM",
        entity_type="audit",
        entity_id=audit.id,
        details={"plan_id": plan_id, "plan_item_id": item.id, "audit_number": audit.audit_number},
    )
    db.commit()
    db.refresh(audit)
    return audit
