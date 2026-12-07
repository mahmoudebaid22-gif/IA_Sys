import csv
import html
import io

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.api.deps import AuthenticatedUser, assert_in_scope, get_db, require_permission, user_in_scope
from backend.app.models.entities import (
    Audit,
    AuditPlan,
    AuditResponse,
    AuditSignature,
    CapaAction,
    ChecklistItem,
    Department,
    Factory,
)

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
    cancelled_capas: int = 0
    audit_completion_pct: float
    capa_closure_pct: float = 0.0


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


def _csv_safe(value: object) -> str:
    """Prevent Excel CSV formula injection while preserving Arabic/Unicode text."""
    text = str(value if value is not None else "")
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


@router.get("/kpis", response_model=ExecutiveKpisOut)
def get_executive_kpis(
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
    audits = [
        a
        for a in db.execute(select(Audit).where(Audit.organization_id == current_user.organization_id)).scalars().all()
        if user_in_scope(
            current_user,
            target_org_id=a.organization_id,
            target_factory_id=a.factory_id,
            target_department_id=a.department_id,
        )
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

    total_audits = len(audits)
    closed_audits = sum(1 for a in audits if a.status == "CLOSED")
    closed_capas = sum(1 for c in capas if c.status == "CLOSED")
    cancelled_capas = sum(1 for c in capas if c.status == "CANCELLED")
    active_capas = len(capas) - cancelled_capas
    open_capas = active_capas - closed_capas
    completion_pct = round((closed_audits / total_audits) * 100.0, 1) if total_audits > 0 else 0.0
    capa_closure_pct = round((closed_capas / active_capas) * 100.0, 1) if active_capas > 0 else 0.0

    return ExecutiveKpisOut(
        total_plans=len(plans),
        approved_plans=sum(1 for p in plans if p.status == "APPROVED"),
        total_audits=total_audits,
        closed_audits=closed_audits,
        open_audits=total_audits - closed_audits,
        total_capas=len(capas),
        open_capas=open_capas,
        closed_capas=closed_capas,
        cancelled_capas=cancelled_capas,
        audit_completion_pct=completion_pct,
        capa_closure_pct=capa_closure_pct,
    )


@router.get("/management-review", response_model=ManagementReviewOut)
def get_management_review(
    current_user: AuthenticatedUser = Depends(require_permission("audit.view")),
    db: Session = Depends(get_db),
):
    """ISO 9001 Clause 9.3 Management Review Pack — strictly scoped per organization/factory/department."""
    kpis = get_executive_kpis(current_user=current_user, db=db)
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


@router.get("/management-review/print")
def print_management_review_a4(
    current_user: AuthenticatedUser = Depends(require_permission("audit.view")),
    db: Session = Depends(get_db),
):
    """Server-rendered, XSS-escaped Arabic/RTL A4 Management Review Summary (ISO 9001 Clause 9.3)."""
    pack = get_management_review(current_user=current_user, db=db)
    esc = lambda v: html.escape(str(v or ""), quote=True)
    fac_rows = "".join(
        f"<tr><td>{esc(f.factory_code)}</td><td>{esc(f.factory_name)}</td><td>{f.total_audits}</td><td>{f.closed_audits}</td><td>{f.open_capas}</td><td>{f.closed_capas}</td></tr>"
        for f in pack.by_factory
    ) or "<tr><td colspan='6'>لا توجد مصانع ضمن النطاق / No factories in scope</td></tr>"

    html_doc = f"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="UTF-8" />
<title>تقرير مراجعة الإدارة — Management Review Pack</title>
<style>
  @page {{ size: A4; margin: 14mm; }}
  body {{ font-family: "Segoe UI", Tahoma, Arial, sans-serif; color: #0f172a; margin: 0; padding: 18px; }}
  .hdr {{ border-bottom: 3px solid #183b63; padding-bottom: 10px; margin-bottom: 16px; }}
  .hdr h1 {{ margin: 0; font-size: 18px; color: #183b63; }}
  table {{ width: 100%; border-collapse: collapse; margin: 10px 0 18px 0; font-size: 13px; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 6px 8px; text-align: right; }}
  th {{ background: #f1f5f9; color: #183b63; }}
  @media print {{ .no-print {{ display: none; }} }}
</style>
</head>
<body>
  <div class="no-print" style="margin-bottom:12px;">
    <button onclick="window.print()" style="padding:8px 16px;background:#183b63;color:#fff;border:none;border-radius:6px;cursor:pointer;">طباعة / حفظ PDF (A4)</button>
  </div>
  <div class="hdr">
    <h1>باقة مراجعة الإدارة — ISO 9001 (بند 9.3)</h1>
    <div>نطاق التقرير: <strong>{esc(current_user.display_name)} ({esc(current_user.role_key)})</strong></div>
  </div>
  <h2>1. المؤشرات التنفيذية المجمّعة (KPIs)</h2>
  <table>
    <thead><tr><th>إجمالي الخطط</th><th>المعتمدة</th><th>المراجعات</th><th>المغلقة</th><th>نسبة إنجاز المراجعات</th><th>CAPA مفتوحة</th><th>CAPA مغلقة</th><th>نسبة إغلاق CAPA</th></tr></thead>
    <tbody><tr><td>{pack.kpis.total_plans}</td><td>{pack.kpis.approved_plans}</td><td>{pack.kpis.total_audits}</td><td>{pack.kpis.closed_audits}</td><td>{pack.kpis.audit_completion_pct}%</td><td>{pack.kpis.open_capas}</td><td>{pack.kpis.closed_capas}</td><td>{pack.kpis.capa_closure_pct}%</td></tr></tbody>
  </table>
  <h2>2. التفصيل حسب المصنع / الموقع</h2>
  <table>
    <thead><tr><th>الكود</th><th>المصنع</th><th>إجمالي المراجعات</th><th>المغلقة</th><th>CAPA مفتوحة</th><th>CAPA مغلقة</th></tr></thead>
    <tbody>{fac_rows}</tbody>
  </table>
</body>
</html>"""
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
    dept_map = {
        d.id: d.name
        for d in db.execute(select(Department).where(Department.factory_id == plan.factory_id)).scalars().all()
    }
    esc = lambda v: html.escape(str(v or ""), quote=True)
    audit_rows = "".join(
        f"<tr><td>{a.id}</td><td>{esc(a.audit_number)}</td><td>{esc(dept_map.get(a.department_id, a.department_id))}</td><td>{esc(a.status)}</td><td>v{a.version}</td></tr>"
        for a in audits
    ) or "<tr><td colspan='5'>لا توجد مراجعات مرتبطة بهذه الخطة بعد / No linked audits yet</td></tr>"

    html_doc = f"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="UTF-8" />
<title>IMP-IA-F01 — {esc(fac.name if fac else plan.factory_id)} ({plan.year} {esc(plan.quarter)})</title>
<style>
  @page {{ size: A4; margin: 14mm; }}
  body {{ font-family: "Segoe UI", Tahoma, Arial, sans-serif; color: #0f172a; margin: 0; padding: 18px; }}
  .hdr {{ border-bottom: 3px solid #183b63; padding-bottom: 10px; margin-bottom: 16px; display: flex; justify-content: space-between; align-items: center; }}
  .hdr h1 {{ margin: 0; font-size: 18px; color: #183b63; }}
  table {{ width: 100%; border-collapse: collapse; margin: 10px 0 18px 0; font-size: 13px; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 6px 8px; text-align: right; }}
  th {{ background: #f1f5f9; color: #183b63; }}
  @media print {{ .no-print {{ display: none; }} }}
</style>
</head>
<body>
  <div class="no-print" style="margin-bottom:12px;">
    <button onclick="window.print()" style="padding:8px 16px;background:#183b63;color:#fff;border:none;border-radius:6px;cursor:pointer;">طباعة / حفظ PDF (A4)</button>
  </div>
  <div class="hdr">
    <div>
      <h1>خطة المراجعة الداخلية الربعية (IMP-IA-F01)</h1>
      <div>السنة: <strong>{plan.year}</strong> | الربع: <strong>{esc(plan.quarter)}</strong> | الحالة: <strong>{esc(plan.status)}</strong></div>
    </div>
    <div>
      <div>المصنع: <strong>{esc(fac.name if fac else plan.factory_id)}</strong></div>
      <div>تاريخ الاعتماد (UTC): <strong>{esc(plan.approved_at) or "غير معتمدة بعد"}</strong></div>
    </div>
  </div>
  <h2>جدول المراجعات المدرجة ضمن الخطة</h2>
  <table>
    <thead><tr><th>ID</th><th>رقم المراجعة</th><th>الإدارة</th><th>الحالة</th><th>الإصدار</th></tr></thead>
    <tbody>{audit_rows}</tbody>
  </table>
</body>
</html>"""
    return Response(content=html_doc.encode("utf-8"), media_type="text/html; charset=utf-8")


@router.get("/audits/{audit_id}/print")
def print_audit_report_a4(
    audit_id: int,
    form: str = Query(default="F04", pattern=r"^F0[234]$"),
    current_user: AuthenticatedUser = Depends(require_permission("audit.view")),
    db: Session = Depends(get_db),
):
    """Server-rendered, XSS-escaped official A4 printable Audit Forms (IMP-IA-F02 / F03 / F04)."""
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

    esc = lambda v: html.escape(str(v or ""), quote=True)
    form_titles = {
        "F02": ("إخطار المراجعة الداخلية (IMP-IA-F02)", "IMP-IA-F02"),
        "F03": ("قائمة الفحص والمراجعة الميدانية (IMP-IA-F03)", "IMP-IA-F03"),
        "F04": ("تقرير المراجعة الداخلية الرسمي (IMP-IA-F04)", "IMP-IA-F04"),
    }
    title_ar, form_code = form_titles[form]

    resp_rows = "".join(
        f"<tr><td>{esc(items_map[r.checklist_item_id].clause_ref if r.checklist_item_id in items_map else r.checklist_item_id)}</td>"
        f"<td>{esc(items_map[r.checklist_item_id].question if r.checklist_item_id in items_map else '—')}</td>"
        f"<td>{esc(r.result)}</td><td>{esc(r.evidence_note)}</td><td>{esc(r.action_number)}</td></tr>"
        for r in responses
    ) or "<tr><td colspan='5'>لا توجد بنود فحص مسجلة / No checklist responses</td></tr>"

    sig_rows = "".join(
        f"<tr><td>{esc(s.form_code)}</td><td>{esc(s.role_key)}</td><td>User #{s.signer_user_id}</td><td><code>{esc(s.payload_hash[:16])}...</code></td><td>{esc(s.signed_at)}</td></tr>"
        for s in sigs
    ) or "<tr><td colspan='5'>لا توجد توقيعات / No signatures</td></tr>"

    capa_rows = "".join(
        f"<tr><td>{esc(c.action_number)}</td><td>{esc(c.description)}</td><td>{esc(c.status)}</td></tr>"
        for c in capas
    ) or "<tr><td colspan='3'>لا توجد حالات عدم مطابقة / No CAPA records</td></tr>"

    sections_html = ""
    if form == "F02":
        sections_html = f"""
  <h2>1. نطاق وأهداف المراجعة</h2>
  <p>يُخطر مدير الإدارة المذكورة أعلاه بموعد تنفيذ المراجعة الداخلية وفق معايير نظام إدارة الجودة ISO 9001.</p>
  <p><strong>ملاحظات / نطاق المراجعة:</strong> {esc(audit.summary_notes) or "—"}</p>
  <h2>2. التوقيعات الإلكترونية</h2>
  <table><thead><tr><th>النموذج</th><th>الدور</th><th>الموقّع</th><th>البصمة</th><th>التوقيت (UTC)</th></tr></thead><tbody>{sig_rows}</tbody></table>"""
    elif form == "F03":
        sections_html = f"""
  <h2>1. بنود قائمة الفحص الميداني (Checklist)</h2>
  <table><thead><tr><th>البند</th><th>السؤال</th><th>النتيجة</th><th>الدلائل / الملاحظات</th><th>رقم الإجراء</th></tr></thead><tbody>{resp_rows}</tbody></table>
  <h2>2. التوقيعات الإلكترونية</h2>
  <table><thead><tr><th>النموذج</th><th>الدور</th><th>الموقّع</th><th>البصمة</th><th>التوقيت (UTC)</th></tr></thead><tbody>{sig_rows}</tbody></table>"""
    else:
        sections_html = f"""
  <h2>1. ملخص المراجعة</h2>
  <p>{esc(audit.summary_notes) or "—"}</p>
  <h2>2. نتائج قائمة الفحص (Checklist)</h2>
  <table><thead><tr><th>البند</th><th>السؤال</th><th>النتيجة</th><th>الدلائل / الملاحظات</th><th>رقم الإجراء</th></tr></thead><tbody>{resp_rows}</tbody></table>
  <h2>3. الإجراءات التصحيحية (CAPA)</h2>
  <table><thead><tr><th>رقم الإجراء</th><th>الوصف</th><th>الحالة</th></tr></thead><tbody>{capa_rows}</tbody></table>
  <h2>4. التوقيعات الإلكترونية والبصمة الرقمية (SHA-256)</h2>
  <table><thead><tr><th>النموذج</th><th>الدور</th><th>الموقّع</th><th>البصمة</th><th>التوقيت (UTC)</th></tr></thead><tbody>{sig_rows}</tbody></table>"""

    html_doc = f"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="UTF-8" />
<title>{form_code} — {esc(audit.audit_number)}</title>
<style>
  @page {{ size: A4; margin: 14mm; }}
  body {{ font-family: "Segoe UI", Tahoma, Arial, sans-serif; color: #0f172a; margin: 0; padding: 18px; }}
  .hdr {{ border-bottom: 3px solid #183b63; padding-bottom: 10px; margin-bottom: 16px; display: flex; justify-content: space-between; align-items: center; }}
  .hdr h1 {{ margin: 0; font-size: 18px; color: #183b63; }}
  table {{ width: 100%; border-collapse: collapse; margin: 10px 0 18px 0; font-size: 13px; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 6px 8px; text-align: right; }}
  th {{ background: #f1f5f9; color: #183b63; }}
  h2 {{ font-size: 14px; color: #183b63; margin: 14px 0 6px 0; }}
  @media print {{ .no-print {{ display: none; }} }}
</style>
</head>
<body>
  <div class="no-print" style="margin-bottom:12px;">
    <button onclick="window.print()" style="padding:8px 16px;background:#183b63;color:#fff;border:none;border-radius:6px;cursor:pointer;">طباعة / حفظ PDF (A4)</button>
  </div>
  <div class="hdr">
    <div>
      <h1>{title_ar}</h1>
      <div>رقم المراجعة: <strong>{esc(audit.audit_number)}</strong> | الحالة: <strong>{esc(audit.status)}</strong> | الإصدار: v{audit.version}</div>
    </div>
    <div>
      <div>المصنع: <strong>{esc(fac.name if fac else audit.factory_id)}</strong></div>
      <div>الإدارة: <strong>{esc(dept.name if dept else audit.department_id)}</strong></div>
    </div>
  </div>{sections_html}
</body>
</html>"""
    return Response(content=html_doc.encode("utf-8"), media_type="text/html; charset=utf-8")
