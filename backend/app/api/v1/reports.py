import csv
import html
import io

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.api.deps import AuthenticatedUser, assert_in_scope, get_db, require_permission, user_in_scope
from backend.app.models.entities import (
    Audit,
    Auditor,
    AuditPlan,
    AuditPlanItem,
    AuditResponse,
    AuditSignature,
    CapaAction,
    ChecklistItem,
    Department,
    Factory,
    ReferenceDocument,
    User,
)
from backend.app.services.kpi_registry import evaluate_dashboard_kpi_cards
from backend.app.services.print_renderer import (
    build_dual_docs_table_html,
    build_iso_header_html,
    build_three_signatures_footer_html,
    esc,
    wrap_a4_document,
)

router = APIRouter(prefix="/reports", tags=["reports"])


class ExecutiveKpisOut(BaseModel):
    total_plans: int
    approved_plans: int
    total_audits: int
    draft_audits: int = 0
    closed_audits: int
    open_audits: int
    total_capas: int
    open_capas: int
    pending_verification_capas: int = 0
    closed_capas: int
    cancelled_capas: int = 0
    audit_completion_pct: float | None
    capa_closure_pct: float | None = None


class FactorySummaryOut(BaseModel):
    factory_id: int
    factory_code: str
    factory_name: str
    total_audits: int
    closed_audits: int
    open_capas: int
    closed_capas: int


class ManagementReviewOut(BaseModel):
    kpis: ExecutiveKpisOut
    by_factory: list[FactorySummaryOut]


class DashboardFilterFactoryOut(BaseModel):
    id: int
    code: str
    name: str


class DashboardFilterDeptOut(BaseModel):
    id: int
    factory_id: int
    name: str


class DashboardFilterOptionsOut(BaseModel):
    years: list[int]
    quarters: list[str]
    factories: list[DashboardFilterFactoryOut]
    departments: list[DashboardFilterDeptOut]


class DashboardKpisOut(BaseModel):
    total_plans: int
    approved_plans: int
    total_audits: int
    draft_audits: int = 0
    closed_audits: int
    open_audits: int
    audit_closure_pct: float | None
    total_responses: int
    compliant_responses: int
    non_compliant_responses: int
    not_applicable_responses: int
    compliance_pct: float | None
    total_capas: int
    open_capas: int
    pending_verification_capas: int = 0
    closed_capas: int
    cancelled_capas: int
    capa_closure_pct: float | None
    nc_linked_capas: int = 0
    manual_capas: int = 0
    open_nc_linked_capas: int = 0
    open_manual_capas: int = 0
    total_signatures: int
    expected_signatures: int
    signature_completion_pct: float | None


class DashboardMonthlyPointOut(BaseModel):
    month: int
    audits_count: int
    closed_audits: int
    nc_count: int
    capa_count: int


class DashboardDepartmentRowOut(BaseModel):
    factory_id: int
    factory_name: str
    department_id: int
    department_name: str
    total_audits: int
    closed_audits: int
    compliant_count: int
    non_compliant_count: int
    compliance_pct: float | None
    open_capas: int


class DashboardTopClauseOut(BaseModel):
    clause_ref: str
    nc_count: int


class DashboardAuditorContributionOut(BaseModel):
    auditor_name: str
    audits_count: int
    share_pct: float | None


class DashboardAuditRowOut(BaseModel):
    id: int
    audit_number: str
    factory_id: int
    factory_name: str
    department_id: int
    department_name: str
    auditor_name: str = ""
    year: int
    quarter: str
    status: str
    version: int
    signatures_count: int
    nc_count: int
    open_capas_count: int
    created_at: str
    closed_at: str | None = None


class DynamicKpiCardOut(BaseModel):
    config_id: int
    metric_key: str
    title_ar: str
    title_en: str
    category: str
    unit: str
    direction: str
    value: float | None
    numerator: int | None = None
    denominator: int | None = None
    status_color: str
    green_threshold: float | None = None
    yellow_threshold: float | None = None
    display_order: int
    is_visible: bool
    filters: dict[str, Any] = {}


class ExecutiveDashboardOut(BaseModel):
    filter_options: DashboardFilterOptionsOut
    kpis: DashboardKpisOut
    dynamic_kpi_cards: list[DynamicKpiCardOut] = []
    monthly_trend: list[DashboardMonthlyPointOut]
    status_breakdown: dict[str, int]
    by_department: list[DashboardDepartmentRowOut]
    top_nc_clauses: list[DashboardTopClauseOut]
    by_auditor: list[DashboardAuditorContributionOut] = []
    by_factory: list[FactorySummaryOut]
    audit_matrix: list[DashboardAuditRowOut]


def safe_pct(numerator: int | float, denominator: int | float, *, cap_100: bool = False) -> float | None:
    """Return rounded percentage, or None when denominator <= 0 (prevents misleading 0.0% on 0/0)."""
    if denominator <= 0:
        return None
    val = (numerator / denominator) * 100.0
    if cap_100:
        val = min(100.0, val)
    return round(val, 1)


def _fmt_print_pct(value: float | None) -> str:
    if value is None:
        return '<span class="muted-na">—</span>'
    return f'<bdi dir="ltr" class="bidi-ltr"><strong>{value}%</strong></bdi>'


def _csv_safe(value: object) -> str:
    """Prevent Excel CSV formula injection while preserving Arabic/Unicode text."""
    text = str(value if value is not None else "")
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


@router.get("/kpis", response_model=ExecutiveKpisOut)
def get_executive_kpis(
    include_drafts: bool = Query(default=False),
    current_user: AuthenticatedUser = Depends(require_permission("audit.view")),
    db: Session = Depends(get_db),
):
    """Server-computed KPIs strictly filtered by organization + fail-closed scope."""
    plans = [
        p
        for p in db.execute(select(AuditPlan).where(AuditPlan.organization_id == current_user.organization_id)).scalars().all()
        if user_in_scope(
            current_user,
            target_org_id=p.organization_id,
            target_factory_id=p.factory_id,
        )
    ]
    audits_scoped = [
        a
        for a in db.execute(select(Audit).where(Audit.organization_id == current_user.organization_id)).scalars().all()
        if user_in_scope(
            current_user,
            target_org_id=a.organization_id,
            target_factory_id=a.factory_id,
            target_department_id=a.department_id,
        )
    ]
    draft_audits = sum(1 for a in audits_scoped if a.status == "DRAFT")
    audits = audits_scoped if include_drafts else [a for a in audits_scoped if a.status != "DRAFT"]
    capas = [
        c
        for c in db.execute(select(CapaAction).where(CapaAction.organization_id == current_user.organization_id)).scalars().all()
        if user_in_scope(
            current_user,
            target_org_id=c.organization_id,
            target_factory_id=c.factory_id,
            target_department_id=c.department_id,
        )
    ]

    total_audits = len(audits)
    closed_audits = sum(1 for a in audits if a.status == "CLOSED")
    closed_capas = sum(1 for c in capas if c.status == "CLOSED")
    cancelled_capas = sum(1 for c in capas if c.status == "CANCELLED")
    pending_verification_capas = sum(1 for c in capas if c.status == "PENDING_VERIFICATION")
    active_capas = len(capas) - cancelled_capas
    open_capas = active_capas - closed_capas
    completion_pct = safe_pct(closed_audits, total_audits)
    capa_closure_pct = safe_pct(closed_capas, active_capas)

    return ExecutiveKpisOut(
        total_plans=len(plans),
        approved_plans=sum(1 for p in plans if p.status == "APPROVED"),
        total_audits=total_audits,
        draft_audits=draft_audits,
        closed_audits=closed_audits,
        open_audits=total_audits - closed_audits,
        total_capas=len(capas),
        open_capas=open_capas,
        pending_verification_capas=pending_verification_capas,
        closed_capas=closed_capas,
        cancelled_capas=cancelled_capas,
        audit_completion_pct=completion_pct,
        capa_closure_pct=capa_closure_pct,
    )


@router.get("/management-review", response_model=ManagementReviewOut)
def get_management_review(
    include_drafts: bool = Query(default=False),
    current_user: AuthenticatedUser = Depends(require_permission("audit.view")),
    db: Session = Depends(get_db),
):
    """ISO 9001 Clause 9.3 Management Review Pack — strictly scoped per organization/factory/department."""
    kpis = get_executive_kpis(include_drafts=include_drafts, current_user=current_user, db=db)
    factories = [
        f
        for f in db.execute(
            select(Factory).where(Factory.organization_id == current_user.organization_id).order_by(Factory.id.asc())
        )
        .scalars()
        .all()
        if user_in_scope(current_user, target_org_id=f.organization_id, target_factory_id=f.id)
    ]
    audits = [
        a
        for a in db.execute(select(Audit).where(Audit.organization_id == current_user.organization_id)).scalars().all()
        if user_in_scope(
            current_user,
            target_org_id=a.organization_id,
            target_factory_id=a.factory_id,
            target_department_id=a.department_id,
        )
        and (include_drafts or a.status != "DRAFT")
    ]
    capas = [
        c
        for c in db.execute(select(CapaAction).where(CapaAction.organization_id == current_user.organization_id)).scalars().all()
        if user_in_scope(
            current_user,
            target_org_id=c.organization_id,
            target_factory_id=c.factory_id,
            target_department_id=c.department_id,
        )
    ]

    by_factory: list[FactorySummaryOut] = []
    for f in factories:
        f_audits = [a for a in audits if a.factory_id == f.id]
        f_capas = [c for c in capas if c.factory_id == f.id and c.status != "CANCELLED"]
        by_factory.append(
            FactorySummaryOut(
                factory_id=f.id,
                factory_code=f.code,
                factory_name=f.name,
                total_audits=len(f_audits),
                closed_audits=sum(1 for a in f_audits if a.status == "CLOSED"),
                open_capas=sum(1 for c in f_capas if c.status != "CLOSED"),
                closed_capas=sum(1 for c in f_capas if c.status == "CLOSED"),
            )
        )
    return ManagementReviewOut(kpis=kpis, by_factory=by_factory)


@router.get("/dashboard", response_model=ExecutiveDashboardOut)
def get_executive_dashboard(
    factory_id: int | None = Query(default=None),
    department_id: int | None = Query(default=None),
    year: int | None = Query(default=None, ge=2000, le=2100),
    quarter: str | None = Query(default=None, pattern=r"^Q[1-4]$"),
    audit_status: str | None = Query(default=None),
    include_drafts: bool = Query(default=False),
    current_user: AuthenticatedUser = Depends(require_permission("audit.view")),
    db: Session = Depends(get_db),
):
    """Full Executive Analytics & KPIs Dashboard payload with live filters and fail-closed scope isolation."""
    factories = [
        f
        for f in db.execute(
            select(Factory).where(Factory.organization_id == current_user.organization_id).order_by(Factory.id.asc())
        )
        .scalars()
        .all()
        if user_in_scope(current_user, target_org_id=f.organization_id, target_factory_id=f.id)
    ]
    departments = [
        d
        for d in db.execute(
            select(Department)
            .where(Department.organization_id == current_user.organization_id)
            .order_by(Department.id.asc())
        )
        .scalars()
        .all()
        if user_in_scope(
            current_user,
            target_org_id=d.organization_id,
            target_factory_id=d.factory_id,
            target_department_id=d.id,
        )
    ]
    plans_all = [
        p
        for p in db.execute(
            select(AuditPlan)
            .where(AuditPlan.organization_id == current_user.organization_id)
            .order_by(AuditPlan.year.desc(), AuditPlan.id.desc())
        )
        .scalars()
        .all()
        if user_in_scope(current_user, target_org_id=p.organization_id, target_factory_id=p.factory_id)
    ]
    audits_all = [
        a
        for a in db.execute(
            select(Audit).where(Audit.organization_id == current_user.organization_id).order_by(Audit.id.desc())
        )
        .scalars()
        .all()
        if user_in_scope(
            current_user,
            target_org_id=a.organization_id,
            target_factory_id=a.factory_id,
            target_department_id=a.department_id,
        )
    ]

    fac_map = {f.id: f for f in factories}
    dept_map = {d.id: d for d in departments}
    plan_map = {p.id: p for p in plans_all}

    def _audit_period(a: Audit) -> tuple[int, str, int]:
        dt = a.closed_at or a.created_at
        month_num = int(dt.month) if dt else 1
        if a.plan_id and a.plan_id in plan_map:
            pl = plan_map[a.plan_id]
            return int(pl.year), str(pl.quarter), month_num
        yr = int(dt.year) if dt else 2026
        q_str = f"Q{((month_num - 1) // 3) + 1}"
        return yr, q_str, month_num

    years_set = sorted(
        {int(p.year) for p in plans_all} | {_audit_period(a)[0] for a in audits_all},
        reverse=True,
    )

    # Apply interactive filters
    filtered_plans = [
        p
        for p in plans_all
        if (factory_id is None or p.factory_id == factory_id)
        and (year is None or int(p.year) == year)
        and (quarter is None or p.quarter == quarter)
    ]

    effective_include_drafts = include_drafts or (bool(audit_status) and audit_status.upper() == "DRAFT")
    draft_audits_count = 0
    filtered_audits: list[tuple[Audit, int, str, int]] = []
    for a in audits_all:
        a_year, a_quarter, a_month = _audit_period(a)
        if factory_id is not None and a.factory_id != factory_id:
            continue
        if department_id is not None and a.department_id != department_id:
            continue
        if year is not None and a_year != year:
            continue
        if quarter is not None and a_quarter != quarter:
            continue
        if a.status == "DRAFT":
            draft_audits_count += 1
            if not effective_include_drafts:
                continue
        if audit_status and a.status.upper() != audit_status.upper():
            continue
        filtered_audits.append((a, a_year, a_quarter, a_month))

    filtered_audit_ids = {a.id for a, _, _, _ in filtered_audits}

    responses: list[AuditResponse] = []
    signatures: list[AuditSignature] = []
    capas: list[CapaAction] = []
    items_map: dict[int, ChecklistItem] = {}
    auditor_by_audit: dict[int, str] = {}

    if filtered_audit_ids:
        plan_items_linked = (
            db.execute(
                select(AuditPlanItem).where(
                    AuditPlanItem.organization_id == current_user.organization_id,
                    AuditPlanItem.linked_audit_id.in_(filtered_audit_ids),
                )
            )
            .scalars()
            .all()
        )
        for pi in plan_items_linked:
            if pi.linked_audit_id and pi.auditor_name.strip():
                auditor_by_audit[pi.linked_audit_id] = pi.auditor_name.strip()
        responses = (
            db.execute(
                select(AuditResponse).where(
                    AuditResponse.organization_id == current_user.organization_id,
                    AuditResponse.audit_id.in_(filtered_audit_ids),
                )
            )
            .scalars()
            .all()
        )
        signatures = (
            db.execute(
                select(AuditSignature).where(
                    AuditSignature.organization_id == current_user.organization_id,
                    AuditSignature.audit_id.in_(filtered_audit_ids),
                )
            )
            .scalars()
            .all()
        )
        capas = (
            db.execute(
                select(CapaAction).where(
                    CapaAction.organization_id == current_user.organization_id,
                    CapaAction.audit_id.in_(filtered_audit_ids),
                )
            )
            .scalars()
            .all()
        )
        item_ids = {r.checklist_item_id for r in responses}
        if item_ids:
            for it in db.execute(select(ChecklistItem).where(ChecklistItem.id.in_(item_ids))).scalars().all():
                items_map[it.id] = it

    # KPIs computation (zero denominator -> None, never misleading 0.0%)
    total_audits = len(filtered_audits)
    closed_audits = sum(1 for a, _, _, _ in filtered_audits if a.status == "CLOSED")
    open_audits = total_audits - closed_audits
    audit_closure_pct = safe_pct(closed_audits, total_audits)

    compliant_cnt = sum(1 for r in responses if r.result == "COMPLIANT")
    nc_cnt = sum(1 for r in responses if r.result == "NON_COMPLIANT")
    na_cnt = sum(1 for r in responses if r.result == "NOT_APPLICABLE")
    evaluated_cnt = compliant_cnt + nc_cnt
    compliance_pct = safe_pct(compliant_cnt, evaluated_cnt)

    closed_capas = sum(1 for c in capas if c.status == "CLOSED")
    cancelled_capas = sum(1 for c in capas if c.status == "CANCELLED")
    pending_verification_capas = sum(1 for c in capas if c.status == "PENDING_VERIFICATION")
    active_capa_rows = [c for c in capas if c.status != "CANCELLED"]
    active_capas = len(active_capa_rows)
    open_capa_rows = [c for c in active_capa_rows if c.status != "CLOSED"]
    open_capas = len(open_capa_rows)
    capa_closure_pct = safe_pct(closed_capas, active_capas)

    nc_action_keys = {
        (r.audit_id, (r.action_number or "").strip().upper())
        for r in responses
        if r.result == "NON_COMPLIANT" and (r.action_number or "").strip()
    }
    nc_linked_capas = sum(
        1 for c in active_capa_rows if (c.audit_id, (c.action_number or "").strip().upper()) in nc_action_keys
    )
    manual_capas = active_capas - nc_linked_capas
    open_nc_linked_capas = sum(
        1 for c in open_capa_rows if (c.audit_id, (c.action_number or "").strip().upper()) in nc_action_keys
    )
    open_manual_capas = open_capas - open_nc_linked_capas

    total_sigs = len(signatures)
    expected_sigs = total_audits * 3
    sig_pct = safe_pct(total_sigs, expected_sigs, cap_100=True)

    kpis = DashboardKpisOut(
        total_plans=len(filtered_plans),
        approved_plans=sum(1 for p in filtered_plans if p.status == "APPROVED"),
        total_audits=total_audits,
        draft_audits=draft_audits_count,
        closed_audits=closed_audits,
        open_audits=open_audits,
        audit_closure_pct=audit_closure_pct,
        total_responses=len(responses),
        compliant_responses=compliant_cnt,
        non_compliant_responses=nc_cnt,
        not_applicable_responses=na_cnt,
        compliance_pct=compliance_pct,
        total_capas=len(capas),
        open_capas=open_capas,
        pending_verification_capas=pending_verification_capas,
        closed_capas=closed_capas,
        cancelled_capas=cancelled_capas,
        capa_closure_pct=capa_closure_pct,
        nc_linked_capas=nc_linked_capas,
        manual_capas=manual_capas,
        open_nc_linked_capas=open_nc_linked_capas,
        open_manual_capas=open_manual_capas,
        total_signatures=total_sigs,
        expected_signatures=expected_sigs,
        signature_completion_pct=sig_pct,
    )

    # Monthly trend (1..12)
    audit_month_map = {a.id: m for a, _, _, m in filtered_audits}
    monthly_map: dict[int, dict[str, int]] = {
        m: {"audits_count": 0, "closed_audits": 0, "nc_count": 0, "capa_count": 0} for m in range(1, 13)
    }
    status_breakdown: dict[str, int] = {}
    for a, _, _, m in filtered_audits:
        monthly_map[m]["audits_count"] += 1
        if a.status == "CLOSED":
            monthly_map[m]["closed_audits"] += 1
        status_breakdown[a.status] = status_breakdown.get(a.status, 0) + 1

    nc_by_audit: dict[int, int] = {}
    clause_nc_counts: dict[str, int] = {}
    for r in responses:
        if r.result == "NON_COMPLIANT":
            nc_by_audit[r.audit_id] = nc_by_audit.get(r.audit_id, 0) + 1
            m = audit_month_map.get(r.audit_id, 1)
            monthly_map[m]["nc_count"] += 1
            item = items_map.get(r.checklist_item_id)
            clause = item.clause_ref if item else f"Item#{r.checklist_item_id}"
            clause_nc_counts[clause] = clause_nc_counts.get(clause, 0) + 1

    open_capas_by_audit: dict[int, int] = {}
    for c in capas:
        m = audit_month_map.get(c.audit_id, 1)
        monthly_map[m]["capa_count"] += 1
        if c.status not in ("CLOSED", "CANCELLED"):
            open_capas_by_audit[c.audit_id] = open_capas_by_audit.get(c.audit_id, 0) + 1

    sigs_by_audit: dict[int, int] = {}
    for s in signatures:
        sigs_by_audit[s.audit_id] = sigs_by_audit.get(s.audit_id, 0) + 1

    monthly_trend = [
        DashboardMonthlyPointOut(month=m, **monthly_map[m]) for m in range(1, 13)
    ]

    # Department breakdown
    audit_dept_map = {a.id: a.department_id for a, _, _, _ in filtered_audits}
    dept_stats: dict[int, dict[str, int]] = {}
    for d in departments:
        if factory_id is not None and d.factory_id != factory_id:
            continue
        if department_id is not None and d.id != department_id:
            continue
        dept_stats[d.id] = {
            "total_audits": 0,
            "closed_audits": 0,
            "compliant_count": 0,
            "non_compliant_count": 0,
            "open_capas": 0,
        }

    for a, _, _, _ in filtered_audits:
        st_d = dept_stats.setdefault(
            a.department_id,
            {"total_audits": 0, "closed_audits": 0, "compliant_count": 0, "non_compliant_count": 0, "open_capas": 0},
        )
        st_d["total_audits"] += 1
        if a.status == "CLOSED":
            st_d["closed_audits"] += 1

    for r in responses:
        did = audit_dept_map.get(r.audit_id)
        if did in dept_stats:
            if r.result == "COMPLIANT":
                dept_stats[did]["compliant_count"] += 1
            elif r.result == "NON_COMPLIANT":
                dept_stats[did]["non_compliant_count"] += 1

    for c in capas:
        if c.department_id in dept_stats and c.status not in ("CLOSED", "CANCELLED"):
            dept_stats[c.department_id]["open_capas"] += 1

    by_department: list[DashboardDepartmentRowOut] = []
    for did, st_d in dept_stats.items():
        d_obj = dept_map.get(did)
        f_obj = fac_map.get(d_obj.factory_id) if d_obj else None
        ev = st_d["compliant_count"] + st_d["non_compliant_count"]
        comp_p = safe_pct(st_d["compliant_count"], ev)
        by_department.append(
            DashboardDepartmentRowOut(
                factory_id=d_obj.factory_id if d_obj else 0,
                factory_name=f_obj.name if f_obj else "",
                department_id=did,
                department_name=d_obj.name if d_obj else f"Dept #{did}",
                total_audits=st_d["total_audits"],
                closed_audits=st_d["closed_audits"],
                compliant_count=st_d["compliant_count"],
                non_compliant_count=st_d["non_compliant_count"],
                compliance_pct=comp_p,
                open_capas=st_d["open_capas"],
            )
        )
    by_department.sort(key=lambda x: (-x.non_compliant_count, -x.total_audits, x.department_name))

    top_nc_clauses = [
        DashboardTopClauseOut(clause_ref=k, nc_count=v)
        for k, v in sorted(clause_nc_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
    ]

    auditor_counts: dict[str, int] = {}
    for a, _, _, _ in filtered_audits:
        aud_name = auditor_by_audit.get(a.id, "").strip()
        if aud_name:
            auditor_counts[aud_name] = auditor_counts.get(aud_name, 0) + 1
    total_auditor_assignments = sum(auditor_counts.values())
    by_auditor = [
        DashboardAuditorContributionOut(
            auditor_name=name,
            audits_count=cnt,
            share_pct=safe_pct(cnt, total_auditor_assignments),
        )
        for name, cnt in sorted(auditor_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]

    by_factory: list[FactorySummaryOut] = []
    for f in factories:
        if factory_id is not None and f.id != factory_id:
            continue
        f_audits = [a for a, _, _, _ in filtered_audits if a.factory_id == f.id]
        f_capas = [c for c in capas if c.factory_id == f.id and c.status != "CANCELLED"]
        by_factory.append(
            FactorySummaryOut(
                factory_id=f.id,
                factory_code=f.code,
                factory_name=f.name,
                total_audits=len(f_audits),
                closed_audits=sum(1 for a in f_audits if a.status == "CLOSED"),
                open_capas=sum(1 for c in f_capas if c.status != "CLOSED"),
                closed_capas=sum(1 for c in f_capas if c.status == "CLOSED"),
            )
        )

    audit_matrix = [
        DashboardAuditRowOut(
            id=a.id,
            audit_number=a.audit_number,
            factory_id=a.factory_id,
            factory_name=fac_map[a.factory_id].name if a.factory_id in fac_map else f"F#{a.factory_id}",
            department_id=a.department_id,
            department_name=dept_map[a.department_id].name if a.department_id in dept_map else f"D#{a.department_id}",
            auditor_name=auditor_by_audit.get(a.id, ""),
            year=a_yr,
            quarter=a_q,
            status=a.status,
            version=a.version,
            signatures_count=sigs_by_audit.get(a.id, 0),
            nc_count=nc_by_audit.get(a.id, 0),
            open_capas_count=open_capas_by_audit.get(a.id, 0),
            created_at=a.created_at.isoformat() if a.created_at else "",
            closed_at=a.closed_at.isoformat() if a.closed_at else None,
        )
        for a, a_yr, a_q, _ in filtered_audits
    ]

    dynamic_cards = [
        DynamicKpiCardOut(**c)
        for c in evaluate_dashboard_kpi_cards(
            db,
            current_user,
            factory_id=factory_id,
            department_id=department_id,
            year=year,
            quarter=quarter,
            include_drafts=effective_include_drafts,
            only_visible=True,
        )
    ]

    return ExecutiveDashboardOut(
        filter_options=DashboardFilterOptionsOut(
            years=years_set,
            quarters=["Q1", "Q2", "Q3", "Q4"],
            factories=[DashboardFilterFactoryOut(id=f.id, code=f.code, name=f.name) for f in factories],
            departments=[DashboardFilterDeptOut(id=d.id, factory_id=d.factory_id, name=d.name) for d in departments],
        ),
        kpis=kpis,
        dynamic_kpi_cards=dynamic_cards,
        monthly_trend=monthly_trend,
        status_breakdown=status_breakdown,
        by_department=by_department,
        top_nc_clauses=top_nc_clauses,
        by_auditor=by_auditor,
        by_factory=by_factory,
        audit_matrix=audit_matrix,
    )


@router.get("/management-review/print")
def print_management_review_a4(
    include_drafts: bool = Query(default=False),
    current_user: AuthenticatedUser = Depends(require_permission("audit.view")),
    db: Session = Depends(get_db),
):
    """Official ISO 9001 Clause 9.3 A4 Management Review Pack with dynamic KPI cards from Metric Registry."""
    pack = get_management_review(include_drafts=include_drafts, current_user=current_user, db=db)
    dyn_cards = evaluate_dashboard_kpi_cards(
        db,
        current_user,
        include_drafts=include_drafts,
        only_visible=True,
    )

    def _fmt_card_val(card: dict[str, Any]) -> str:
        v = card["value"]
        if v is None:
            return '<span class="muted-na">—</span>'
        unit = card["unit"]
        if unit == "percent":
            return f'<bdi dir="ltr" class="bidi-ltr"><strong>{v}%</strong></bdi>'
        if unit == "days":
            return f'<bdi dir="ltr" class="bidi-ltr"><strong>{v}</strong></bdi> يوم'
        return f'<bdi dir="ltr" class="bidi-ltr"><strong>{v}</strong></bdi>'

    def _fmt_card_target(card: dict[str, Any]) -> str:
        gt = card.get("green_threshold")
        if gt is None:
            return '<span class="muted-na">—</span>'
        gt_str = str(int(gt)) if float(gt).is_integer() else str(gt)
        op = "≥" if card["direction"] == "HIGHER_IS_BETTER" else "≤"
        suf = "%" if card["unit"] == "percent" else (" يوم" if card["unit"] == "days" else "")
        return f'<bdi dir="ltr" class="bidi-ltr">{op} {gt_str}{suf}</bdi>'

    _status_ar = {
        "green": "ضمن الهدف",
        "yellow": "يحتاج متابعة",
        "red": "دون الهدف",
        "neutral": "لا توجد بيانات",
    }

    def _fmt_card_detail(card: dict[str, Any]) -> str:
        num = card.get("numerator")
        denom = card.get("denominator")
        if num is not None and denom is not None:
            return f'<bdi dir="ltr" class="bidi-ltr">{num} / {denom}</bdi>'
        return '<span class="muted-na">—</span>'

    dyn_rows = "".join(
        f'<tr><td><strong>{esc(c["title_ar"])}</strong></td>'
        f'<td>{_fmt_card_val(c)}</td>'
        f'<td>{_fmt_card_target(c)}</td>'
        f'<td>{_fmt_card_detail(c)}</td>'
        f'<td><span class="kpi-pill-{esc(c["status_color"])}">{esc(_status_ar.get(c["status_color"], "—"))}</span></td></tr>'
        for c in dyn_cards
    ) or "<tr><td colspan='5'>لا توجد مؤشرات مفعّلة</td></tr>"

    fac_rows = "".join(
        f'<tr><td><bdi dir="ltr" class="bidi-ltr"><code>{esc(f.factory_code)}</code></bdi></td><td><strong>{esc(f.factory_name)}</strong></td>'
        f"<td>{f.total_audits}</td><td>{f.closed_audits}</td><td>{f.open_capas}</td><td>{f.closed_capas}</td></tr>"
        for f in pack.by_factory
    ) or "<tr><td colspan='6'>لا توجد مصانع ضمن النطاق / No factories in scope</td></tr>"

    body = (
        build_iso_header_html(
            form_title_ar="باقة مراجعة الإدارة — ISO 9001 (بند 9.3)",
            form_code="IMS-MRM-9.3",
        )
        + f"""
  <table class="meta-strip">
    <tr>
      <td class="meta-lbl">مُعد التقرير</td><td>{esc(current_user.display_name)}</td>
      <td class="meta-lbl">الدور الوظيفي</td><td><bdi dir="ltr" class="bidi-ltr">{esc(current_user.role_key)}</bdi></td>
    </tr>
  </table>
  <h2>1. مؤشرات الأداء الديناميكية المخصّصة (Dynamic KPI Cards)</h2>
  <table class="data-tbl">
    <thead><tr><th>المؤشر</th><th>القيمة الفعلية</th><th>الهدف</th><th>التفصيل</th><th>التقييم</th></tr></thead>
    <tbody>{dyn_rows}</tbody>
  </table>
  <h2>2. الملخص التنفيذي العام (Executive Summary)</h2>
  <table class="data-tbl">
    <thead><tr><th>إجمالي الخطط</th><th>المعتمدة</th><th>المراجعات</th><th>المغلقة</th><th>نسبة إنجاز المراجعات</th><th>CAPA مفتوحة</th><th>CAPA مغلقة</th><th>نسبة إغلاق CAPA</th></tr></thead>
    <tbody><tr><td>{pack.kpis.total_plans}</td><td>{pack.kpis.approved_plans}</td><td>{pack.kpis.total_audits}</td><td>{pack.kpis.closed_audits}</td><td>{_fmt_print_pct(pack.kpis.audit_completion_pct)}</td><td>{pack.kpis.open_capas}</td><td>{pack.kpis.closed_capas}</td><td>{_fmt_print_pct(pack.kpis.capa_closure_pct)}</td></tr></tbody>
  </table>
  <h2>3. التفصيل حسب المصنع / الموقع</h2>
  <table class="data-tbl">
    <thead><tr><th>الكود</th><th>المصنع</th><th>إجمالي المراجعات</th><th>المغلقة</th><th>CAPA مفتوحة</th><th>CAPA مغلقة</th></tr></thead>
    <tbody>{fac_rows}</tbody>
  </table>"""
    )
    html_doc = wrap_a4_document(title="تقرير مراجعة الإدارة — Management Review Pack", body_html=body, is_draft=False)
    return Response(content=html_doc.encode("utf-8"), media_type="text/html; charset=utf-8")


@router.get("/audits-export.csv")
def export_audits_csv(
    current_user: AuthenticatedUser = Depends(require_permission("data.export")),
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
        if user_in_scope(
            current_user,
            target_org_id=a.organization_id,
            target_factory_id=a.factory_id,
            target_department_id=a.department_id,
        )
    ]

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["audit_id", "audit_number", "factory_id", "department_id", "status", "version", "summary_notes"])
    for a in audits:
        writer.writerow([
            a.id,
            _csv_safe(a.audit_number),
            a.factory_id,
            a.department_id,
            _csv_safe(a.status),
            a.version,
            _csv_safe(a.summary_notes),
        ])

    csv_bytes = ("\ufeff" + buf.getvalue()).encode("utf-8")
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="audits_export.csv"'},
    )


@router.get("/export.xlsx")
def export_enterprise_excel(
    current_user: AuthenticatedUser = Depends(require_permission("data.export")),
    db: Session = Depends(get_db),
):
    """Export scoped Audits, CAPA, Checklist Responses, and Auditors as a multi-sheet .xlsx workbook."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    factories = {
        f.id: f.name
        for f in db.execute(select(Factory).where(Factory.organization_id == current_user.organization_id)).scalars().all()
    }
    depts = {
        d.id: d.name
        for d in db.execute(select(Department).where(Department.organization_id == current_user.organization_id)).scalars().all()
    }
    audits = [
        a
        for a in db.execute(
            select(Audit).where(Audit.organization_id == current_user.organization_id).order_by(Audit.id.asc())
        )
        .scalars()
        .all()
        if user_in_scope(
            current_user,
            target_org_id=a.organization_id,
            target_factory_id=a.factory_id,
            target_department_id=a.department_id,
        )
    ]
    audit_ids = {a.id for a in audits}
    audit_num_map = {a.id: a.audit_number for a in audits}

    capas = [
        c
        for c in db.execute(
            select(CapaAction).where(CapaAction.organization_id == current_user.organization_id).order_by(CapaAction.id.asc())
        )
        .scalars()
        .all()
        if user_in_scope(
            current_user,
            target_org_id=c.organization_id,
            target_factory_id=c.factory_id,
            target_department_id=c.department_id,
        )
    ]

    responses: list[AuditResponse] = []
    items_map: dict[int, ChecklistItem] = {}
    if audit_ids:
        responses = (
            db.execute(
                select(AuditResponse)
                .where(AuditResponse.organization_id == current_user.organization_id, AuditResponse.audit_id.in_(audit_ids))
                .order_by(AuditResponse.audit_id.asc(), AuditResponse.id.asc())
            )
            .scalars()
            .all()
        )
        item_ids = {r.checklist_item_id for r in responses}
        if item_ids:
            for it in db.execute(select(ChecklistItem).where(ChecklistItem.id.in_(item_ids))).scalars().all():
                items_map[it.id] = it

    auditors = [
        au
        for au in db.execute(
            select(Auditor).where(Auditor.organization_id == current_user.organization_id).order_by(Auditor.id.asc())
        )
        .scalars()
        .all()
        if au.factory_id is None
        or user_in_scope(current_user, target_org_id=au.organization_id, target_factory_id=au.factory_id)
    ]

    wb = Workbook()
    hdr_fill = PatternFill(start_color="183B63", end_color="183B63", fill_type="solid")
    hdr_font = Font(bold=True, color="FFFFFF")

    def _style_sheet(ws, headers: list[str], rows_data: list[list[object]]):
        ws.views.sheetView[0].rightToLeft = True
        ws.append(headers)
        for col_idx in range(1, len(headers) + 1):
            c = ws.cell(row=1, column=col_idx)
            c.fill = hdr_fill
            c.font = hdr_font
            c.alignment = Alignment(horizontal="center", vertical="center")
        for r in rows_data:
            ws.append([_csv_safe(v) if isinstance(v, str) else v for v in r])
        for col in ws.columns:
            max_len = max((len(str(cell.value or "")) for cell in col), default=10)
            ws.column_dimensions[col[0].column_letter].width = min(48, max(12, max_len + 4))

    ws_audits = wb.active
    ws_audits.title = "Audits"
    _style_sheet(
        ws_audits,
        ["ID", "رقم المراجعة", "المصنع", "الإدارة", "الحالة", "الإصدار", "تاريخ الإغلاق", "الملخص"],
        [
            [
                a.id,
                a.audit_number,
                factories.get(a.factory_id, f"F#{a.factory_id}"),
                depts.get(a.department_id, f"D#{a.department_id}"),
                a.status,
                a.version,
                a.closed_at.strftime("%Y-%m-%d") if a.closed_at else "",
                a.summary_notes,
            ]
            for a in audits
        ],
    )

    ws_capa = wb.create_sheet("CAPA")
    _style_sheet(
        ws_capa,
        ["ID", "رقم الإجراء", "المراجعة", "المصنع", "الإدارة", "الوصف", "السبب الجذري", "الإجراء التصحيحي", "المسؤول", "تاريخ الاستحقاق", "VoE", "الحالة"],
        [
            [
                c.id,
                c.action_number,
                audit_num_map.get(c.audit_id, f"#{c.audit_id}"),
                factories.get(c.factory_id, f"F#{c.factory_id}"),
                depts.get(c.department_id, f"D#{c.department_id}"),
                c.description,
                c.root_cause,
                c.corrective_action,
                c.responsible_person,
                c.due_date,
                c.voe_status,
                c.status,
            ]
            for c in capas
        ],
    )

    ws_resp = wb.create_sheet("Checklist_Responses")
    _style_sheet(
        ws_resp,
        ["ID", "المراجعة", "البند", "السؤال", "النتيجة", "الدليل / الملاحظة", "رقم الإجراء"],
        [
            [
                r.id,
                audit_num_map.get(r.audit_id, f"#{r.audit_id}"),
                items_map[r.checklist_item_id].clause_ref if r.checklist_item_id in items_map else str(r.checklist_item_id),
                items_map[r.checklist_item_id].question if r.checklist_item_id in items_map else "",
                r.result,
                r.evidence_note,
                r.action_number,
            ]
            for r in responses
        ],
    )

    ws_auditors = wb.create_sheet("Auditors")
    _style_sheet(
        ws_auditors,
        ["ID", "الاسم", "كود الموظف", "الوظيفة", "الإدارة", "الدور بالفريق", "المؤهل", "تاريخ الاعتماد", "حالة التأهيل"],
        [
            [
                au.id,
                au.full_name,
                au.emp_code,
                au.job_title,
                au.auditor_dept,
                au.team_role,
                au.qualification_degree,
                au.approval_date,
                au.qualification_status,
            ]
            for au in auditors
        ],
    )

    out_buf = io.BytesIO()
    wb.save(out_buf)
    return Response(
        content=out_buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="audit_system_export.xlsx"'},
    )


@router.get("/plans/{plan_id}/print")
def print_audit_plan_f01_a4(
    plan_id: int,
    current_user: AuthenticatedUser = Depends(require_permission("plan.view")),
    db: Session = Depends(get_db),
):
    """Server-rendered, XSS-escaped official A4 Audit Plan Form (IMP-IA-F01)."""
    plan = db.get(AuditPlan, plan_id)
    if plan is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Audit plan not found.")
    assert_in_scope(
        current_user,
        target_org_id=plan.organization_id,
        target_factory_id=plan.factory_id,
    )

    fac = db.get(Factory, plan.factory_id)
    audits = [
        a
        for a in db.execute(
            select(Audit)
            .where(Audit.organization_id == plan.organization_id, Audit.plan_id == plan.id)
            .order_by(Audit.id.asc())
        )
        .scalars()
        .all()
        if user_in_scope(
            current_user,
            target_org_id=a.organization_id,
            target_factory_id=a.factory_id,
            target_department_id=a.department_id,
        )
    ]
    plan_items = [
        it
        for it in db.execute(
            select(AuditPlanItem)
            .where(AuditPlanItem.organization_id == plan.organization_id, AuditPlanItem.plan_id == plan.id)
            .order_by(AuditPlanItem.planned_date.asc(), AuditPlanItem.id.asc())
        )
        .scalars()
        .all()
        if user_in_scope(
            current_user,
            target_org_id=it.organization_id,
            target_factory_id=it.factory_id,
            target_department_id=it.department_id,
        )
    ]
    dept_map = {
        d.id: d.name
        for d in db.execute(select(Department).where(Department.factory_id == plan.factory_id)).scalars().all()
    }
    item_rows = "".join(
        f"<tr><td>{idx}</td><td><strong>{esc(dept_map.get(it.department_id, it.department_id))}</strong></td>"
        f"<td>{esc(it.auditor_name) or '—'}</td><td>{esc(it.auditor_dept) or '—'}</td>"
        f"<td><code>{esc(it.audit_number) or '—'}</code></td>"
        f"<td>{esc(it.planned_date) or '—'}</td><td>{esc(it.actual_date) or '—'}</td><td>{esc(it.status)}</td></tr>"
        for idx, it in enumerate(plan_items, start=1)
    )
    items_section = ""
    if plan_items:
        items_section = f"""
  <h2>1. جدول توزيع المراجعين التفصيلي (Audit Distribution Schedule)</h2>
  <table class="data-tbl">
    <thead><tr><th>#</th><th>الإدارة</th><th>المراجع الداخلي</th><th>إدارة المراجع</th><th>رقم المراجعة</th><th>التاريخ المخطط</th><th>التاريخ الفعلي</th><th>الحالة</th></tr></thead>
    <tbody>{item_rows}</tbody>
  </table>"""
    audit_rows = "".join(
        f"<tr><td>{a.id}</td><td><code>{esc(a.audit_number)}</code></td><td>{esc(dept_map.get(a.department_id, a.department_id))}</td><td>{esc(a.status)}</td><td>v{a.version}</td></tr>"
        for a in audits
    ) or "<tr><td colspan='5'>لا توجد مراجعات مرتبطة بهذه الخطة بعد / No linked audits yet</td></tr>"

    body = (
        build_iso_header_html(
            form_title_ar="خطة المراجعة الداخلية الربعية (IMP-IA-F01)",
            form_code="IMP-IA-F01",
        )
        + f"""
  <table class="meta-strip">
    <tr>
      <td class="meta-lbl">المصنع / الموقع</td><td><strong>{esc(fac.name if fac else plan.factory_id)}</strong></td>
      <td class="meta-lbl">السنة / الربع</td><td><strong>{plan.year} — {esc(plan.quarter)}</strong></td>
    </tr>
    <tr>
      <td class="meta-lbl">حالة الخطة</td><td><strong>{esc(plan.status)}</strong></td>
      <td class="meta-lbl">تاريخ الاعتماد</td><td>{esc(plan.approved_at) or "غير معتمدة بعد"}</td>
    </tr>
  </table>
  {items_section}
  <h2>جدول المراجعات المدرجة ضمن الخطة</h2>
  <table class="data-tbl">
    <thead><tr><th>ID</th><th>رقم المراجعة</th><th>الإدارة</th><th>الحالة</th><th>الإصدار</th></tr></thead>
    <tbody>{audit_rows}</tbody>
  </table>"""
    )
    html_doc = wrap_a4_document(
        title=f"IMP-IA-F01 — {fac.name if fac else plan.factory_id} ({plan.year} {plan.quarter})",
        body_html=body,
        is_draft=(plan.status != "APPROVED"),
    )
    return Response(content=html_doc.encode("utf-8"), media_type="text/html; charset=utf-8")


@router.get("/audits/{audit_id}/print")
def print_audit_report_a4(
    audit_id: int,
    form: str = Query(default="F04", pattern=r"^F0[234]$"),
    current_user: AuthenticatedUser = Depends(require_permission("audit.view")),
    db: Session = Depends(get_db),
):
    """Official ISO 9001 A4 printable Audit Forms (IMP-IA-F02 / F03 / F04) with logo, docs, and 3-role signatures."""
    audit = db.get(Audit, audit_id)
    if audit is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Audit not found.")
    assert_in_scope(
        current_user,
        target_org_id=audit.organization_id,
        target_factory_id=audit.factory_id,
        target_department_id=audit.department_id,
    )

    fac = db.get(Factory, audit.factory_id)
    dept = db.get(Department, audit.department_id)
    responses = (
        db.execute(
            select(AuditResponse)
            .where(AuditResponse.audit_id == audit.id)
            .order_by(AuditResponse.checklist_item_id.asc())
        )
        .scalars()
        .all()
    )
    item_ids = [r.checklist_item_id for r in responses]
    items_map: dict[int, ChecklistItem] = {}
    if item_ids:
        for it in db.execute(select(ChecklistItem).where(ChecklistItem.id.in_(item_ids))).scalars().all():
            items_map[it.id] = it
    sigs = db.execute(select(AuditSignature).where(AuditSignature.audit_id == audit.id)).scalars().all()
    capas = db.execute(select(CapaAction).where(CapaAction.audit_id == audit.id)).scalars().all()
    ref_docs = (
        db.execute(
            select(ReferenceDocument)
            .where(
                ReferenceDocument.organization_id == audit.organization_id,
                ReferenceDocument.factory_id == audit.factory_id,
                ReferenceDocument.department_id == audit.department_id,
                ReferenceDocument.status == "active",
            )
            .order_by(ReferenceDocument.doc_code.asc())
        )
        .scalars()
        .all()
    )
    signer_ids = {s.signer_user_id for s in sigs}
    user_names: dict[int, str] = {}
    if signer_ids:
        for u in db.execute(select(User).where(User.id.in_(signer_ids))).scalars().all():
            user_names[u.id] = u.display_name

    form_titles = {
        "F02": ("إخطار المراجعة الداخلية (IMP-IA-F02)", "IMP-IA-F02"),
        "F03": ("قائمة الفحص والمراجعة الميدانية (IMP-IA-F03)", "IMP-IA-F03"),
        "F04": ("تقرير المراجعة الداخلية الرسمي (IMP-IA-F04)", "IMP-IA-F04"),
    }
    title_ar, form_code = form_titles[form]

    def _res_badge(res: str) -> str:
        if res == "COMPLIANT":
            return '<span class="badge-ok">مطابق (COMPLIANT)</span>'
        if res == "NON_COMPLIANT":
            return '<span class="badge-err">غير مطابق (NC)</span>'
        return '<span class="badge-warn">لا ينطبق (N/A)</span>'

    resp_rows = "".join(
        f"<tr><td><code>{esc(items_map[r.checklist_item_id].clause_ref if r.checklist_item_id in items_map else r.checklist_item_id)}</code></td>"
        f"<td>{esc(items_map[r.checklist_item_id].question if r.checklist_item_id in items_map else '—')}</td>"
        f"<td>{_res_badge(r.result)}</td><td>{esc(r.evidence_note)}</td><td><code>{esc(r.action_number)}</code></td></tr>"
        for r in responses
    ) or "<tr><td colspan='5'>لا توجد بنود فحص مسجلة / No checklist responses</td></tr>"

    capa_rows = "".join(
        f"<tr><td><code>{esc(c.action_number)}</code></td><td>{esc(c.description)}</td>"
        f"<td>{esc(c.responsible_person) or '—'}</td><td>{esc(c.due_date) or '—'}</td>"
        f"<td>{esc(c.voe_status)}</td><td>{esc(c.status)}</td></tr>"
        for c in capas
    ) or "<tr><td colspan='6'>لا توجد حالات عدم مطابقة / No CAPA records</td></tr>"

    meta_strip = f"""
  <table class="meta-strip">
    <tr>
      <td class="meta-lbl">المصنع / الموقع</td><td><strong>{esc(fac.name if fac else audit.factory_id)}</strong></td>
      <td class="meta-lbl">الإدارة</td><td><strong>{esc(dept.name if dept else audit.department_id)}</strong></td>
    </tr>
    <tr>
      <td class="meta-lbl">رقم المراجعة</td><td><code>{esc(audit.audit_number)}</code> (v{audit.version})</td>
      <td class="meta-lbl">الحالة / الإغلاق</td><td><strong>{esc(audit.status)}</strong> {f'— {str(audit.closed_at)[:10]}' if audit.closed_at else ''}</td>
    </tr>
  </table>"""

    docs_html = build_dual_docs_table_html(ref_docs) if form in ("F02", "F03") else ""
    sig_footer = build_three_signatures_footer_html(signatures=sigs, user_names=user_names, form_code=form_code)

    if form == "F02":
        sections_html = f"""
  <h2>1. نطاق وأهداف المراجعة</h2>
  <p>يُخطر مدير الإدارة المذكورة أعلاه بموعد تنفيذ المراجعة الداخلية وفق معايير نظام إدارة الجودة ISO 9001:2015.</p>
  <p><strong>ملاحظات / نطاق المراجعة:</strong> {esc(audit.summary_notes) or "—"}</p>
  {docs_html}
  {sig_footer}"""
    elif form == "F03":
        sections_html = f"""
  {docs_html}
  <h2>بنود قائمة الفحص الميداني (Checklist — {len(responses)} بند)</h2>
  <table class="data-tbl">
    <thead><tr><th>البند</th><th>السؤال</th><th>النتيجة</th><th>الدلائل / الملاحظات</th><th>رقم الإجراء</th></tr></thead>
    <tbody>{resp_rows}</tbody>
  </table>
  {sig_footer}"""
    else:
        comp_cnt = sum(1 for r in responses if r.result == "COMPLIANT")
        nc_cnt = sum(1 for r in responses if r.result == "NON_COMPLIANT")
        sections_html = f"""
  <h2>1. ملخص نتائج المراجعة</h2>
  <p>{esc(audit.summary_notes) or "—"} | <strong>مطابق:</strong> {comp_cnt} | <strong>غير مطابق:</strong> {nc_cnt} | <strong>CAPA:</strong> {len(capas)}</p>
  <h2>2. نتائج قائمة الفحص (Checklist)</h2>
  <table class="data-tbl">
    <thead><tr><th>البند</th><th>السؤال</th><th>النتيجة</th><th>الدلائل / الملاحظات</th><th>رقم الإجراء</th></tr></thead>
    <tbody>{resp_rows}</tbody>
  </table>
  <h2>3. الإجراءات التصحيحية والتحقق من الفعالية (CAPA & VoE)</h2>
  <table class="data-tbl">
    <thead><tr><th>رقم الإجراء</th><th>الوصف</th><th>المسؤول</th><th>الاستحقاق</th><th>VoE</th><th>الحالة</th></tr></thead>
    <tbody>{capa_rows}</tbody>
  </table>
  {sig_footer}"""

    body = build_iso_header_html(form_title_ar=title_ar, form_code=form_code) + meta_strip + sections_html
    html_doc = wrap_a4_document(
        title=f"{form_code} — {audit.audit_number}",
        body_html=body,
        is_draft=(audit.status != "CLOSED"),
    )
    return Response(content=html_doc.encode("utf-8"), media_type="text/html; charset=utf-8")


@router.get("/auditors/{auditor_id}/print")
def print_auditor_dossier_a4(
    auditor_id: int,
    current_user: AuthenticatedUser = Depends(require_permission("qual.view")),
    db: Session = Depends(get_db),
):
    """Official ISO 19011 A4 Auditor Qualification Dossier (profile + certificates + audit history)."""
    aud = db.get(Auditor, auditor_id)
    if aud is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Auditor not found.")
    if int(aud.organization_id) != int(current_user.organization_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Auditor outside organization scope.")
    if aud.factory_id is not None:
        assert_in_scope(current_user, target_org_id=aud.organization_id, target_factory_id=aud.factory_id)

    fac = db.get(Factory, aud.factory_id) if aud.factory_id else None
    hist_items = (
        db.execute(
            select(AuditPlanItem)
            .where(
                AuditPlanItem.organization_id == aud.organization_id,
                AuditPlanItem.auditor_name == aud.full_name,
            )
            .order_by(AuditPlanItem.planned_date.desc(), AuditPlanItem.id.desc())
        )
        .scalars()
        .all()
    )
    dept_map = {
        d.id: d.name
        for d in db.execute(select(Department).where(Department.organization_id == aud.organization_id)).scalars().all()
    }

    cert_rows = "".join(
        f"<tr><td>{idx}</td><td><strong>{esc(c.cert_title)}</strong></td><td>{esc(c.issuer) or '—'}</td>"
        f"<td>{esc(c.issue_date) or '—'}</td><td>{esc(c.expiry_date) or '—'}</td></tr>"
        for idx, c in enumerate(aud.certificates, start=1)
    ) or "<tr><td colspan='5'>لا توجد شهادات مسجلة بعد</td></tr>"

    hist_rows = "".join(
        f"<tr><td>{idx}</td><td><code>{esc(it.audit_number) or '—'}</code></td>"
        f"<td>{esc(dept_map.get(it.department_id, it.department_id))}</td>"
        f"<td>{esc(it.planned_date) or '—'}</td><td>{esc(it.actual_date) or '—'}</td><td>{esc(it.status)}</td></tr>"
        for idx, it in enumerate(hist_items, start=1)
    ) or "<tr><td colspan='6'>لا يوجد سجل مراجعات مسجل لهذا المراجع بعد</td></tr>"

    body = (
        build_iso_header_html(
            form_title_ar="ملف تأهيل واعتماد مراجع داخلي (ISO 19011)",
            form_code="IMS-AUD-QUAL",
        )
        + f"""
  <table class="meta-strip">
    <tr>
      <td class="meta-lbl">اسم المراجع</td><td><strong>{esc(aud.full_name)}</strong></td>
      <td class="meta-lbl">كود الموظف</td><td><code>{esc(aud.emp_code) or '—'}</code></td>
    </tr>
    <tr>
      <td class="meta-lbl">الوظيفة</td><td>{esc(aud.job_title) or '—'}</td>
      <td class="meta-lbl">الإدارة</td><td>{esc(aud.auditor_dept) or '—'}</td>
    </tr>
    <tr>
      <td class="meta-lbl">المصنع / النطاق</td><td>{esc(fac.name) if fac else 'الكل'}</td>
      <td class="meta-lbl">الدور بالفريق</td><td>{esc(aud.team_role)}</td>
    </tr>
    <tr>
      <td class="meta-lbl">المؤهل التدريبي</td><td>{esc(aud.qualification_degree) or '—'}</td>
      <td class="meta-lbl">حالة التأهيل</td><td><strong>{esc(aud.qualification_status)}</strong> ({esc(aud.approval_date) or '—'})</td>
    </tr>
  </table>
  <h2>1. الشهادات والدورات التدريبية المعتمدة ({len(aud.certificates)})</h2>
  <table class="data-tbl">
    <thead><tr><th>#</th><th>اسم الشهادة</th><th>الجهة المانحة</th><th>تاريخ الإصدار</th><th>تاريخ الانتهاء</th></tr></thead>
    <tbody>{cert_rows}</tbody>
  </table>
  <h2>2. سجل المراجعات الداخلية المنفّذة ({len(hist_items)})</h2>
  <table class="data-tbl">
    <thead><tr><th>#</th><th>رقم المراجعة</th><th>الإدارة</th><th>التاريخ المخطط</th><th>التاريخ الفعلي</th><th>الحالة</th></tr></thead>
    <tbody>{hist_rows}</tbody>
  </table>
  <div class="iso-footer">
    <div>معتمد وفق متطلبات تأهيل المراجعين ISO 19011</div>
    <div><strong>IMS-AUD-QUAL</strong> — Enterprise Audit Portal</div>
  </div>"""
    )
    html_doc = wrap_a4_document(title=f"IMS-AUD-QUAL — {aud.full_name}", body_html=body, is_draft=False)
    return Response(content=html_doc.encode("utf-8"), media_type="text/html; charset=utf-8")
