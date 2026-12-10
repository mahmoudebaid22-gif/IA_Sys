"""Single Source of Truth: Dynamic ISO 9001 / 19011 KPI Metric Registry & Evaluator.

Provides:
- 13 directly supported standard internal audit KPIs (8 visible by default, 5 in library)
- Zero-denominator protection (returns None + 'neutral' status color, never misleading 0% or 100%)
- Automatic exclusion of DRAFT and CANCELLED records
- Fail-closed organization/factory/department scope enforcement
- Saved Filter KPI Cards with deterministic filter merging (card factory/dept overrides global; global period applies AND-wise)
- Exact clause_ref TRIM/non-empty filtering for ISO Clause Coverage (#3) and Repeat Findings Rate (#8)
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.api.deps import AuthenticatedUser, user_in_scope
from backend.app.models.entities import (
    Audit,
    Auditor,
    AuditorCertificate,
    AuditPlan,
    AuditPlanItem,
    AuditResponse,
    CapaAction,
    ChecklistItem,
    ChecklistTemplate,
    DashboardKpiConfig,
)


def safe_pct(numerator: int | float, denominator: int | float, *, cap_100: bool = False) -> float | None:
    """Return rounded percentage, or None when denominator <= 0."""
    if denominator <= 0:
        return None
    val = (numerator / denominator) * 100.0
    if cap_100:
        val = min(100.0, val)
    return round(val, 1)


def safe_avg(values: list[float]) -> float | None:
    if not values:
        return None
    return round(sum(values) / len(values), 1)


def _norm_clause(clause_ref: str | None) -> str:
    return (clause_ref or "").strip()


def _parse_iso_date(val: str | None) -> date | None:
    s = (val or "").strip()
    if not s:
        return None
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        return None


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def compute_status_color(
    value: float | None,
    direction: str,
    green_threshold: float | None,
    yellow_threshold: float | None,
) -> str:
    """Compute green / yellow / red / neutral dynamically from value + direction + thresholds."""
    if value is None:
        return "neutral"
    if green_threshold is None and yellow_threshold is None:
        return "neutral"

    if direction == "HIGHER_IS_BETTER":
        if green_threshold is not None and value >= green_threshold:
            return "green"
        if yellow_threshold is not None and value >= yellow_threshold:
            return "yellow"
        return "red"

    # LOWER_IS_BETTER
    if green_threshold is not None and value <= green_threshold:
        return "green"
    if yellow_threshold is not None and value <= yellow_threshold:
        return "yellow"
    return "red"


@dataclass(frozen=True)
class KpiMetricDef:
    key: str
    name_ar: str
    name_en: str
    category: str
    unit: str  # "percent" | "days" | "count"
    direction: str  # "HIGHER_IS_BETTER" | "LOWER_IS_BETTER"
    default_green_threshold: float
    default_yellow_threshold: float
    supported_filters: tuple[str, ...]
    default_visible: bool


KPI_METRIC_LIST: tuple[KpiMetricDef, ...] = (
    # ---- 8 Core Metrics Visible by Default ----
    KpiMetricDef(
        key="audit_plan_completion_rate",
        name_ar="نسبة إنجاز خطة المراجعة",
        name_en="Audit Plan Completion Rate",
        category="planning",
        unit="percent",
        direction="HIGHER_IS_BETTER",
        default_green_threshold=90.0,
        default_yellow_threshold=75.0,
        supported_filters=("factory_id", "department_id"),
        default_visible=True,
    ),
    KpiMetricDef(
        key="audit_on_time_rate",
        name_ar="الالتزام بمواعيد تنفيذ المراجعات",
        name_en="On-Time Audit Execution Rate",
        category="planning",
        unit="percent",
        direction="HIGHER_IS_BETTER",
        default_green_threshold=90.0,
        default_yellow_threshold=75.0,
        supported_filters=("factory_id", "department_id"),
        default_visible=True,
    ),
    KpiMetricDef(
        key="overall_compliance_rate",
        name_ar="نسبة المطابقة الإجمالية",
        name_en="Overall Compliance Rate",
        category="compliance",
        unit="percent",
        direction="HIGHER_IS_BETTER",
        default_green_threshold=95.0,
        default_yellow_threshold=85.0,
        supported_filters=("factory_id", "department_id", "iso_clause_prefix"),
        default_visible=True,
    ),
    KpiMetricDef(
        key="findings_density",
        name_ar="كثافة الملاحظات لكل مراجعة",
        name_en="Findings Density per Audit",
        category="compliance",
        unit="count",
        direction="LOWER_IS_BETTER",
        default_green_threshold=1.0,
        default_yellow_threshold=3.0,
        supported_filters=("factory_id", "department_id", "iso_clause_prefix"),
        default_visible=True,
    ),
    KpiMetricDef(
        key="on_time_capa_closure_rate",
        name_ar="نسبة إغلاق CAPA في الموعد",
        name_en="On-Time CAPA Closure Rate",
        category="capa",
        unit="percent",
        direction="HIGHER_IS_BETTER",
        default_green_threshold=90.0,
        default_yellow_threshold=75.0,
        supported_filters=("factory_id", "department_id", "capa_source"),
        default_visible=True,
    ),
    KpiMetricDef(
        key="overdue_capa_rate",
        name_ar="نسبة CAPA المتأخرة",
        name_en="Overdue CAPA Rate",
        category="capa",
        unit="percent",
        direction="LOWER_IS_BETTER",
        default_green_threshold=5.0,
        default_yellow_threshold=15.0,
        supported_filters=("factory_id", "department_id", "capa_source"),
        default_visible=True,
    ),
    KpiMetricDef(
        key="capa_effectiveness_rate",
        name_ar="نسبة فاعلية CAPA (VoE)",
        name_en="CAPA Effectiveness Verification Rate",
        category="capa",
        unit="percent",
        direction="HIGHER_IS_BETTER",
        default_green_threshold=90.0,
        default_yellow_threshold=75.0,
        supported_filters=("factory_id", "department_id", "capa_source"),
        default_visible=True,
    ),
    KpiMetricDef(
        key="auditor_qualification_validity_rate",
        name_ar="نسبة صلاحية تأهيل المراجعين",
        name_en="Auditor Qualification Validity Rate",
        category="governance",
        unit="percent",
        direction="HIGHER_IS_BETTER",
        default_green_threshold=95.0,
        default_yellow_threshold=85.0,
        supported_filters=("factory_id",),
        default_visible=True,
    ),
    # ---- 5 Additional Standard Metrics in Library (Hidden by Default) ----
    KpiMetricDef(
        key="iso_clause_coverage_rate",
        name_ar="نسبة تغطية بنود المواصفة ISO",
        name_en="ISO Clause Coverage Rate",
        category="compliance",
        unit="percent",
        direction="HIGHER_IS_BETTER",
        default_green_threshold=90.0,
        default_yellow_threshold=75.0,
        supported_filters=("factory_id", "department_id", "iso_clause_prefix"),
        default_visible=False,
    ),
    KpiMetricDef(
        key="avg_audit_report_days",
        name_ar="متوسط زمن إصدار تقرير المراجعة",
        name_en="Avg Audit Report Turnaround (Days)",
        category="planning",
        unit="days",
        direction="LOWER_IS_BETTER",
        default_green_threshold=7.0,
        default_yellow_threshold=14.0,
        supported_filters=("factory_id", "department_id"),
        default_visible=False,
    ),
    KpiMetricDef(
        key="repeat_findings_rate",
        name_ar="نسبة الملاحظات المتكررة",
        name_en="Repeat Findings Rate",
        category="compliance",
        unit="percent",
        direction="LOWER_IS_BETTER",
        default_green_threshold=5.0,
        default_yellow_threshold=15.0,
        supported_filters=("factory_id", "department_id", "iso_clause_prefix"),
        default_visible=False,
    ),
    KpiMetricDef(
        key="avg_capa_cycle_days",
        name_ar="متوسط زمن إغلاق CAPA بالأيام",
        name_en="Avg CAPA Closure Cycle Time (Days)",
        category="capa",
        unit="days",
        direction="LOWER_IS_BETTER",
        default_green_threshold=30.0,
        default_yellow_threshold=60.0,
        supported_filters=("factory_id", "department_id", "capa_source"),
        default_visible=False,
    ),
    KpiMetricDef(
        key="capa_reopen_rate",
        name_ar="نسبة إعادة فتح CAPA",
        name_en="CAPA Reopen Rate",
        category="capa",
        unit="percent",
        direction="LOWER_IS_BETTER",
        default_green_threshold=5.0,
        default_yellow_threshold=15.0,
        supported_filters=("factory_id", "department_id", "capa_source"),
        default_visible=False,
    ),
)

KPI_METRIC_MAP: dict[str, KpiMetricDef] = {m.key: m for m in KPI_METRIC_LIST}


def get_catalog_dicts() -> list[dict[str, Any]]:
    return [
        {
            "key": m.key,
            "name_ar": m.name_ar,
            "name_en": m.name_en,
            "category": m.category,
            "unit": m.unit,
            "direction": m.direction,
            "default_green_threshold": m.default_green_threshold,
            "default_yellow_threshold": m.default_yellow_threshold,
            "supported_filters": list(m.supported_filters),
            "default_visible": m.default_visible,
        }
        for m in KPI_METRIC_LIST
    ]


def parse_filters_json(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except (ValueError, TypeError):
        return {}


def ensure_default_kpi_configs(db: Session, organization_id: int) -> list[DashboardKpiConfig]:
    """Ensure the organization has default KPI configs seeded (8 visible, 5 hidden)."""
    existing = (
        db.execute(
            select(DashboardKpiConfig)
            .where(DashboardKpiConfig.organization_id == organization_id)
            .order_by(DashboardKpiConfig.display_order.asc(), DashboardKpiConfig.id.asc())
        )
        .scalars()
        .all()
    )
    if existing:
        return list(existing)

    seeded: list[DashboardKpiConfig] = []
    for idx, m in enumerate(KPI_METRIC_LIST, start=1):
        cfg = DashboardKpiConfig(
            organization_id=organization_id,
            metric_key=m.key,
            custom_title_ar="",
            custom_title_en="",
            is_visible=m.default_visible,
            display_order=idx,
            green_threshold=m.default_green_threshold,
            yellow_threshold=m.default_yellow_threshold,
            filters_json="{}",
        )
        db.add(cfg)
        seeded.append(cfg)
    db.commit()
    for cfg in seeded:
        db.refresh(cfg)
    return seeded


class _ScopedOrgSnapshot:
    """In-memory fail-closed scoped snapshot for fast multi-card KPI evaluation (zero N+1 queries)."""

    def __init__(self, db: Session, current_user: AuthenticatedUser) -> None:
        org_id = current_user.organization_id
        self.plans = [
            p
            for p in db.execute(select(AuditPlan).where(AuditPlan.organization_id == org_id)).scalars().all()
            if user_in_scope(current_user, target_org_id=p.organization_id, target_factory_id=p.factory_id)
        ]
        self.plan_map = {p.id: p for p in self.plans}

        self.plan_items = [
            pi
            for pi in db.execute(select(AuditPlanItem).where(AuditPlanItem.organization_id == org_id)).scalars().all()
            if user_in_scope(
                current_user,
                target_org_id=pi.organization_id,
                target_factory_id=pi.factory_id,
                target_department_id=pi.department_id,
            )
        ]

        self.audits = [
            a
            for a in db.execute(select(Audit).where(Audit.organization_id == org_id)).scalars().all()
            if user_in_scope(
                current_user,
                target_org_id=a.organization_id,
                target_factory_id=a.factory_id,
                target_department_id=a.department_id,
            )
        ]
        self.audit_map = {a.id: a for a in self.audits}
        audit_ids = set(self.audit_map.keys())

        self.responses = (
            db.execute(
                select(AuditResponse).where(
                    AuditResponse.organization_id == org_id,
                    AuditResponse.audit_id.in_(audit_ids),
                )
            )
            .scalars()
            .all()
            if audit_ids
            else []
        )

        self.templates = [
            t
            for t in db.execute(select(ChecklistTemplate).where(ChecklistTemplate.organization_id == org_id)).scalars().all()
            if user_in_scope(
                current_user,
                target_org_id=t.organization_id,
                target_factory_id=t.factory_id,
                target_department_id=t.department_id,
            )
        ]
        tpl_ids = {t.id for t in self.templates}
        self.tpl_map = {t.id: t for t in self.templates}

        self.checklist_items = (
            db.execute(select(ChecklistItem).where(ChecklistItem.template_id.in_(tpl_ids))).scalars().all()
            if tpl_ids
            else []
        )
        self.item_map = {it.id: it for it in self.checklist_items}
        # Also include any checklist items referenced by responses even if template was scoped differently
        missing_item_ids = {r.checklist_item_id for r in self.responses} - set(self.item_map.keys())
        if missing_item_ids:
            for it in db.execute(select(ChecklistItem).where(ChecklistItem.id.in_(missing_item_ids))).scalars().all():
                self.item_map[it.id] = it

        self.capas = [
            c
            for c in db.execute(select(CapaAction).where(CapaAction.organization_id == org_id)).scalars().all()
            if user_in_scope(
                current_user,
                target_org_id=c.organization_id,
                target_factory_id=c.factory_id,
                target_department_id=c.department_id,
            )
        ]

        self.auditors = [
            au
            for au in db.execute(select(Auditor).where(Auditor.organization_id == org_id)).scalars().all()
            if (
                au.factory_id is None
                or user_in_scope(current_user, target_org_id=au.organization_id, target_factory_id=au.factory_id)
            )
        ]
        auditor_ids = {au.id for au in self.auditors}
        certs = (
            db.execute(
                select(AuditorCertificate).where(
                    AuditorCertificate.organization_id == org_id,
                    AuditorCertificate.auditor_id.in_(auditor_ids),
                )
            )
            .scalars()
            .all()
            if auditor_ids
            else []
        )
        self.certs_by_auditor: dict[int, list[AuditorCertificate]] = {}
        for cert in certs:
            self.certs_by_auditor.setdefault(cert.auditor_id, []).append(cert)

        # Precompute NC action keys for capa_source filtering
        self.nc_action_keys = {
            (r.audit_id, (r.action_number or "").strip().upper())
            for r in self.responses
            if r.result == "NON_COMPLIANT" and (r.action_number or "").strip()
        }

    def audit_period(self, a: Audit) -> tuple[int, str]:
        if a.plan_id and a.plan_id in self.plan_map:
            pl = self.plan_map[a.plan_id]
            return int(pl.year), str(pl.quarter)
        dt = a.closed_at or a.created_at
        yr = int(dt.year) if dt else date.today().year
        m = int(dt.month) if dt else 1
        return yr, f"Q{((m - 1) // 3) + 1}"

    def plan_item_period(self, pi: AuditPlanItem) -> tuple[int, str]:
        if pi.plan_id in self.plan_map:
            pl = self.plan_map[pi.plan_id]
            return int(pl.year), str(pl.quarter)
        pd = _parse_iso_date(pi.planned_date)
        if pd:
            return pd.year, f"Q{((pd.month - 1) // 3) + 1}"
        return date.today().year, "Q1"

    def capa_period(self, c: CapaAction) -> tuple[int, str]:
        if c.audit_id in self.audit_map:
            return self.audit_period(self.audit_map[c.audit_id])
        dt = c.created_at
        yr = int(dt.year) if dt else date.today().year
        m = int(dt.month) if dt else 1
        return yr, f"Q{((m - 1) // 3) + 1}"


def _merge_filters(global_filters: dict[str, Any], card_filters: dict[str, Any]) -> dict[str, Any]:
    """Merge global dashboard filters with card-level saved filters.

    - Card's factory_id overrides global factory_id when specified on the card.
    - Card's department_id overrides global department_id when specified on the card.
    - Global year / quarter / include_drafts apply AND-wise.
    """
    eff_factory = card_filters.get("factory_id")
    if eff_factory is None or eff_factory == "":
        eff_factory = global_filters.get("factory_id")
    else:
        eff_factory = int(eff_factory)

    eff_dept = card_filters.get("department_id")
    if eff_dept is None or eff_dept == "":
        eff_dept = global_filters.get("department_id")
    else:
        eff_dept = int(eff_dept)

    return {
        "factory_id": int(eff_factory) if eff_factory not in (None, "") else None,
        "department_id": int(eff_dept) if eff_dept not in (None, "") else None,
        "year": global_filters.get("year"),
        "quarter": global_filters.get("quarter"),
        "include_drafts": bool(global_filters.get("include_drafts", False)),
        "iso_clause_prefix": _norm_clause(card_filters.get("iso_clause_prefix")),
        "capa_source": (card_filters.get("capa_source") or "").strip().lower(),
    }


def _filter_audits(snap: _ScopedOrgSnapshot, f: dict[str, Any]) -> list[Audit]:
    res: list[Audit] = []
    for a in snap.audits:
        if not f["include_drafts"] and a.status == "DRAFT":
            continue
        if f["factory_id"] is not None and a.factory_id != f["factory_id"]:
            continue
        if f["department_id"] is not None and a.department_id != f["department_id"]:
            continue
        yr, q = snap.audit_period(a)
        if f["year"] is not None and yr != f["year"]:
            continue
        if f["quarter"] is not None and q != f["quarter"]:
            continue
        res.append(a)
    return res


def _filter_plan_items(snap: _ScopedOrgSnapshot, f: dict[str, Any]) -> list[AuditPlanItem]:
    res: list[AuditPlanItem] = []
    for pi in snap.plan_items:
        if pi.status == "CANCELLED":
            continue
        if f["factory_id"] is not None and pi.factory_id != f["factory_id"]:
            continue
        if f["department_id"] is not None and pi.department_id != f["department_id"]:
            continue
        yr, q = snap.plan_item_period(pi)
        if f["year"] is not None and yr != f["year"]:
            continue
        if f["quarter"] is not None and q != f["quarter"]:
            continue
        res.append(pi)
    return res


def _filter_capas(snap: _ScopedOrgSnapshot, f: dict[str, Any]) -> list[CapaAction]:
    res: list[CapaAction] = []
    for c in snap.capas:
        if c.status in ("DRAFT", "CANCELLED"):
            continue
        if f["factory_id"] is not None and c.factory_id != f["factory_id"]:
            continue
        if f["department_id"] is not None and c.department_id != f["department_id"]:
            continue
        yr, q = snap.capa_period(c)
        if f["year"] is not None and yr != f["year"]:
            continue
        if f["quarter"] is not None and q != f["quarter"]:
            continue
        src = f["capa_source"]
        if src in ("nc_linked", "manual"):
            is_nc = (c.audit_id, (c.action_number or "").strip().upper()) in snap.nc_action_keys
            if src == "nc_linked" and not is_nc:
                continue
            if src == "manual" and is_nc:
                continue
        res.append(c)
    return res


def _evaluate_metric(
    metric_key: str,
    snap: _ScopedOrgSnapshot,
    f: dict[str, Any],
) -> tuple[float | None, int | None, int | None]:
    """Return (value, numerator, denominator) for a single metric_key."""
    today = date.today()
    clause_prefix = f["iso_clause_prefix"]

    if metric_key == "audit_plan_completion_rate":
        items = _filter_plan_items(snap, f)
        denom = len(items)
        completed = 0
        for pi in items:
            linked = snap.audit_map.get(pi.linked_audit_id) if pi.linked_audit_id else None
            if pi.status == "COMPLETED" or (linked is not None and linked.status == "CLOSED"):
                completed += 1
        return safe_pct(completed, denom), completed, denom

    if metric_key == "audit_on_time_rate":
        items = _filter_plan_items(snap, f)
        evaluated = 0
        on_time = 0
        for pi in items:
            pd = _parse_iso_date(pi.planned_date)
            ad = _parse_iso_date(pi.actual_date)
            if pd and ad:
                evaluated += 1
                if ad <= pd:
                    on_time += 1
        return safe_pct(on_time, evaluated), on_time, evaluated

    if metric_key == "iso_clause_coverage_rate":
        # Active templates' non-empty trimmed clauses within filter
        all_clauses: set[str] = set()
        for it in snap.checklist_items:
            tpl = snap.tpl_map.get(it.template_id)
            if not tpl or tpl.status != "active":
                continue
            if f["factory_id"] is not None and tpl.factory_id != f["factory_id"]:
                continue
            if f["department_id"] is not None and tpl.department_id != f["department_id"]:
                continue
            cl = _norm_clause(it.clause_ref)
            if not cl:
                continue
            if clause_prefix and not cl.startswith(clause_prefix):
                continue
            all_clauses.add(cl)

        audits = _filter_audits(snap, f)
        audit_ids = {a.id for a in audits}
        covered: set[str] = set()
        for r in snap.responses:
            if r.audit_id not in audit_ids:
                continue
            it = snap.item_map.get(r.checklist_item_id)
            cl = _norm_clause(it.clause_ref if it else "")
            if not cl:
                continue
            if clause_prefix and not cl.startswith(clause_prefix):
                continue
            if cl in all_clauses:
                covered.add(cl)
        return safe_pct(len(covered), len(all_clauses)), len(covered), len(all_clauses)

    if metric_key == "avg_audit_report_days":
        audits = _filter_audits(snap, f)
        durations: list[float] = []
        for a in audits:
            if a.status == "CLOSED" and a.closed_at and a.created_at:
                dt_start = _ensure_utc(a.created_at)
                dt_end = _ensure_utc(a.closed_at)
                if dt_start and dt_end and dt_end >= dt_start:
                    durations.append((dt_end - dt_start).total_seconds() / 86400.0)
        return safe_avg(durations), None, len(durations)

    if metric_key == "overall_compliance_rate":
        audits = _filter_audits(snap, f)
        audit_ids = {a.id for a in audits}
        compliant = 0
        non_compliant = 0
        for r in snap.responses:
            if r.audit_id not in audit_ids:
                continue
            if clause_prefix:
                it = snap.item_map.get(r.checklist_item_id)
                cl = _norm_clause(it.clause_ref if it else "")
                if not cl or not cl.startswith(clause_prefix):
                    continue
            if r.result == "COMPLIANT":
                compliant += 1
            elif r.result == "NON_COMPLIANT":
                non_compliant += 1
        denom = compliant + non_compliant
        return safe_pct(compliant, denom), compliant, denom

    if metric_key == "findings_density":
        audits = _filter_audits(snap, f)
        denom = len(audits)
        if denom == 0:
            return None, 0, 0
        audit_ids = {a.id for a in audits}
        nc_cnt = 0
        for r in snap.responses:
            if r.audit_id not in audit_ids or r.result != "NON_COMPLIANT":
                continue
            if clause_prefix:
                it = snap.item_map.get(r.checklist_item_id)
                cl = _norm_clause(it.clause_ref if it else "")
                if not cl or not cl.startswith(clause_prefix):
                    continue
            nc_cnt += 1
        return round(nc_cnt / denom, 2), nc_cnt, denom

    if metric_key == "repeat_findings_rate":
        audits = _filter_audits(snap, f)
        # If no explicit year/quarter filter is active, scope to the last 12 months
        if f["year"] is None and f["quarter"] is None:
            cutoff = datetime.now(timezone.utc) - timedelta(days=365)
            audits = [
                a for a in audits if (_ensure_utc(a.closed_at or a.created_at) or datetime.now(timezone.utc)) >= cutoff
            ]
        audit_ids = {a.id for a in audits}
        dept_clause_audits: dict[tuple[int, str], set[int]] = {}
        nc_entries: list[tuple[int, str]] = []
        for r in snap.responses:
            if r.audit_id not in audit_ids or r.result != "NON_COMPLIANT":
                continue
            it = snap.item_map.get(r.checklist_item_id)
            cl = _norm_clause(it.clause_ref if it else "")
            if not cl:
                continue
            if clause_prefix and not cl.startswith(clause_prefix):
                continue
            a = snap.audit_map.get(r.audit_id)
            if not a:
                continue
            key = (a.department_id, cl)
            dept_clause_audits.setdefault(key, set()).add(a.id)
            nc_entries.append(key)

        denom = len(nc_entries)
        repeat_cnt = sum(1 for key in nc_entries if len(dept_clause_audits.get(key, set())) > 1)
        return safe_pct(repeat_cnt, denom), repeat_cnt, denom

    if metric_key == "on_time_capa_closure_rate":
        capas = _filter_capas(snap, f)
        evaluated = 0
        on_time = 0
        for c in capas:
            if c.status == "CLOSED" and c.closed_at:
                dd = _parse_iso_date(c.due_date)
                if dd:
                    evaluated += 1
                    closed_d = (_ensure_utc(c.closed_at) or c.closed_at).date()
                    if closed_d <= dd:
                        on_time += 1
        return safe_pct(on_time, evaluated), on_time, evaluated

    if metric_key == "overdue_capa_rate":
        capas = [c for c in _filter_capas(snap, f) if c.status != "CLOSED"]
        denom = len(capas)
        overdue = 0
        for c in capas:
            dd = _parse_iso_date(c.due_date)
            if dd and dd < today:
                overdue += 1
        return safe_pct(overdue, denom), overdue, denom

    if metric_key == "avg_capa_cycle_days":
        capas = _filter_capas(snap, f)
        durations: list[float] = []
        for c in capas:
            if c.status == "CLOSED" and c.closed_at and c.created_at:
                dt_start = _ensure_utc(c.created_at)
                dt_end = _ensure_utc(c.closed_at)
                if dt_start and dt_end and dt_end >= dt_start:
                    durations.append((dt_end - dt_start).total_seconds() / 86400.0)
        return safe_avg(durations), None, len(durations)

    if metric_key == "capa_effectiveness_rate":
        capas = _filter_capas(snap, f)
        eff = sum(1 for c in capas if c.voe_status == "EFFECTIVE")
        not_eff = sum(1 for c in capas if c.voe_status == "NOT_EFFECTIVE")
        denom = eff + not_eff
        return safe_pct(eff, denom), eff, denom

    if metric_key == "capa_reopen_rate":
        capas = _filter_capas(snap, f)
        denom = len(capas)
        reopened = sum(1 for c in capas if (c.reopen_count or 0) > 0)
        return safe_pct(reopened, denom), reopened, denom

    if metric_key == "auditor_qualification_validity_rate":
        auditors = [
            au
            for au in snap.auditors
            if f["factory_id"] is None or au.factory_id == f["factory_id"]
        ]
        denom = len(auditors)
        valid_cnt = 0
        for au in auditors:
            status_ok = (au.qualification_status or "").strip() not in ("غير مؤهل", "موقوف", "expired", "inactive")
            certs = snap.certs_by_auditor.get(au.id, [])
            has_expired_cert = any(
                (exp := _parse_iso_date(cert.expiry_date)) is not None and exp < today
                for cert in certs
            )
            if status_ok and not has_expired_cert:
                valid_cnt += 1
        return safe_pct(valid_cnt, denom), valid_cnt, denom

    return None, None, 0


def evaluate_dashboard_kpi_cards(
    db: Session,
    current_user: AuthenticatedUser,
    *,
    factory_id: int | None = None,
    department_id: int | None = None,
    year: int | None = None,
    quarter: str | None = None,
    include_drafts: bool = False,
    only_visible: bool = True,
) -> list[dict[str, Any]]:
    """Evaluate all configured KPI cards for current_user's org using the single Metric Registry."""
    configs = ensure_default_kpi_configs(db, current_user.organization_id)
    if only_visible:
        configs = [c for c in configs if c.is_visible]

    snap = _ScopedOrgSnapshot(db, current_user)
    global_filters = {
        "factory_id": factory_id,
        "department_id": department_id,
        "year": year,
        "quarter": quarter,
        "include_drafts": include_drafts,
    }

    cards: list[dict[str, Any]] = []
    for cfg in configs:
        mdef = KPI_METRIC_MAP.get(cfg.metric_key)
        if not mdef:
            continue
        card_filters = parse_filters_json(cfg.filters_json)
        eff_filters = _merge_filters(global_filters, card_filters)
        val, num, denom = _evaluate_metric(mdef.key, snap, eff_filters)
        green_t = cfg.green_threshold if cfg.green_threshold is not None else mdef.default_green_threshold
        yellow_t = cfg.yellow_threshold if cfg.yellow_threshold is not None else mdef.default_yellow_threshold
        color = compute_status_color(val, mdef.direction, green_t, yellow_t)

        cards.append(
            {
                "config_id": cfg.id,
                "metric_key": mdef.key,
                "title_ar": cfg.custom_title_ar.strip() or mdef.name_ar,
                "title_en": cfg.custom_title_en.strip() or mdef.name_en,
                "category": mdef.category,
                "unit": mdef.unit,
                "direction": mdef.direction,
                "value": val,
                "numerator": num,
                "denominator": denom,
                "status_color": color,
                "green_threshold": green_t,
                "yellow_threshold": yellow_t,
                "display_order": cfg.display_order,
                "is_visible": cfg.is_visible,
                "filters": card_filters,
            }
        )
    return cards
