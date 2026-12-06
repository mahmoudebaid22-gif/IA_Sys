import html
import io
from datetime import datetime
import pandas as pd
from utils import QUARTERS_LIST, clean_text, format_date_ar


def _date_to_quarter(date_str: str) -> str:
    """استخراج اسم الربع السنوي القياسي من صيغة التاريخ YYYY-MM-DD."""
    s = str(date_str or "").strip()
    if len(s) >= 7 and s[5:7].isdigit():
        m = int(s[5:7])
        if 1 <= m <= 12:
            return QUARTERS_LIST[(m - 1) // 3]
    return ""


def build_management_review_data(
    conn,
    factory_filter: str = "ALL",
    year_filter: int | None = None,
    dept_filter: str = "ALL",
    quarter_filter: str = "ALL",
) -> dict:
    """تجميع وتحليل كافة بيانات المراجعات والـ CAPA وفرص التحسين لاجتماع مراجعة الإدارة Clause 9.3."""
    sched_df = pd.read_sql_query("SELECT * FROM audit_schedule", conn)
    arch_df = pd.read_sql_query("SELECT * FROM audit_archive", conn)
    hdrs_df = pd.read_sql_query("SELECT * FROM audit_headers", conn)
    capa_df = pd.read_sql_query("SELECT * FROM capa_actions", conn)

    uk_to_q = {}
    if not sched_df.empty and "unique_key" in sched_df.columns:
        for _, sr in sched_df.iterrows():
            uk_v = str(sr.get("unique_key") or "").strip()
            q_v = str(sr.get("plan_quarter") or "").strip()
            if uk_v and q_v:
                uk_to_q[uk_v] = q_v

    if year_filter:
        yr_str = str(int(year_filter))
        if not sched_df.empty and "plan_year" in sched_df.columns:
            sched_df = sched_df[pd.to_numeric(sched_df["plan_year"], errors="coerce").fillna(0).astype(int) == int(year_filter)]
        if not arch_df.empty and "audit_date" in arch_df.columns:
            arch_df = arch_df[arch_df["audit_date"].fillna("").astype(str).str.startswith(yr_str)]
        if not hdrs_df.empty and "audit_date" in hdrs_df.columns:
            hdrs_df = hdrs_df[hdrs_df["audit_date"].fillna("").astype(str).str.startswith(yr_str)]
        if not capa_df.empty:
            upd_col = capa_df["updated_at"].fillna("").astype(str) if "updated_at" in capa_df.columns else pd.Series([""] * len(capa_df))
            uk_col = capa_df["unique_key"].fillna("").astype(str) if "unique_key" in capa_df.columns else pd.Series([""] * len(capa_df))
            capa_df = capa_df[upd_col.str.startswith(yr_str) | uk_col.str.contains(yr_str, regex=False)]

    if factory_filter and factory_filter != "ALL":
        fac_norm = clean_text(factory_filter)
        if not sched_df.empty and "factory" in sched_df.columns:
            sched_df = sched_df[sched_df["factory"].fillna("").apply(clean_text) == fac_norm]
        if not arch_df.empty and "factory_name" in arch_df.columns:
            arch_df = arch_df[arch_df["factory_name"].fillna("").apply(clean_text) == fac_norm]
        if not hdrs_df.empty and "factory" in hdrs_df.columns:
            hdrs_df = hdrs_df[hdrs_df["factory"].fillna("").apply(clean_text) == fac_norm]
        if not capa_df.empty and "factory" in capa_df.columns:
            capa_df = capa_df[capa_df["factory"].fillna("").apply(clean_text) == fac_norm]

    if dept_filter and dept_filter != "ALL":
        dept_norm = clean_text(dept_filter)
        for df_ref_name, df_obj in (("sched", sched_df), ("arch", arch_df), ("hdrs", hdrs_df), ("capa", capa_df)):
            if not df_obj.empty and "department" in df_obj.columns:
                mask_d = df_obj["department"].fillna("").apply(clean_text) == dept_norm
                if df_ref_name == "sched":
                    sched_df = df_obj[mask_d]
                elif df_ref_name == "arch":
                    arch_df = df_obj[mask_d]
                elif df_ref_name == "hdrs":
                    hdrs_df = df_obj[mask_d]
                else:
                    capa_df = df_obj[mask_d]

    if quarter_filter and quarter_filter != "ALL":
        q_norm = clean_text(quarter_filter)
        if not sched_df.empty and "plan_quarter" in sched_df.columns:
            sched_df = sched_df[sched_df["plan_quarter"].fillna("").apply(clean_text) == q_norm]

        def _match_q(df_obj, date_col: str):
            if df_obj.empty:
                return df_obj
            def _row_ok(r):
                uk_v = str(r.get("unique_key") or "").strip()
                q_val = uk_to_q.get(uk_v) or _date_to_quarter(r.get(date_col, ""))
                return clean_text(q_val) == q_norm
            return df_obj[df_obj.apply(_row_ok, axis=1)]

        arch_df = _match_q(arch_df, "audit_date")
        hdrs_df = _match_q(hdrs_df, "audit_date")
        capa_df = _match_q(capa_df, "updated_at")

    # بناء مجموعة المراجعات المغلقة فعلياً من audit_headers (workflow_status == 'CLOSE')
    closed_uks = set()
    if not hdrs_df.empty:
        for _, h in hdrs_df.iterrows():
            if str(h.get("workflow_status") or "").strip().upper() == "CLOSE":
                uk_val = str(h.get("unique_key") or "").strip()
                if uk_val:
                    closed_uks.add(uk_val)

    # 1. ملخص تنفيذ خطة المراجعة حسب المصنع والربع
    plan_summary_rows = []
    total_closed_all = 0
    if not sched_df.empty:
        grp = sched_df.groupby(["factory", "plan_quarter"], dropna=False)
        for (fac, qtr), g in grp:
            tot = len(g)
            done = 0
            for _, sr in g.iterrows():
                has_actual = str(sr.get("actual_date") or "").strip() != ""
                st_done = str(sr.get("status") or "").strip().upper() in ("COMPLETED", "DONE", "مكتمل", "مغلق", "CLOSE")
                uk_s = str(sr.get("unique_key") or "").strip()
                if has_actual or st_done or (uk_s and uk_s in closed_uks):
                    done += 1
            total_closed_all += done
            pct = round((done / tot) * 100, 1) if tot > 0 else 0.0
            plan_summary_rows.append({
                "المصنع": fac or "-",
                "الربع السنوي": qtr or "-",
                "إجمالي المراجعات المخططة": tot,
                "المراجعات المنفذة (CLOSE)": done,
                "المتبقية": max(0, tot - done),
                "نسبة الإنجاز (%)": pct,
            })
    plan_summary_df = pd.DataFrame(plan_summary_rows)

    # 2. تحليل باريتو (Pareto Analysis) لأكثر الوثائق والبنود تكراراً في عدم المطابقة
    pareto_rows = []
    if not arch_df.empty and "verification" in arch_df.columns:
        nc_only = arch_df[arch_df["verification"].fillna("").astype(str).str.strip() == "غير مطابق"].copy()
        if not nc_only.empty:
            nc_only["clause_clean"] = nc_only["clause_ref"].fillna("بند عام").astype(str).str.strip().replace("", "بند عام")
            counts = nc_only["clause_clean"].value_counts().reset_index()
            counts.columns = ["كود الوثيقة / المرجع", "عدد حالات عدم المطابقة"]
            tot_nc = counts["عدد حالات عدم المطابقة"].sum()
            counts["النسبة المئوية (%)"] = (counts["عدد حالات عدم المطابقة"] / tot_nc * 100).round(1)
            counts["النسبة التراكمية Pareto (%)"] = counts["النسبة المئوية (%)"].cumsum().round(1)
            pareto_rows = counts.to_dict(orient="records")
    pareto_df = pd.DataFrame(pareto_rows)

    # 3. مؤشرات أداء الـ CAPA وفعالية الإجراءات التصحيحية (VoE Pass Rate)
    tot_capa = len(capa_df)
    closed_capa = int((capa_df["capa_status"].fillna("").astype(str).str.strip() == "مغلق").sum()) if not capa_df.empty else 0
    open_capa = tot_capa - closed_capa
    voe_effective = int((capa_df["voe_status"].fillna("").astype(str).str.strip() == "فعال").sum()) if not capa_df.empty else 0
    voe_verified = int((capa_df["voe_status"].fillna("").astype(str).str.strip() != "لم يتم التحقق").sum()) if not capa_df.empty else 0
    voe_pass_rate = round((voe_effective / voe_verified) * 100, 1) if voe_verified > 0 else (100.0 if tot_capa == 0 else 0.0)
    capa_closure_rate = round((closed_capa / tot_capa) * 100, 1) if tot_capa > 0 else 100.0

    capa_kpi_df = pd.DataFrame([
        {"المؤشر": "إجمالي حالات عدم المطابقة (CAPA)", "القيمة": tot_capa},
        {"المؤشر": "الحالات المغلقة نهائياً (Closed)", "القيمة": closed_capa},
        {"المؤشر": "الحالات المفتوحة / قيد التنفيذ", "القيمة": open_capa},
        {"المؤشر": "نسبة إغلاق الـ CAPA (%)", "القيمة": f"{capa_closure_rate}%"},
        {"المؤشر": "معدل نجاح التحقق من الفعالية (VoE Pass Rate)", "القيمة": f"{voe_pass_rate}%"},
    ])

    # 4. فرص التحسين (Opportunities for Improvement - OFIs)
    ofi_rows = []
    if not hdrs_df.empty:
        for _, h in hdrs_df.iterrows():
            for col_o in ("opp_1", "opp_2", "opp_3"):
                val = str(h.get(col_o) or "").strip()
                if val and val not in ("لا يوجد", "-", "—"):
                    ofi_rows.append({
                        "المصنع": h.get("factory", ""),
                        "الإدارة": h.get("department", ""),
                        "رقم المراجعة": h.get("audit_number", ""),
                        "تاريخ المراجعة": h.get("audit_date", ""),
                        "فرصة التحسين المقترحة (OFI)": val,
                    })
    ofi_df = pd.DataFrame(ofi_rows)

    return {
        "factory_label": "جميع المصانع (Consolidated)" if factory_filter == "ALL" else factory_filter,
        "dept_label": "كافة الإدارات" if (not dept_filter or dept_filter == "ALL") else dept_filter,
        "quarter_label": "كافة الأرباع" if (not quarter_filter or quarter_filter == "ALL") else quarter_filter,
        "year_label": "كافة السنوات" if not year_filter else str(year_filter),
        "generated_at": format_date_ar(datetime.now().date()),
        "plan_summary_df": plan_summary_df,
        "pareto_df": pareto_df,
        "capa_kpi_df": capa_kpi_df,
        "capa_detail_df": capa_df,
        "ofi_df": ofi_df,
        "kpis": {
            "total_planned": len(sched_df),
            "total_closed": total_closed_all,
            "tot_capa": tot_capa,
            "closed_capa": closed_capa,
            "capa_closure_rate": capa_closure_rate,
            "voe_pass_rate": voe_pass_rate,
            "ofi_count": len(ofi_df),
        },
    }


def generate_mrm_excel_bytes(
    conn,
    factory_filter: str = "ALL",
    year_filter: int | None = None,
    dept_filter: str = "ALL",
    quarter_filter: str = "ALL",
) -> bytes:
    """توليد ملف Excel متعدد الأوراق لحزمة مراجعة الإدارة العليا ISO 9001 Clause 9.3."""
    pack = build_management_review_data(conn, factory_filter, year_filter, dept_filter, quarter_filter)
    output = io.BytesIO()

    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df1 = pack["plan_summary_df"] if not pack["plan_summary_df"].empty else pd.DataFrame([{"ملاحظة": "لا توجد بيانات خطة"}])
        df1.to_excel(writer, sheet_name="1_Audit_Plan_Summary", index=False)

        df2 = pack["pareto_df"] if not pack["pareto_df"].empty else pd.DataFrame([{"ملاحظة": "صفر حالات عدم مطابقة"}])
        df2.to_excel(writer, sheet_name="2_Pareto_NC_Analysis", index=False)

        pack["capa_kpi_df"].to_excel(writer, sheet_name="3_CAPA_VoE_Metrics", index=False, startrow=0)
        if not pack["capa_detail_df"].empty:
            cols_export = [c for c in ["action_number", "factory", "department", "clause_ref", "nc_description", "root_cause", "corrective_action", "due_date", "capa_status", "voe_status"] if c in pack["capa_detail_df"].columns]
            pack["capa_detail_df"][cols_export].to_excel(writer, sheet_name="3_CAPA_VoE_Metrics", index=False, startrow=8)

        df4 = pack["ofi_df"] if not pack["ofi_df"].empty else pd.DataFrame([{"ملاحظة": "لا توجد فرص تحسين مسجلة"}])
        df4.to_excel(writer, sheet_name="4_Opportunities_OFI", index=False)

    return output.getvalue()


def generate_mrm_html_report(
    conn,
    factory_filter: str = "ALL",
    year_filter: int | None = None,
    dept_filter: str = "ALL",
    quarter_filter: str = "ALL",
) -> str:
    """توليد تقرير HTML تنفيذي A4 جاهز للطباعة أو الحفظ كـ PDF لاجتماع مراجعة الإدارة."""
    pack = build_management_review_data(conn, factory_filter, year_filter, dept_filter, quarter_filter)
    k = pack["kpis"]
    exec_pct = round((k["total_closed"] / k["total_planned"]) * 100, 1) if k["total_planned"] > 0 else 0.0

    plan_tbl = pack["plan_summary_df"].to_html(index=False, border=0, escape=True, classes="mrm-table") if not pack["plan_summary_df"].empty else "<p>لا توجد بيانات خطة.</p>"
    pareto_tbl = pack["pareto_df"].to_html(index=False, border=0, escape=True, classes="mrm-table") if not pack["pareto_df"].empty else "<p>صفر حالات عدم مطابقة مسجلة.</p>"
    ofi_tbl = pack["ofi_df"].to_html(index=False, border=0, escape=True, classes="mrm-table") if not pack["ofi_df"].empty else "<p>لا توجد فرص تحسين مسجلة.</p>"

    safe_fac = html.escape(str(pack["factory_label"]), quote=True)
    safe_dept = html.escape(str(pack.get("dept_label", "كافة الإدارات")), quote=True)
    safe_qtr = html.escape(str(pack.get("quarter_label", "كافة الأرباع")), quote=True)
    safe_yr = html.escape(str(pack["year_label"]), quote=True)
    safe_gen = html.escape(str(pack["generated_at"]), quote=True)

    return f"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="UTF-8">
<title>تقرير مراجعة الإدارة العليا — ISO 9001 Clause 9.3</title>
<style>
    body {{ font-family: 'Cairo', 'Segoe UI', Tahoma, sans-serif; background: #fff; color: #0f172a; margin: 24px; line-height: 1.6; }}
    .header {{ border-bottom: 3px solid #059669; padding-bottom: 14px; margin-bottom: 20px; display: flex; justify-content: space-between; align-items: center; }}
    .kpi-grid {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 22px; }}
    .kpi-box {{ border: 1px solid #cbd5e1; border-radius: 8px; padding: 12px; background: #f8fafc; text-align: center; }}
    .kpi-val {{ font-size: 22px; font-weight: 900; color: #059669; }}
    .kpi-lbl {{ font-size: 12px; color: #475569; font-weight: bold; }}
    h2 {{ font-size: 16px; background: #f1f5f9; padding: 8px 12px; border-right: 4px solid #059669; margin-top: 22px; }}
    table.mrm-table {{ width: 100%; border-collapse: collapse; font-size: 12.5px; margin-top: 8px; }}
    table.mrm-table th {{ background: #0f172a; color: #fff; padding: 8px; border: 1px solid #334155; text-align: right; }}
    table.mrm-table td {{ padding: 7px 8px; border: 1px solid #cbd5e1; }}
    @media print {{ .no-print {{ display: none; }} }}
</style>
</head>
<body>
<div class="no-print" style="margin-bottom: 14px; text-align: left;">
    <button onclick="window.print()" style="background:#059669; color:#fff; border:none; padding:10px 18px; border-radius:8px; font-weight:bold; cursor:pointer;">🖨️ طباعة / حفظ كـ PDF</button>
</div>
<div class="header">
    <div>
        <div style="font-size: 12px; color: #059669; font-weight: bold;">ISO 9001:2015 — CLAUSE 9.3 MANAGEMENT REVIEW INPUT</div>
        <h1 style="margin: 4px 0; font-size: 21px;">تقرير مدخلات مراجعة الإدارة العليا — نتائج المراجعات الداخلية</h1>
        <div style="font-size: 13px; color: #475569;">المصنع: <strong>{safe_fac}</strong> | الإدارة: <strong>{safe_dept}</strong> | السنة: <strong>{safe_yr}</strong> | الربع: <strong>{safe_qtr}</strong> | تاريخ الإصدار: {safe_gen}</div>
    </div>
</div>

<div class="kpi-grid">
    <div class="kpi-box"><div class="kpi-lbl">نسبة تنفيذ خطة المراجعة</div><div class="kpi-val">{exec_pct}%</div><div>({k['total_closed']} من {k['total_planned']})</div></div>
    <div class="kpi-box"><div class="kpi-lbl">إجمالي حالات عدم المطابقة</div><div class="kpi-val" style="color:#dc2626;">{k['tot_capa']}</div><div>مغلق: {k['closed_capa']}</div></div>
    <div class="kpi-box"><div class="kpi-lbl">نسبة إغلاق CAPA</div><div class="kpi-val">{k['capa_closure_rate']}%</div><div>معدل الإنجاز</div></div>
    <div class="kpi-box"><div class="kpi-lbl">فعالية الإجراءات (VoE Pass)</div><div class="kpi-val" style="color:#0284c7;">{k['voe_pass_rate']}%</div><div>فرص التحسين: {k['ofi_count']}</div></div>
</div>

<h2>1. ملخص تنفيذ برنامج المراجعة الداخلية حسب المصنع والربع</h2>
{plan_tbl}

<h2>2. تحليل باريتو (Pareto Analysis) لأكثر الوثائق والبنود تكراراً في عدم المطابقة</h2>
{pareto_tbl}

<h2>3. قائمة فرص التحسين المرصودة (Opportunities for Improvement)</h2>
{ofi_tbl}
</body>
</html>"""