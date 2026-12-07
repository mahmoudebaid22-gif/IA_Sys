from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.api.deps import AuthenticatedUser, assert_in_scope, get_db, record_audit_event, require_permission
from backend.app.core.permissions import scope_allows
from backend.app.models.entities import Audit, AuditResponse, ChecklistItem, ChecklistTemplate, Department
from backend.app.schemas.common import (
    AuditResponseOut,
    AuditResponseUpsert,
    ChecklistTemplateCreate,
    ChecklistTemplateOut,
)

router = APIRouter(tags=["checklists"])


@router.get("/checklist-templates", response_model=list[ChecklistTemplateOut])
def list_templates(
    current_user: AuthenticatedUser = Depends(require_permission("audit.view")),
    db: Session = Depends(get_db),
):
    rows = (
        db.execute(
            select(ChecklistTemplate).where(ChecklistTemplate.organization_id == current_user.organization_id)
        )
        .scalars()
        .all()
    )
    return [
        t
        for t in rows
        if scope_allows(
            user_org_id=current_user.organization_id,
            scope_mode=current_user.scope_mode,
            allowed_factory_ids=current_user.allowed_factory_ids,
            allowed_department_ids=current_user.allowed_department_ids,
            target_org_id=t.organization_id,
            target_factory_id=t.factory_id,
            target_department_id=t.department_id,
        )
    ]


@router.post("/checklist-templates", response_model=ChecklistTemplateOut, status_code=status.HTTP_201_CREATED)
def create_template(
    payload: ChecklistTemplateCreate,
    current_user: AuthenticatedUser = Depends(require_permission("org.manage")),
    db: Session = Depends(get_db),
):
    dept = db.get(Department, payload.department_id)
    if dept is None or int(dept.factory_id) != int(payload.factory_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Department/Factory not found.")
    assert_in_scope(
        current_user,
        target_org_id=dept.organization_id,
        target_factory_id=dept.factory_id,
        target_department_id=dept.id,
    )

    tpl = ChecklistTemplate(
        organization_id=current_user.organization_id,
        factory_id=dept.factory_id,
        department_id=dept.id,
        title=payload.title.strip(),
        version=1,
        status="active",
    )
    for item in payload.items:
        tpl.items.append(
            ChecklistItem(
                clause_ref=item.clause_ref.strip(),
                question=item.question.strip(),
                sort_order=item.sort_order,
            )
        )
    db.add(tpl)
    db.flush()
    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="CREATE_CHECKLIST_TEMPLATE",
        entity_type="checklist_template",
        entity_id=tpl.id,
        details={"items_count": len(tpl.items)},
    )
    db.commit()
    db.refresh(tpl)
    return tpl


@router.get("/audits/{audit_id}/checklist-responses", response_model=list[AuditResponseOut])
def list_audit_responses(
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
    rows = db.execute(select(AuditResponse).where(AuditResponse.audit_id == audit.id)).scalars().all()
    return list(rows)


@router.post(
    "/audits/{audit_id}/checklist-responses",
    response_model=AuditResponseOut,
    status_code=status.HTTP_201_CREATED,
)
def upsert_audit_response(
    audit_id: int,
    payload: AuditResponseUpsert,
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
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Closed audit responses are frozen.")

    item = db.get(ChecklistItem, payload.checklist_item_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Checklist item not found.")
    tpl = db.get(ChecklistTemplate, item.template_id)
    if tpl is None or int(tpl.organization_id) != int(audit.organization_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Checklist item outside organization.")

    existing = db.execute(
        select(AuditResponse).where(
            AuditResponse.audit_id == audit.id,
            AuditResponse.checklist_item_id == item.id,
        )
    ).scalar_one_or_none()

    if existing:
        existing.result = payload.result
        existing.evidence_note = payload.evidence_note
        existing.action_number = payload.action_number.strip()
        rec = existing
    else:
        rec = AuditResponse(
            organization_id=audit.organization_id,
            audit_id=audit.id,
            checklist_item_id=item.id,
            result=payload.result,
            evidence_note=payload.evidence_note,
            action_number=payload.action_number.strip(),
        )
        db.add(rec)
    db.flush()
    db.commit()
    db.refresh(rec)
    return rec
