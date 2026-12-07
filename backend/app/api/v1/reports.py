import csv
import io

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.api.deps import AuthenticatedUser, get_db, require_permission
from backend.app.core.permissions import scope_allows
from backend.app.models.entities import Audit, AuditPlan, CapaAction

router = APIRouter(prefix="/reports", tags=["reports"])


class ExecutiveKpisOut(BaseModel):
    total_plans: int
    approved_plans: int
    total_audits: int
    closed_audits: int
    open_audits: int
    total_capas: int
    open_capas: int
    closed_capas: int
    audit_completion_pct: float


@router.get("/kpis", response_model=ExecutiveKpisOut)
def get_executive_kpis(
    current_user: AuthenticatedUser = Depends(require_permission("audit.view")),
    db: Session = Depends(get_db),
):
    """Server-computed KPIs strictly filtered by organization + fail-closed scope."""
    plans = [
        p
        for p in db.execute(select(AuditPlan).where(AuditPlan.organization_id == current_user.organization_id)).scalars().all()
        if scope_allows(
            user_org_id=current_user.organization_id,
            scope_mode=current_user.scope_mode,
            allowed_factory_ids=current_user.allowed_factory_ids,
            allowed_department_ids=current_user.allowed_department_ids,
            target_org_id=p.organization_id,
            target_factory_id=p.factory_id,
        )
    ]
    audits = [
        a
        for a in db.execute(select(Audit).where(Audit.organization_id == current_user.organization_id)).scalars().all()
        if scope_allows(
            user_org_id=current_user.organization_id,
            scope_mode=current_user.scope_mode,
            allowed_factory_ids=current_user.allowed_factory_ids,
            allowed_department_ids=current_user.allowed_department_ids,
            target_org_id=a.organization_id,
            target_factory_id=a.factory_id,
            target_department_id=a.department_id,
        )
    ]
    capas = [
        c
        for c in db.execute(select(CapaAction).where(CapaAction.organization_id == current_user.organization_id)).scalars().all()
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

    total_audits = len(audits)
    closed_audits = sum(1 for a in audits if a.status == "CLOSED")
    closed_capas = sum(1 for c in capas if c.status == "CLOSED")
    completion_pct = round((closed_audits / total_audits) * 100.0, 1) if total_audits > 0 else 0.0

    return ExecutiveKpisOut(
        total_plans=len(plans),
        approved_plans=sum(1 for p in plans if p.status == "APPROVED"),
        total_audits=total_audits,
        closed_audits=closed_audits,
        open_audits=total_audits - closed_audits,
        total_capas=len(capas),
        open_capas=len(capas) - closed_capas,
        closed_capas=closed_capas,
        audit_completion_pct=completion_pct,
    )


@router.get("/audits-export.csv")
def export_audits_csv(
    current_user: AuthenticatedUser = Depends(require_permission("audit.view")),
    db: Session = Depends(get_db),
):
    """Export scoped audits as UTF-8-BOM CSV (Excel Arabic-safe, zero out-of-scope rows)."""
    audits = [
        a
        for a in db.execute(
            select(Audit).where(Audit.organization_id == current_user.organization_id).order_by(Audit.id.asc())
        )
        .scalars()
        .all()
        if scope_allows(
            user_org_id=current_user.organization_id,
            scope_mode=current_user.scope_mode,
            allowed_factory_ids=current_user.allowed_factory_ids,
            allowed_department_ids=current_user.allowed_department_ids,
            target_org_id=a.organization_id,
            target_factory_id=a.factory_id,
            target_department_id=a.department_id,
        )
    ]

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["audit_id", "audit_number", "factory_id", "department_id", "status", "version", "summary_notes"])
    for a in audits:
        writer.writerow([a.id, a.audit_number, a.factory_id, a.department_id, a.status, a.version, a.summary_notes])

    csv_bytes = ("\ufeff" + buf.getvalue()).encode("utf-8")
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="audits_export.csv"'},
    )
