from fastapi import APIRouter, Depends, HTTPException, status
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
from backend.app.models.entities import Audit, AuditResponse, CapaAction, ChecklistItem, ChecklistTemplate, Department
from backend.app.schemas.common import (
    AuditResponseBulkIn,
    AuditResponseOut,
    AuditResponseUpsert,
    ChecklistTemplateCreate,
    ChecklistTemplateOut,
)
from backend.app.services.audit_workflow import assert_audit_mutable, validate_transition
from backend.app.services.capa_service import create_capa_record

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
        if user_in_scope(
            current_user,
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
    assert_audit_mutable(db, audit)
    if audit.status == "DRAFT":
        validate_transition(audit.status, "IN_PROGRESS")
        audit.status = "IN_PROGRESS"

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


@router.post(
    "/audits/{audit_id}/checklist-responses/bulk",
    response_model=list[AuditResponseOut],
    status_code=status.HTTP_201_CREATED,
)
def bulk_upsert_audit_responses(
    audit_id: int,
    payload: AuditResponseBulkIn,
    current_user: AuthenticatedUser = Depends(require_permission("audit.execute")),
    db: Session = Depends(get_db),
):
    """Save the entire checklist table in one atomic transaction, optionally auto-syncing CAPA for NON_COMPLIANT items."""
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
    if audit.status == "DRAFT":
        validate_transition(audit.status, "IN_PROGRESS")
        audit.status = "IN_PROGRESS"

    existing_capas = {
        c.action_number.strip().lower()
        for c in db.execute(select(CapaAction).where(CapaAction.audit_id == audit.id)).scalars().all()
    }

    saved: list[AuditResponse] = []
    for entry in payload.responses:
        item = db.get(ChecklistItem, entry.checklist_item_id)
        if item is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Checklist item #{entry.checklist_item_id} not found.",
            )
        tpl = db.get(ChecklistTemplate, item.template_id)
        if tpl is None or int(tpl.organization_id) != int(audit.organization_id):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Checklist item outside organization.")

        existing = db.execute(
            select(AuditResponse).where(
                AuditResponse.audit_id == audit.id,
                AuditResponse.checklist_item_id == item.id,
            )
        ).scalar_one_or_none()

        act_no = entry.action_number.strip()
        if existing:
            existing.result = entry.result
            existing.evidence_note = entry.evidence_note
            existing.action_number = act_no
            rec = existing
        else:
            rec = AuditResponse(
                organization_id=audit.organization_id,
                audit_id=audit.id,
                checklist_item_id=item.id,
                result=entry.result,
                evidence_note=entry.evidence_note,
                action_number=act_no,
            )
            db.add(rec)
        saved.append(rec)

        if payload.auto_sync_capa and entry.result == "NON_COMPLIANT" and act_no:
            key_lower = act_no.lower()
            if key_lower not in existing_capas:
                desc = f"[{item.clause_ref}] {item.question}"
                if entry.evidence_note.strip():
                    desc = f"{desc} — {entry.evidence_note.strip()}"
                create_capa_record(
                    db,
                    current_user=current_user,
                    audit=audit,
                    action_number=act_no,
                    description=desc[:2000],
                )
                existing_capas.add(key_lower)

    db.flush()
    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="BULK_SAVE_CHECKLIST_RESPONSES",
        entity_type="audit",
        entity_id=audit.id,
        details={"count": len(saved), "auto_sync_capa": payload.auto_sync_capa},
    )
    db.commit()
    for r in saved:
        db.refresh(r)
    return saved
