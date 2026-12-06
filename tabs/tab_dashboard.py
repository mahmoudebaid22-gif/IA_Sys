import json
from datetime import datetime
import streamlit as st
from auth import get_user_scope, has_permission, matches_user_scope
from database import cached_query_rows, get_active_factories, get_db_mtime, get_org_profile
from i18n import get_lang, get_theme, t
from ui_components import render_page_header
from utils import QUARTERS_LIST, format_date_ar, clean_text, get_offline_vendor_bundle


def _matches_scope(row_fac: str, row_dept: str, scope: dict) -> bool:
    return matches_user_scope(row_fac, row_dept, scope=scope)


def render_tab_dashboard(conn):
    if not has_permission("view_dashboard"):
        st.error("⛔ غير مصرح لك بعرض لوحة المؤشرات التنفيذية.")
        return

    render_page_header(
        t("لوحة المؤشرات التنفيذية والتحليلية"),
        t("متابعة نسب إغلاق الخطة، الالتزام الزمني، وتحليل حالات عدم المطابقة والـ CAPA"),
        badge_text="Executive Analytics & KPIs",
    )

    today_dt = datetime.now().date()
    curr_year = today_dt.year
    mtime = get_db_mtime()
    scope = get_user_scope()

    sched_rows = cached_query_rows("SELECT * FROM audit_schedule", (), mtime)
    arch_rows = cached_query_rows("SELECT * FROM audit_archive", (), mtime)
    hdrs_rows = cached_query_rows("SELECT unique_key, workflow_status FROM audit_headers", (), mtime)
    sigs_rows = cached_query_rows(
        "SELECT unique_key, COUNT(*) AS sig_cnt FROM audit_signatures GROUP BY unique_key", (), mtime
    )
    depts_rows = cached_query_rows(
        "SELECT DISTINCT factory, department FROM departments_master WHERE department IS NOT NULL", (), mtime
    )
    auds_rows = cached_query_rows(
        "SELECT DISTINCT full_name FROM auditors_team WHERE full_name IS NOT NULL", (), mtime
    )

    if scope.get("is_restricted"):
        sched_rows = [r for r in sched_rows if _matches_scope(r.get("factory"), r.get("department"), scope)]
        arch_rows = [r for r in arch_rows if _matches_scope(r.get("factory_name"), r.get("department"), scope)]
        depts_rows = [r for r in depts_rows if _matches_scope(r.get("factory"), r.get("department"), scope)]
        auds_rows = []

    wf_map = {r["unique_key"]: r["workflow_status"] for r in hdrs_rows if r.get("unique_key")}
    sig_map = {r["unique_key"]: r["sig_cnt"] for r in sigs_rows if r.get("unique_key")}

    schedule_records = []
    for r in sched_rows:
        fac = str(r.get("factory") or "").strip()
        dept = str(r.get("department") or "").strip()
        anum = str(r.get("audit_number") or "").strip()
        uk = str(r.get("unique_key") or f"{fac}_{dept}_{anum}".replace(" ", "_").replace("/", "-")).strip()
        p_dt = str(r.get("planned_date") or "").strip()[:10]
        a_dt = str(r.get("actual_date") or "").strip()[:10]
        wf_st = str(wf_map.get(uk, "")).upper()
        s_cnt = min(5, int(sig_map.get(uk, 0)))

        is_closed = bool(a_dt) or (wf_st == "CLOSE")
        is_overdue = False
        delay_days = 0
        if not is_closed and p_dt:
            try:
                p_parsed = datetime.strptime(p_dt, "%Y-%m-%d").date()
                if p_parsed < today_dt:
                    is_overdue = True
                    delay_days = (today_dt - p_parsed).days
            except Exception:
                pass

        on_time = False
        if is_closed:
            if (p_dt and a_dt and a_dt <= p_dt) or (not p_dt):
                on_time = True

        if is_closed:
            status_label = "CLOSE"
        elif wf_st == "OPEN" or s_cnt > 0:
            status_label = "OPEN"
        else:
            status_label = "PLANNED"

        schedule_records.append({
            "unique_key": uk,
            "factory": fac,
            "year": int(r.get("plan_year") or curr_year),
            "quarter": str(r.get("plan_quarter") or "").strip(),
            "department": dept,
            "auditor": str(r.get("auditor_name") or "").strip(),
            "audit_number": anum,
            "planned_date": p_dt,
            "actual_date": a_dt,
            "planned_ar": format_date_ar(p_dt) if p_dt else "-",
            "actual_ar": format_date_ar(a_dt) if a_dt else "-",
            "sigs": s_cnt,
            "status": status_label,
            "is_closed": is_closed,
            "is_overdue": is_overdue,
            "delay_days": delay_days,
            "on_time": on_time,
        })

    uk_to_meta = {rec["unique_key"]: rec for rec in schedule_records}
    dept_to_q = {(rec["factory"], rec["department"], rec["year"]): rec["quarter"] for rec in schedule_records}

    archive_records = []
    for r in arch_rows:
        uk = str(r.get("unique_key") or "").strip()
        fac = str(r.get("factory_name") or "").strip()
        dept = str(r.get("department") or "").strip()
        aud = str(r.get("auditor_name") or "").strip()
        adt = str(r.get("audit_date") or "").strip()[:10]
        ver = str(r.get("verification") or "").strip()
        doc = str(r.get("clause_ref") or "").strip()
        q_txt = str(r.get("question_text") or "").strip()
        capa = str(r.get("action_number") or "").strip()

        yr_val = curr_year
        month_num = 0
        if len(adt) >= 7:
            try:
                yr_val = int(adt[:4])
                month_num = int(adt[5:7])
            except Exception:
                pass

        q_val = ""
        if uk in uk_to_meta:
            q_val = uk_to_meta[uk]["quarter"]
            yr_val = uk_to_meta[uk]["year"]
        elif (fac, dept, yr_val) in dept_to_q:
            q_val = dept_to_q[(fac, dept, yr_val)]
        elif 1 <= month_num <= 12:
            q_val = QUARTERS_LIST[(month_num - 1) // 3]

        archive_records.append({
            "unique_key": uk,
            "factory": fac,
            "year": yr_val,
            "quarter": q_val,
            "month": month_num,
            "department": dept,
            "auditor": aud,
            "audit_date": adt,
            "doc_code": doc,
            "question": q_txt,
            "verification": ver,
            "capa": capa,
        })

    years_set = sorted(
        list(set([curr_year] + [x["year"] for x in schedule_records] + [x["year"] for x in archive_records])),
        reverse=True,
    )
    registered_factories = get_active_factories(conn, include_inactive=False)
    if scope.get("is_restricted") and scope.get("factories"):
        allowed_f_set = {clean_text(x).lower() for x in scope.get("factories", [])}
        registered_factories = [f for f in registered_factories if clean_text(f).lower() in allowed_f_set]
    factories_set = sorted(
        list(
            set(
                registered_factories
                + [x["factory"] for x in depts_rows if x.get("factory")]
                + [x["factory"] for x in schedule_records if x["factory"]]
            )
        )
    )
    depts_set = sorted(
        list(
            set(
                [x["department"] for x in depts_rows if x.get("department")]
                + [x["department"] for x in schedule_records if x["department"]]
            )
        )
    )
    auds_set = sorted(
        list(
            set(
                [x["full_name"] for x in auds_rows if x.get("full_name")]
                + [x["auditor"] for x in schedule_records if x["auditor"]]
            )
        )
    )

    default_sim_depts = max(5, min(60, len(depts_set) if depts_set else 18))
    default_sim_auds = max(1, min(20, len(auds_set) if auds_set else 4))

    payload = {
        "current_year": curr_year,
        "years": years_set,
        "quarters": QUARTERS_LIST,
        "factories": factories_set,
        "departments": depts_set,
        "auditors": auds_set,
        "schedule": schedule_records,
        "archive": archive_records,
        "scope": scope,
        "sim_defaults": {
            "depts": default_sim_depts,
            "auds": default_sim_auds,
            "hrs": 4,
        },
    }

    payload_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    ui_lang = get_lang()
    ui_theme = get_theme()
    html_dir = "ltr" if ui_lang == "en" else "rtl"
    body_cls = (
        "bg-[#0B1120] text-[#E2E8F0] min-h-screen pb-8"
        if ui_theme == "dark"
        else "bg-[#F3F5F8] text-[#1E293B] min-h-screen pb-8"
    )

    org_prof = get_org_profile(conn)
    vendor_bundle = get_offline_vendor_bundle()
    sub_ar_js = json.dumps(org_prof.get("org_subtitle_ar") or "", ensure_ascii=False)[1:-1]
    sub_en_js = json.dumps(org_prof.get("org_subtitle_en") or "", ensure_ascii=False)[1:-1]

    html_code = f'''<!DOCTYPE html>
<html lang="{ui_lang}" dir="{html_dir}" class="{ui_theme}">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
__OFFLINE_FONTS_TAG__
__OFFLINE_FA_TAG__
__OFFLINE_TW_TAG__
__OFFLINE_CHART_TAG__
<script>
tailwind.config = {{
    darkMode: 'class',
    theme: {{
        extend: {{
            fontFamily: {{
                sans: ['IBM Plex Sans Arabic', 'Inter', 'sans-serif'],
                en: ['Inter', 'sans-serif']
            }}
        }}
    }}
}}
</script>
<style>
body {{
    font-family: 'IBM Plex Sans Arabic', 'Inter', 'Segoe UI', Tahoma, sans-serif;
    transition: background-color 0.25s, color 0.25s;
    margin: 0;
    padding: 0;
    overflow-x: hidden;
}}
.chart-container {{
    position: relative;
    width: 100%;
    height: 300px;
}}
::-webkit-scrollbar {{ width: 6px; height: 6px; }}
::-webkit-scrollbar-track {{ background: transparent; }}
::-webkit-scrollbar-thumb {{ background: #CBD5E1; border-radius: 4px; }}
.glass-panel {{
    background: #111827;
    border: 1px solid #334155;
    border-radius: 10px !important;
    box-shadow: 0 1px 2px rgba(0, 0, 0, 0.28) !important;
}}
.light body, html.light body {{
    background-color: #F3F5F8 !important;
    color: #1E293B !important;
}}
.light .glass-panel {{
    background: #FFFFFF !important;
    background-image: none !important;
    backdrop-filter: none;
    border: 1px solid #DCE2EA !important;
    border-radius: 10px !important;
    box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04) !important;
}}
.light .text-white {{ color: #0F172A !important; }}
.light .text-slate-100 {{ color: #0F172A !important; }}
.light .text-slate-200 {{ color: #1E293B !important; }}
.light .text-slate-300 {{ color: #334155 !important; }}
.light .text-slate-400 {{ color: #64748B !important; }}
.light .text-slate-500 {{ color: #64748B !important; }}
.light .bg-slate-950,
.light .bg-slate-950\\/60,
.light .bg-slate-950\\/40,
.light .bg-slate-900,
.light .bg-slate-900\\/90,
.light .bg-slate-900\\/60 {{
    background-color: #F8FAFC !important;
}}
.light .bg-slate-800 {{
    background-color: #F1F5F9 !important;
}}
.light .hover\\:bg-slate-700:hover {{
    background-color: #E2E8F0 !important;
}}
.light .hover\\:bg-slate-900\\/60:hover {{
    background-color: #F1F5F9 !important;
}}
.light .border-slate-800,
.light .border-slate-800\\/80,
.light .border-slate-700 {{
    border-color: #DCE2EA !important;
}}
.light .divide-slate-800\\/60 > :not([hidden]) ~ :not([hidden]) {{
    border-color: #E2E8F0 !important;
}}
.light select, .light input[type="text"] {{
    background-color: #FFFFFF !important;
    color: #1E293B !important;
    border-color: #DCE2EA !important;
}}
.light .text-emerald-400 {{ color: #183B63 !important; }}
.light .text-teal-400 {{ color: #15803D !important; }}
.light .text-cyan-300, .light .text-cyan-400 {{ color: #183B63 !important; }}
/* توحيد مظهر جدول اللوحة التنفيذية مع تصميم Stitch للجداول القياسية */
#master-table {{
    border-collapse: collapse !important;
    font-size: 13px !important;
}}
#master-table thead,
.light #master-table thead,
.light #master-table thead.bg-slate-900\\/90 {{
    background-color: #183B63 !important;
    color: #FFFFFF !important;
}}
#master-table thead th,
.light #master-table thead th {{
    color: #FFFFFF !important;
    -webkit-text-fill-color: #FFFFFF !important;
    font-weight: 600 !important;
    padding: 12px 13px !important;
    border-bottom: 2px solid #102A43 !important;
}}
.light #master-table tbody {{
    background-color: #FFFFFF !important;
}}
.light #master-table tbody tr:nth-child(even) {{
    background-color: #F8FAFC !important;
}}
.light #master-table tbody tr:hover {{
    background-color: #EEF4FB !important;
}}
#master-table tbody tr.dash-row-overdue {{
    background-color: rgba(185, 28, 28, 0.16) !important;
}}
.light #master-table tbody tr.dash-row-overdue {{
    background-color: #FEF2F2 !important;
}}
#master-table tbody td {{
    padding: 11px 13px !important;
    vertical-align: middle !important;
}}
.light .text-amber-400 {{ color: #B45309 !important; }}
.light .text-rose-400 {{ color: #B91C1C !important; }}
.light header .bg-gradient-to-tr {{
    background: #183B63 !important;
    box-shadow: none !important;
}}
.light header .bg-gradient-to-tr i {{
    color: #FFFFFF !important;
}}
.light #btn-export-pdf, .light button.bg-emerald-600 {{
    color: #FFFFFF !important;
}}
.light button.bg-emerald-600 {{
    background-color: #183B63 !important;
    box-shadow: none !important;
}}
.light button.bg-emerald-600:hover {{
    background-color: #122D4C !important;
}}
@media print {{
    .no-print {{ display: none !important; }}
}}
</style>
</head>
<body class="{body_cls}">

<main class="max-w-full mx-auto px-0 mt-0 space-y-4">

    <!-- Global Interactive Filter Bar (5 Filters) -->
    <section class="glass-panel p-4 rounded-[10px] no-print">
        <div class="flex items-center justify-between mb-3 border-b border-slate-800/80 pb-2 flex-wrap gap-2">
            <div class="flex items-center gap-2">
                <i class="fa-solid fa-filter text-emerald-400 text-sm"></i>
                <h2 id="filter-title" class="text-xs sm:text-sm font-bold text-slate-200 uppercase tracking-wider">{t("تصفية البيانات المباشرة (Live Filtering)")}</h2>
                <span id="active-filter-badge" class="hidden px-2 py-0.5 text-[11px] bg-emerald-500/20 text-emerald-300 rounded-full border border-emerald-500/30 font-bold">مُفعّل</span>
            </div>
            <div class="flex items-center gap-3 flex-wrap">
                <button onclick="resetFilters()" class="text-xs text-slate-400 hover:text-rose-400 transition flex items-center gap-1 cursor-pointer font-semibold">
                    <i class="fa-solid fa-rotate-left"></i>
                    <span id="btn-reset-filters">إعادة ضبط الفلاتر</span>
                </button>
                <button onclick="window.print()" class="px-3 py-1.5 bg-[#183B63] hover:bg-[#122D4C] text-white rounded-lg text-xs font-bold flex items-center gap-1.5 transition cursor-pointer">
                    <i class="fa-solid fa-print"></i>
                    <span id="btn-export-pdf">{t("طباعة التقرير")}</span>
                </button>
            </div>
        </div>

        <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3">
            <div>
                <label id="lbl-filter-factory" class="block text-xs font-semibold text-slate-400 mb-1">المصنع / الموقع</label>
                <select id="filter-factory" onchange="applyFilters()" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-xs text-slate-100 focus:ring-2 focus:ring-emerald-500 focus:outline-none"></select>
            </div>
            <div>
                <label id="lbl-filter-year" class="block text-xs font-semibold text-slate-400 mb-1">السنة المالية</label>
                <select id="filter-year" onchange="applyFilters()" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-xs text-slate-100 focus:ring-2 focus:ring-emerald-500 focus:outline-none"></select>
            </div>
            <div>
                <label id="lbl-filter-quarter" class="block text-xs font-semibold text-slate-400 mb-1">الربع السنوي</label>
                <select id="filter-quarter" onchange="applyFilters()" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-xs text-slate-100 focus:ring-2 focus:ring-emerald-500 focus:outline-none"></select>
            </div>
            <div>
                <label id="lbl-filter-dept" class="block text-xs font-semibold text-slate-400 mb-1">الإدارة</label>
                <select id="filter-dept" onchange="applyFilters()" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-xs text-slate-100 focus:ring-2 focus:ring-emerald-500 focus:outline-none"></select>
            </div>
            <div>
                <label id="lbl-filter-auditor" class="block text-xs font-semibold text-slate-400 mb-1">المراجع الداخلي</label>
                <select id="filter-auditor" onchange="applyFilters()" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-xs text-slate-100 focus:ring-2 focus:ring-emerald-500 focus:outline-none"></select>
            </div>
        </div>
    </section>

    <!-- 5 Executive KPI Cards -->
    <section class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-4">
        <div class="glass-panel p-4 rounded-2xl relative overflow-hidden group hover:border-emerald-500/50 transition">
            <div class="absolute -right-4 -bottom-4 w-20 h-20 bg-emerald-500/10 rounded-full blur-xl"></div>
            <div class="flex items-center justify-between mb-2">
                <span id="kpi-t-1" class="text-xs font-bold text-slate-400">معدل إغلاق الخطة</span>
                <div class="p-2 bg-emerald-500/10 rounded-lg text-emerald-400"><i class="fa-solid fa-circle-check"></i></div>
            </div>
            <div id="kpi-v-closure" class="text-2xl font-black text-white">0%</div>
            <div class="flex items-center justify-between mt-2 text-xs">
                <span id="kpi-s-closure" class="text-emerald-400 font-semibold">0 / 0 مراجعة</span>
                <span id="kpi-b-closure" class="text-slate-400">CLOSE</span>
            </div>
        </div>

        <div class="glass-panel p-4 rounded-2xl relative overflow-hidden group hover:border-teal-500/50 transition">
            <div class="absolute -right-4 -bottom-4 w-20 h-20 bg-teal-500/10 rounded-full blur-xl"></div>
            <div class="flex items-center justify-between mb-2">
                <span id="kpi-t-2" class="text-xs font-bold text-slate-400">مؤشر المطابقة الفنية</span>
                <div class="p-2 bg-teal-500/10 rounded-lg text-teal-400"><i class="fa-solid fa-award"></i></div>
            </div>
            <div id="kpi-v-comp" class="text-2xl font-black text-white">0%</div>
            <div class="flex items-center justify-between mt-2 text-xs">
                <span id="kpi-s-comp" class="text-teal-400 font-semibold">0 / 0 بند</span>
                <span class="text-slate-400">ISO Compliance</span>
            </div>
        </div>

        <div class="glass-panel p-4 rounded-2xl relative overflow-hidden group hover:border-rose-500/50 transition">
            <div class="absolute -right-4 -bottom-4 w-20 h-20 bg-rose-500/10 rounded-full blur-xl"></div>
            <div class="flex items-center justify-between mb-2">
                <span id="kpi-t-3" class="text-xs font-bold text-slate-400">حالات عدم المطابقة</span>
                <div class="p-2 bg-rose-500/10 rounded-lg text-rose-400"><i class="fa-solid fa-triangle-exclamation"></i></div>
            </div>
            <div id="kpi-v-nc" class="text-2xl font-black text-white">0</div>
            <div class="flex items-center justify-between mt-2 text-xs">
                <span id="kpi-s-nc" class="text-rose-400 font-semibold">كثافة: 0.0 / مراجعة</span>
                <span class="text-slate-400">CAPA</span>
            </div>
        </div>

        <div class="glass-panel p-4 rounded-2xl relative overflow-hidden group hover:border-amber-500/50 transition">
            <div class="absolute -right-4 -bottom-4 w-20 h-20 bg-amber-500/10 rounded-full blur-xl"></div>
            <div class="flex items-center justify-between mb-2">
                <span id="kpi-t-4" class="text-xs font-bold text-slate-400">الالتزام بالجدول الزمني</span>
                <div class="p-2 bg-amber-500/10 rounded-lg text-amber-400"><i class="fa-solid fa-clock"></i></div>
            </div>
            <div id="kpi-v-sla" class="text-2xl font-black text-white">100%</div>
            <div class="flex items-center justify-between mt-2 text-xs">
                <span id="kpi-s-sla" class="text-amber-400 font-semibold">متأخر: 0</span>
                <span class="text-slate-400">Schedule SLA</span>
            </div>
        </div>

        <div class="glass-panel p-4 rounded-2xl relative overflow-hidden group hover:border-cyan-500/50 transition sm:col-span-2 lg:col-span-1">
            <div class="absolute -right-4 -bottom-4 w-20 h-20 bg-cyan-500/10 rounded-full blur-xl"></div>
            <div class="flex items-center justify-between mb-2">
                <span id="kpi-t-5" class="text-xs font-bold text-slate-400">اكتمال التوقيعات الرقمية</span>
                <div class="p-2 bg-cyan-500/10 rounded-lg text-cyan-400"><i class="fa-solid fa-file-signature"></i></div>
            </div>
            <div id="kpi-v-sig" class="text-2xl font-black text-white">0%</div>
            <div class="flex items-center justify-between mt-2 text-xs">
                <span id="kpi-s-sig" class="text-cyan-400 font-semibold">0 / 0 توقيع</span>
                <span class="text-slate-400">PIN Auth</span>
            </div>
        </div>
    </section>

    <!-- Charts Row 1: Monthly Trend + Auditor Contribution Doughnut -->
    <section class="grid grid-cols-1 lg:grid-cols-3 gap-5">
        <div class="glass-panel p-5 rounded-2xl lg:col-span-2 shadow-lg flex flex-col justify-between">
            <div>
                <div class="flex items-center justify-between mb-3">
                    <div>
                        <h3 id="ch-title-trend" class="text-base font-bold text-white">التطور الزمني لحالات عدم المطابقة</h3>
                        <p id="ch-sub-trend" class="text-xs text-slate-400">تتبع شهري لحالات عدم المطابقة المرصودة عبر شهور السنة</p>
                    </div>
                    <div class="flex items-center gap-3 text-xs">
                        <span class="flex items-center gap-1.5 text-slate-300"><span class="w-3 h-3 rounded-full bg-rose-500 inline-block"></span><span id="leg-nc">غير مطابق</span></span>
                    </div>
                </div>
                <div class="chart-container"><canvas id="trendChart"></canvas></div>
            </div>
            <div class="mt-3 pt-2.5 border-t border-slate-800/80 flex justify-between items-center text-xs text-slate-400">
                <span id="trend-foot-1"><i class="fa-solid fa-circle-info text-emerald-400 ml-1"></i> مراقبة استقرار العمليات عبر شهور السنة</span>
            </div>
        </div>

        <div class="glass-panel p-5 rounded-2xl shadow-lg flex flex-col justify-between">
            <div>
                <div class="mb-3">
                    <h3 id="ch-title-aud" class="text-base font-bold text-white">نسبة مساهمة المراجعين</h3>
                    <p id="ch-sub-aud" class="text-xs text-slate-400">توزيع المراجعات ونسبة المشاركة لكل عضو في الفريق</p>
                </div>
                <div class="chart-container"><canvas id="auditorChart"></canvas></div>
            </div>
            <div id="aud-insight-foot" class="mt-3 pt-2.5 border-t border-slate-800/80 text-xs text-slate-300 text-center font-semibold">
                توزيع متوازن لأعباء المراجعة الداخلية على فريق الجودة
            </div>
        </div>
    </section>

    <!-- Charts Row 2: Compliance by Department (Dynamic Height, All Depts) + Top NC Documents -->
    <section class="grid grid-cols-1 lg:grid-cols-2 gap-5 items-start">
        <div class="glass-panel p-5 rounded-2xl shadow-lg">
            <div class="flex items-center justify-between mb-3">
                <div>
                    <h3 id="ch-title-dept" class="text-base font-bold text-white">تحليل المطابقة الفنية حسب الإدارة</h3>
                    <p id="ch-sub-dept" class="text-xs text-slate-400">مقارنة البنود المطابقة مقابل حالات عدم المطابقة لجميع الإدارات</p>
                </div>
                <span id="badge-top-dept" class="px-2.5 py-1 bg-slate-800 text-emerald-400 text-xs font-bold rounded-lg border border-slate-700">الإدارات</span>
            </div>
            <div id="dept-chart-wrap" class="chart-container" style="height: 360px;"><canvas id="deptChart"></canvas></div>
        </div>

        <div class="glass-panel p-5 rounded-2xl shadow-lg">
            <div class="flex items-center justify-between mb-3">
                <div>
                    <h3 id="ch-title-docs" class="text-base font-bold text-white">أكثر الوثائق تسجيلاً لحالات عدم المطابقة</h3>
                    <p id="ch-sub-docs" class="text-xs text-slate-400">ترتيب أكواد الوثائق والإجراءات حسب تكرار الملاحظات</p>
                </div>
                <span id="badge-top-doc" class="px-2.5 py-1 bg-slate-800 text-rose-400 text-xs font-bold rounded-lg border border-slate-700">Top NC Docs</span>
            </div>
            <div class="chart-container" style="height: 360px;"><canvas id="docsChart"></canvas></div>
        </div>
    </section>

    <!-- What-If Audit Planning Simulator -->
    <section class="glass-panel p-5 rounded-2xl shadow-xl border border-emerald-500/20 bg-gradient-to-br from-slate-900/90 via-slate-900 to-emerald-950/20 no-print">
        <div class="flex flex-col md:flex-row md:items-center justify-between gap-3 mb-5 border-b border-slate-800 pb-3">
            <div class="flex items-center gap-3">
                <div class="p-2.5 bg-emerald-500/20 rounded-xl border border-emerald-500/30 text-emerald-400">
                    <i class="fa-solid fa-sliders text-lg"></i>
                </div>
                <div>
                    <h2 id="sim-title" class="text-base font-black text-white">محاكي تخطيط المراجعة الداخلية (What-If Audit Simulator)</h2>
                    <p id="sim-sub" class="text-xs text-slate-400">أداة تخطيط لتقدير تغطية الإدارات وعبء المراجعين والقدرة الاستيعابية للفريق</p>
                </div>
            </div>
            <span id="sim-badge" class="text-xs bg-emerald-500/10 text-emerald-300 border border-emerald-500/30 px-3 py-1 rounded-lg font-bold self-start md:self-auto">
                <i class="fa-solid fa-bolt text-amber-400 ml-1"></i> نموذج تفاعلي (مرتبط بقاعدة البيانات)
            </span>
        </div>

        <div class="grid grid-cols-1 lg:grid-cols-3 gap-5">
            <div class="space-y-3.5 bg-slate-950/60 p-4 rounded-xl border border-slate-800">
                <div>
                    <div class="flex justify-between text-xs mb-1">
                        <label id="sim-l-1" class="font-semibold text-slate-300">عدد الإدارات المستهدفة في الدورة</label>
                        <span id="sim-v-depts" class="font-bold text-emerald-400">18 إدارة</span>
                    </div>
                    <input type="range" id="sim-in-depts" min="5" max="60" step="1" value="18" oninput="updateSim()" class="w-full accent-emerald-500 cursor-pointer h-2">
                </div>
                <div>
                    <div class="flex justify-between text-xs mb-1">
                        <label id="sim-l-2" class="font-semibold text-slate-300">عدد المراجعين المعتمدين</label>
                        <span id="sim-v-auds" class="font-bold text-emerald-400">4 مراجعين</span>
                    </div>
                    <input type="range" id="sim-in-auds" min="1" max="20" step="1" value="4" oninput="updateSim()" class="w-full accent-emerald-500 cursor-pointer h-2">
                </div>
                <div>
                    <div class="flex justify-between text-xs mb-1">
                        <label id="sim-l-3" class="font-semibold text-slate-300">متوسط زمن المراجعة الواحدة (ساعة)</label>
                        <span id="sim-v-hrs" class="font-bold text-emerald-400">4 ساعات</span>
                    </div>
                    <input type="range" id="sim-in-hrs" min="2" max="12" step="1" value="4" oninput="updateSim()" class="w-full accent-emerald-500 cursor-pointer h-2">
                </div>
            </div>

            <div class="grid grid-cols-2 gap-3">
                <div class="bg-slate-950/60 p-3.5 rounded-xl border border-slate-800 flex flex-col justify-between">
                    <span id="sim-r-1" class="text-xs text-slate-400 font-semibold">العبء لكل مراجع</span>
                    <div id="sim-out-load" class="text-xl font-black text-emerald-400 my-1">4.5 مراجعة</div>
                    <span id="sim-r-1-sub" class="text-[11px] text-slate-500">في الدورة الواحدة</span>
                </div>
                <div class="bg-slate-950/60 p-3.5 rounded-xl border border-slate-800 flex flex-col justify-between">
                    <span id="sim-r-2" class="text-xs text-slate-400 font-semibold">إجمالي ساعات التدقيق</span>
                    <div id="sim-out-hrs" class="text-xl font-black text-teal-400 my-1">72 ساعة</div>
                    <span id="sim-r-2-sub" class="text-[11px] text-slate-500">جهد ميداني وتوثيق</span>
                </div>
                <div class="bg-slate-950/60 p-3.5 rounded-xl border border-slate-800 flex flex-col justify-between">
                    <span id="sim-r-3" class="text-xs text-slate-400 font-semibold">ساعات كل مراجع</span>
                    <div id="sim-out-audhrs" class="text-xl font-black text-amber-400 my-1">18.0 ساعة</div>
                    <span id="sim-r-3-sub" class="text-[11px] text-slate-500">لكل مراجع بالدورة</span>
                </div>
                <div class="bg-slate-950/60 p-3.5 rounded-xl border border-slate-800 flex flex-col justify-between">
                    <span id="sim-r-4" class="text-xs text-slate-400 font-semibold">مؤشر التوازن التشغيلي</span>
                    <div id="sim-out-status" class="text-lg font-black text-cyan-400 my-1">متوازن ✓</div>
                    <span class="text-[11px] text-slate-500">ISO 19011 Load</span>
                </div>
            </div>

            <div class="bg-slate-950/60 p-4 rounded-xl border border-slate-800 flex flex-col justify-between">
                <div>
                    <h4 id="sim-note-t" class="text-xs font-bold text-white mb-2 flex items-center gap-1.5">
                        <i class="fa-solid fa-lightbulb text-amber-400"></i> <span id="sim-note-title-txt">التوصية التخطيطية</span>
                    </h4>
                    <p id="sim-note-desc" class="text-xs text-slate-300 leading-relaxed">-</p>
                </div>
                <div class="mt-3 pt-2.5 border-t border-slate-800">
                    <div class="flex justify-between text-xs text-slate-400 mb-1">
                        <span id="sim-cap-lbl">مؤشر استغلال الطاقة التدقيقية</span>
                        <span id="sim-bar-pct" class="font-bold text-emerald-400">75%</span>
                    </div>
                    <div class="w-full bg-slate-800 h-2 rounded-full overflow-hidden">
                        <div id="sim-bar-fill" class="bg-gradient-to-r from-emerald-500 to-teal-400 h-full rounded-full" style="width: 75%"></div>
                    </div>
                </div>
            </div>
        </div>
    </section>

    <!-- Executive Summary Cards -->
    <section class="glass-panel p-5 rounded-2xl shadow-xl">
        <div class="flex items-center gap-3 mb-4 border-b border-slate-800 pb-3">
            <div class="p-2 bg-amber-500/10 text-amber-400 rounded-lg"><i class="fa-solid fa-crown text-lg"></i></div>
            <div>
                <h2 id="exec-t" class="text-base font-bold text-white">الخلاصة التنفيذية الذكية (Executive Synthesis)</h2>
                <p id="exec-s" class="text-xs text-slate-400">استنتاجات فورية مستخرجة تلقائياً من واقع سجلات المراجعة الداخلية</p>
            </div>
        </div>
        <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
            <div class="bg-slate-900/60 p-4 rounded-xl border border-slate-800">
                <div class="text-emerald-400 font-bold text-xs mb-1.5"><i class="fa-solid fa-chart-pie ml-1"></i> <span id="card-1-t">الموقف التنفيذي للخطة</span></div>
                <p id="card-1-d" class="text-xs text-slate-300 leading-relaxed">-</p>
            </div>
            <div class="bg-slate-900/60 p-4 rounded-xl border border-slate-800">
                <div class="text-rose-400 font-bold text-xs mb-1.5"><i class="fa-solid fa-building-shield ml-1"></i> <span id="card-2-t">الإدارة الأعلى ملاحظات</span></div>
                <p id="card-2-d" class="text-xs text-slate-300 leading-relaxed">-</p>
            </div>
            <div class="bg-slate-900/60 p-4 rounded-xl border border-slate-800">
                <div class="text-amber-400 font-bold text-xs mb-1.5"><i class="fa-solid fa-file-circle-exclamation ml-1"></i> <span id="card-3-t">أكثر الوثائق تأثراً</span></div>
                <p id="card-3-d" class="text-xs text-slate-300 leading-relaxed">-</p>
            </div>
            <div class="bg-slate-900/60 p-4 rounded-xl border border-slate-800">
                <div class="text-cyan-400 font-bold text-xs mb-1.5"><i class="fa-solid fa-user-check ml-1"></i> <span id="card-4-t">أداء فريق المراجعين</span></div>
                <p id="card-4-d" class="text-xs text-slate-300 leading-relaxed">-</p>
            </div>
        </div>
    </section>

    <!-- Master Table: Coverage & CAPA Records -->
    <section class="glass-panel p-5 rounded-2xl shadow-xl">
        <div class="flex flex-col md:flex-row md:items-center justify-between gap-3 mb-4">
            <div class="flex items-center gap-3">
                <div class="p-2.5 bg-slate-800 rounded-lg text-emerald-400 border border-slate-700"><i class="fa-solid fa-table-list"></i></div>
                <div>
                    <h2 id="tbl-title" class="text-base font-bold text-white">مصفوفة متابعة الإدارات وحالة الإغلاق والاعتماد</h2>
                    <p id="tbl-sub" class="text-xs text-slate-400">عرض تفصيلي قابل للبحث والتصدير لجميع الإدارات والمراجعين وحالة التوقيع</p>
                </div>
            </div>

            <div class="flex items-center gap-2 flex-wrap no-print">
                <div class="relative">
                    <i class="fa-solid fa-magnifying-glass absolute right-3 top-2.5 text-slate-500 text-xs"></i>
                    <input type="text" id="tbl-search" oninput="renderTable()" placeholder="بحث بالإدارة أو المراجع..." class="bg-slate-900 border border-slate-700 text-slate-200 text-xs rounded-lg pr-8 pl-3 py-2 w-52 focus:outline-none focus:ring-2 focus:ring-emerald-500">
                </div>
                <button onclick="exportCSV()" class="px-3 py-2 bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 rounded-lg text-xs font-bold flex items-center gap-1.5 cursor-pointer">
                    <i class="fa-solid fa-file-csv text-emerald-400"></i> CSV
                </button>
                <button onclick="exportJSON()" class="px-3 py-2 bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 rounded-lg text-xs font-bold flex items-center gap-1.5 cursor-pointer">
                    <i class="fa-solid fa-code text-cyan-400"></i> JSON
                </button>
            </div>
        </div>

        <div class="overflow-x-auto rounded-xl border border-slate-800">
            <table class="w-full text-xs text-slate-300" id="master-table">
                <thead class="bg-slate-900/90 text-slate-400 uppercase font-bold border-b border-slate-800">
                    <tr>
                        <th class="py-3 px-3 text-center">#</th>
                        <th id="th-factory" class="py-3 px-3">المصنع</th>
                        <th id="th-dept" class="py-3 px-3">الإدارة</th>
                        <th id="th-auditor" class="py-3 px-3">المراجع المسؤول</th>
                        <th id="th-quarter" class="py-3 px-3">الربع</th>
                        <th id="th-planned" class="py-3 px-3">التاريخ المخطط</th>
                        <th id="th-actual" class="py-3 px-3">التاريخ الفعلي</th>
                        <th id="th-sigs" class="py-3 px-3 text-center">التوقيعات</th>
                        <th id="th-status" class="py-3 px-3 text-center">الحالة</th>
                    </tr>
                </thead>
                <tbody id="tbl-body" class="divide-y divide-slate-800/60 bg-slate-950/40"></tbody>
            </table>
        </div>

        <div class="flex flex-col sm:flex-row items-center justify-between gap-3 mt-4 text-xs text-slate-400 no-print">
            <div id="tbl-info">عرض 0 إلى 0</div>
            <div class="flex items-center gap-2">
                <button id="btn-prev" onclick="changePage(-1)" class="px-3 py-1.5 bg-slate-800 hover:bg-slate-700 text-slate-300 rounded-md disabled:opacity-40 cursor-pointer">السابق</button>
                <span id="page-disp" class="font-bold text-slate-200 px-2">1 / 1</span>
                <button id="btn-next" onclick="changePage(1)" class="px-3 py-1.5 bg-slate-800 hover:bg-slate-700 text-slate-300 rounded-md disabled:opacity-40 cursor-pointer">التالي</button>
            </div>
        </div>
    </section>

</main>

<script>
const DB = {payload_json};
let currentLang = '{ui_lang}';
let currentTheme = '{ui_theme}';
let charts = {{}};
let currentPage = 1;
const pageSize = 12;
let filteredSched = [];
let filteredArch = [];

const MONTHS_AR = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"];
const MONTHS_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function escapeHtml(str) {{
    if (str === null || str === undefined) return '';
    return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#039;');
}}

const I18N = {{
    ar: {{
        langLabel: 'English',
        appTitle: 'منصة المراجعة الداخلية',
        appSubtitle: '__ORG_SUB_AR__',
        themeDark: 'الوضع المظلم',
        themeLight: 'الوضع المضيء',
        btnPrint: 'طباعة التقرير',
        filterTitle: 'تصفية البيانات المباشرة (Live Filtering)',
        filterBadge: 'مُفعّل',
        btnReset: 'إعادة ضبط الفلاتر',
        lblFactory: 'المصنع / الموقع',
        lblYear: 'السنة المالية',
        lblQuarter: 'الربع السنوي',
        lblDept: 'الإدارة',
        lblAuditor: 'المراجع الداخلي',
        allSites: 'جميع المواقع (Consolidated)',
        allYear: 'كامل السنة (YTD)',
        allDepts: 'جميع الإدارات',
        allAuds: 'جميع المراجعين',
        kpi1: 'معدل إغلاق الخطة',
        kpi2: 'مؤشر المطابقة الفنية',
        kpi3: 'حالات عدم المطابقة',
        kpi4: 'الالتزام بالجدول الزمني',
        kpi5: 'اكتمال التوقيعات الرقمية',
        chTrendT: 'التطور الزمني لحالات عدم المطابقة',
        chTrendS: 'تتبع شهري لحالات عدم المطابقة المرصودة عبر شهور السنة',
        legNc: 'غير مطابق',
        trendFoot1: 'مراقبة استقرار العمليات عبر شهور السنة',
        chAudT: 'نسبة مساهمة المراجعين',
        chAudS: 'توزيع المراجعات ونسبة المشاركة لكل عضو في الفريق',
        audFoot: 'توزيع متوازن لأعباء المراجعة الداخلية على فريق الجودة',
        chDeptT: 'تحليل المطابقة الفنية حسب الإدارة',
        chDeptS: 'مقارنة البنود المطابقة مقابل حالات عدم المطابقة لجميع الإدارات',
        badgeDept: 'جميع الإدارات',
        chDocsT: 'أكثر الوثائق تسجيلاً لحالات عدم المطابقة',
        chDocsS: 'ترتيب أكواد الوثائق والإجراءات حسب تكرار الملاحظات',
        simTitle: 'محاكي تخطيط المراجعة الداخلية (What-If Audit Simulator)',
        simSub: 'أداة تخطيط لتقدير تغطية الإدارات وعبء المراجعين والقدرة الاستيعابية للفريق',
        simBadge: 'نموذج تفاعلي (مرتبط بقاعدة البيانات)',
        simL1: 'عدد الإدارات المستهدفة في الدورة',
        simL2: 'عدد المراجعين المعتمدين',
        simL3: 'متوسط زمن المراجعة الواحدة (ساعة)',
        simR1: 'العبء لكل مراجع',
        simR1Sub: 'في الدورة الواحدة',
        simR2: 'إجمالي ساعات التدقيق',
        simR2Sub: 'جهد ميداني وتوثيق',
        simR3: 'ساعات كل مراجع',
        simR3Sub: 'لكل مراجع بالدورة',
        simR4: 'مؤشر التوازن التشغيلي',
        simNoteT: 'التوصية التخطيطية',
        simCapLbl: 'مؤشر استغلال الطاقة التدقيقية',
        execT: 'الخلاصة التنفيذية الذكية (Executive Synthesis)',
        execS: 'استنتاجات فورية مستخرجة تلقائياً من واقع سجلات المراجعة الداخلية',
        card1T: 'الموقف التنفيذي للخطة',
        card2T: 'الإدارة الأعلى ملاحظات',
        card3T: 'أكثر الوثائق تأثراً',
        card4T: 'أداء فريق المراجعين',
        tblTitle: 'مصفوفة متابعة الإدارات وحالة الإغلاق والاعتماد',
        tblSub: 'عرض تفصيلي قابل للبحث والتصدير لجميع الإدارات والمراجعين وحالة التوقيع',
        tblSearch: 'بحث بالإدارة أو المراجع...',
        thFactory: 'المصنع',
        thDept: 'الإدارة',
        thAuditor: 'المراجع المسؤول',
        thQuarter: 'الربع',
        thPlanned: 'التاريخ المخطط',
        thActual: 'التاريخ الفعلي',
        thSigs: 'التوقيعات',
        thStatus: 'الحالة',
        btnPrev: 'السابق',
        btnNext: 'التالي',
        noRows: 'لا توجد سجلات مطابقة ضمن الفلتر الحالي',
        zeroNotes: 'صفر ملاحظات'
    }},
    en: {{
        langLabel: 'العربية',
        appTitle: 'Executive Internal Audit Analytics Dashboard (IMS)',
        appSubtitle: '__ORG_SUB_EN__',
        themeDark: 'Dark Mode',
        themeLight: 'Light Mode',
        btnPrint: 'Print Report',
        filterTitle: 'Live Interactive Filtering',
        filterBadge: 'Active',
        btnReset: 'Reset Filters',
        lblFactory: 'Factory / Site',
        lblYear: 'Fiscal Year',
        lblQuarter: 'Quarter',
        lblDept: 'Department',
        lblAuditor: 'Internal Auditor',
        allSites: 'All Sites (Consolidated)',
        allYear: 'Full Year (YTD)',
        allDepts: 'All Departments',
        allAuds: 'All Auditors',
        kpi1: 'Plan Closure Rate',
        kpi2: 'Technical Compliance Rate',
        kpi3: 'Non-Conformities (NC)',
        kpi4: 'Schedule SLA Adherence',
        kpi5: 'Digital Sign-Off Rate',
        chTrendT: 'Monthly Non-Conformity Trend',
        chTrendS: 'Monthly tracking of recorded non-conformities',
        legNc: 'Non-Compliant',
        trendFoot1: 'Monitoring process stability across fiscal months',
        chAudT: 'Auditor Contribution Share',
        chAudS: 'Audit distribution and workload share per team member',
        audFoot: 'Balanced internal audit workload distribution across QA team',
        chDeptT: 'Technical Compliance by Department',
        chDeptS: 'Compliant vs. Non-Compliant items across all departments',
        badgeDept: 'All Departments',
        chDocsT: 'Top Non-Conformity Documents',
        chDocsS: 'Ranking of SOPs and documents by recurring findings',
        simTitle: 'What-If Internal Audit Planning Simulator',
        simSub: 'Capacity planning tool to estimate audit coverage, auditor load, and total hours',
        simBadge: 'Interactive Model (Synced with DB)',
        simL1: 'Target Departments per Cycle',
        simL2: 'Qualified Auditors Count',
        simL3: 'Avg. Hours per Audit',
        simR1: 'Load per Auditor',
        simR1Sub: 'Per audit cycle',
        simR2: 'Total Audit Hours',
        simR2Sub: 'Fieldwork & reporting',
        simR3: 'Hours per Auditor',
        simR3Sub: 'Per auditor / cycle',
        simR4: 'Operational Balance',
        simNoteT: 'Planning Recommendation',
        simCapLbl: 'Audit Capacity Utilization',
        execT: 'Executive Synthesis & Automated Insights',
        execS: 'Real-time executive takeaways extracted from internal audit records',
        card1T: 'Plan Execution Status',
        card2T: 'Highest NC Department',
        card3T: 'Most Affected Document',
        card4T: 'Auditor Team Performance',
        tblTitle: 'Department Coverage & Digital Sign-Off Matrix',
        tblSub: 'Searchable and exportable matrix for all departments, auditors, and closure status',
        tblSearch: 'Search department or auditor...',
        thFactory: 'Factory',
        thDept: 'Department',
        thAuditor: 'Lead Auditor',
        thQuarter: 'Quarter',
        thPlanned: 'Planned Date',
        thActual: 'Actual Date',
        thSigs: 'Signatures',
        thStatus: 'Status',
        btnPrev: 'Previous',
        btnNext: 'Next',
        noRows: 'No matching records found for the current filter',
        zeroNotes: 'Zero Findings'
    }}
}};

function initSimulatorDefaults() {{
    const dIn = document.getElementById('sim-in-depts');
    const aIn = document.getElementById('sim-in-auds');
    const hIn = document.getElementById('sim-in-hrs');
    if (DB.sim_defaults) {{
        dIn.value = DB.sim_defaults.depts;
        aIn.value = DB.sim_defaults.auds;
        hIn.value = DB.sim_defaults.hrs;
    }}
}}

function initFilters() {{
    const t = I18N[currentLang];
    const fFac = document.getElementById('filter-factory');
    const fYr = document.getElementById('filter-year');
    const fQ = document.getElementById('filter-quarter');
    const fDept = document.getElementById('filter-dept');
    const fAud = document.getElementById('filter-auditor');

    const isRestricted = Boolean(DB.scope && DB.scope.is_restricted);
    const scopeFac = (DB.scope && DB.scope.factory) ? DB.scope.factory : '';
    const scopeDept = (DB.scope && DB.scope.department) ? DB.scope.department : '';

    const prevFac = fFac.value || (isRestricted && scopeFac && scopeFac !== 'الكل' ? scopeFac : 'ALL');
    const prevYr = fYr.value || String(DB.current_year);
    const prevQ = fQ.value || 'ALL';
    const prevDept = fDept.value || (isRestricted && scopeDept ? scopeDept : 'ALL');
    const prevAud = fAud.value || 'ALL';

    fFac.innerHTML = `<option value="ALL">${{escapeHtml(t.allSites)}}</option>` + DB.factories.map(x => `<option value="${{escapeHtml(x)}}">${{escapeHtml(x)}}</option>`).join('');
    fYr.innerHTML = DB.years.map(y => `<option value="${{escapeHtml(y)}}">${{escapeHtml(y)}}</option>`).join('');
    fQ.innerHTML = `<option value="ALL">${{escapeHtml(t.allYear)}}</option>` + DB.quarters.map(q => `<option value="${{escapeHtml(q)}}">${{escapeHtml(q)}}</option>`).join('');
    fDept.innerHTML = `<option value="ALL">${{escapeHtml(t.allDepts)}}</option>` + DB.departments.map(d => `<option value="${{escapeHtml(d)}}">${{escapeHtml(d)}}</option>`).join('');
    fAud.innerHTML = `<option value="ALL">${{escapeHtml(t.allAuds)}}</option>` + DB.auditors.map(a => `<option value="${{escapeHtml(a)}}">${{escapeHtml(a)}}</option>`).join('');

    fFac.value = prevFac;
    fYr.value = prevYr;
    fQ.value = prevQ;
    fDept.value = prevDept;
    fAud.value = prevAud;

    if (isRestricted) {{
        if (scopeFac && scopeFac !== 'الكل' && DB.factories.includes(scopeFac)) {{
            fFac.value = scopeFac;
            fFac.disabled = true;
        }}
        if (scopeDept && DB.departments.includes(scopeDept)) {{
            fDept.value = scopeDept;
            fDept.disabled = true;
        }}
    }}
}}

function resetFilters() {{
    const isRestricted = Boolean(DB.scope && DB.scope.is_restricted);
    const scopeFac = (DB.scope && DB.scope.factory) ? DB.scope.factory : '';
    const scopeDept = (DB.scope && DB.scope.department) ? DB.scope.department : '';

    document.getElementById('filter-factory').value = (isRestricted && scopeFac && scopeFac !== 'الكل' && DB.factories.includes(scopeFac)) ? scopeFac : 'ALL';
    document.getElementById('filter-year').value = String(DB.current_year);
    document.getElementById('filter-quarter').value = 'ALL';
    document.getElementById('filter-dept').value = (isRestricted && scopeDept && DB.departments.includes(scopeDept)) ? scopeDept : 'ALL';
    document.getElementById('filter-auditor').value = 'ALL';
    applyFilters();
}}

function applyFilters() {{
    const fac = document.getElementById('filter-factory').value;
    const yr = parseInt(document.getElementById('filter-year').value);
    const q = document.getElementById('filter-quarter').value;
    const dept = document.getElementById('filter-dept').value;
    const aud = document.getElementById('filter-auditor').value;

    const isFiltered = (fac !== 'ALL' || q !== 'ALL' || dept !== 'ALL' || aud !== 'ALL');
    document.getElementById('active-filter-badge').classList.toggle('hidden', !isFiltered);

    filteredSched = DB.schedule.filter(r => {{
        return r.year === yr &&
            (fac === 'ALL' || r.factory === fac) &&
            (q === 'ALL' || r.quarter === q) &&
            (dept === 'ALL' || r.department === dept) &&
            (aud === 'ALL' || r.auditor === aud);
    }});

    filteredArch = DB.archive.filter(r => {{
        return r.year === yr &&
            (fac === 'ALL' || r.factory === fac) &&
            (q === 'ALL' || r.quarter === q) &&
            (dept === 'ALL' || r.department === dept) &&
            (aud === 'ALL' || r.auditor === aud);
    }});

    updateKPIsAndInsights();
    updateCharts();
    currentPage = 1;
    renderTable();
}}

function updateKPIsAndInsights() {{
    const isAr = currentLang === 'ar';
    const totalPlan = filteredSched.length;
    const closedCnt = filteredSched.filter(r => r.is_closed).length;
    const closurePct = totalPlan > 0 ? ((closedCnt / totalPlan) * 100).toFixed(1) : '0.0';

    const compCnt = filteredArch.filter(r => r.verification === 'مطابق').length;
    const ncCnt = filteredArch.filter(r => r.verification === 'غير مطابق').length;
    const evalCnt = compCnt + ncCnt;
    const compRate = evalCnt > 0 ? ((compCnt / evalCnt) * 100).toFixed(1) : (closedCnt > 0 ? '100.0' : '0.0');
    const ncDensity = closedCnt > 0 ? (ncCnt / closedCnt).toFixed(2) : '0.00';

    const overdueCnt = filteredSched.filter(r => r.is_overdue).length;
    const onTimeCnt = filteredSched.filter(r => r.on_time).length;
    const slaRate = closedCnt > 0 ? ((onTimeCnt / closedCnt) * 100).toFixed(1) : '100.0';

    const reqSigs = totalPlan * 5;
    const doneSigs = filteredSched.reduce((acc, r) => acc + r.sigs, 0);
    const sigRate = reqSigs > 0 ? ((doneSigs / reqSigs) * 100).toFixed(1) : '0.0';

    document.getElementById('kpi-v-closure').innerText = `${{closurePct}}%`;
    document.getElementById('kpi-s-closure').innerText = isAr ? `${{closedCnt}} / ${{totalPlan}} مراجعة` : `${{closedCnt}} / ${{totalPlan}} audits`;

    document.getElementById('kpi-v-comp').innerText = `${{compRate}}%`;
    document.getElementById('kpi-s-comp').innerText = isAr ? `${{compCnt}} / ${{evalCnt}} بند` : `${{compCnt}} / ${{evalCnt}} items`;

    document.getElementById('kpi-v-nc').innerText = ncCnt;
    document.getElementById('kpi-s-nc').innerText = isAr ? `كثافة: ${{ncDensity}} / مراجعة` : `Density: ${{ncDensity}} / audit`;

    document.getElementById('kpi-v-sla').innerText = `${{slaRate}}%`;
    document.getElementById('kpi-s-sla').innerText = isAr ? `متأخر: ${{overdueCnt}}` : `Overdue: ${{overdueCnt}}`;

    document.getElementById('kpi-v-sig').innerText = `${{sigRate}}%`;
    document.getElementById('kpi-s-sig').innerText = isAr ? `${{doneSigs}} / ${{reqSigs}} توقيع` : `${{doneSigs}} / ${{reqSigs}} signed`;

    document.getElementById('card-1-d').innerHTML = isAr
        ? `تم إغلاق <strong class="text-emerald-400">${{closedCnt}}</strong> مراجعة من أصل <strong>${{totalPlan}}</strong> بنسبة <strong>${{closurePct}}%</strong>، وبمعدل مطابقة فنية يبلغ <strong class="text-teal-400">${{compRate}}%</strong>.`
        : `Closed <strong class="text-emerald-400">${{closedCnt}}</strong> out of <strong>${{totalPlan}}</strong> audits (<strong>${{closurePct}}%</strong>), achieving <strong class="text-teal-400">${{compRate}}%</strong> technical compliance.`;

    const ncByDept = {{}};
    filteredArch.filter(r => r.verification === 'غير مطابق').forEach(r => {{
        ncByDept[r.department] = (ncByDept[r.department] || 0) + 1;
    }});
    const sortedDepts = Object.entries(ncByDept).sort((a, b) => b[1] - a[1]);
    if (sortedDepts.length > 0) {{
        const share = Math.round((sortedDepts[0][1] / ncCnt) * 100);
        const topDeptEsc = escapeHtml(sortedDepts[0][0]);
        document.getElementById('card-2-d').innerHTML = isAr
            ? `تتصدر إدارة <strong class="text-rose-400">${{topDeptEsc}}</strong> بعدد <strong>${{sortedDepts[0][1]}}</strong> ملاحظة (${{share}}% من إجمالي عدم المطابقة).`
            : `<strong class="text-rose-400">${{topDeptEsc}}</strong> leads with <strong>${{sortedDepts[0][1]}}</strong> NCs (${{share}}% of total findings).`;
    }} else {{
        document.getElementById('card-2-d').innerHTML = isAr
            ? `صفر ملاحظات — جميع الإدارات في النطاق المحدد ملتزمة بدون حالات عدم مطابقة.`
            : `Zero findings — all departments in scope are fully compliant with zero NCs.`;
    }}

    const ncByDoc = {{}};
    filteredArch.filter(r => r.verification === 'غير مطابق' && r.doc_code).forEach(r => {{
        ncByDoc[r.doc_code] = (ncByDoc[r.doc_code] || 0) + 1;
    }});
    const sortedDocs = Object.entries(ncByDoc).sort((a, b) => b[1] - a[1]);
    if (sortedDocs.length > 0) {{
        const topDocEsc = escapeHtml(sortedDocs[0][0]);
        document.getElementById('card-3-d').innerHTML = isAr
            ? `الوثيقة <strong class="text-amber-400">${{topDocEsc}}</strong> سجلت أعلى تكرار للملاحظات بواقع <strong>${{sortedDocs[0][1]}}</strong> حالة عدم مطابقة.`
            : `Document <strong class="text-amber-400">${{topDocEsc}}</strong> recorded the highest recurrence with <strong>${{sortedDocs[0][1]}}</strong> NCs.`;
    }} else {{
        document.getElementById('card-3-d').innerHTML = isAr
            ? `لا توجد وثائق مسجل عليها حالات عدم مطابقة في هذه الفترة.`
            : `No documents recorded non-conformities during this period.`;
    }}

    const audMap = {{}};
    filteredSched.forEach(r => {{
        if (r.auditor) audMap[r.auditor] = (audMap[r.auditor] || 0) + 1;
    }});
    const sortedAuds = Object.entries(audMap).sort((a, b) => b[1] - a[1]);
    if (sortedAuds.length > 0) {{
        const audPct = totalPlan > 0 ? Math.round((sortedAuds[0][1] / totalPlan) * 100) : 0;
        const topAudEsc = escapeHtml(sortedAuds[0][0]);
        document.getElementById('card-4-d').innerHTML = isAr
            ? `أعلى مساهمة للمراجع <strong class="text-cyan-400">${{topAudEsc}}</strong> بإجمالي <strong>${{sortedAuds[0][1]}}</strong> مراجعة (${{audPct}}% من الخطة).`
            : `Top contributor: <strong class="text-cyan-400">${{topAudEsc}}</strong> with <strong>${{sortedAuds[0][1]}}</strong> audits (${{audPct}}% of plan).`;
    }} else {{
        document.getElementById('card-4-d').innerHTML = isAr
            ? `لم يتم تعيين مراجعين ضمن الفلتر الحالي.`
            : `No auditors assigned within the active filter.`;
    }}
}}

function initCharts() {{
    const isDark = currentTheme === 'dark';
    const gridColor = isDark ? 'rgba(255,255,255,0.07)' : 'rgba(15,23,42,0.08)';
    const textColor = isDark ? '#94a3b8' : '#475569';

    charts.trend = new Chart(document.getElementById('trendChart').getContext('2d'), {{
        type: 'line',
        data: {{
            labels: MONTHS_AR,
            datasets: [
                {{ label: 'غير مطابق', data: Array(12).fill(null), borderColor: '#f43f5e', backgroundColor: 'rgba(244,63,94,0.16)', fill: true, tension: 0.35, spanGaps: true, borderWidth: 3, pointRadius: 5, pointHoverRadius: 7, pointBackgroundColor: '#f43f5e', pointBorderColor: '#0f172a', pointBorderWidth: 2 }}
            ]
        }},
        options: {{
            responsive: true, maintainAspectRatio: false,
            plugins: {{ legend: {{ display: false }} }},
            scales: {{
                x: {{ grid: {{ color: gridColor }}, ticks: {{ color: textColor, font: {{ family: 'Cairo' }} }} }},
                y: {{ beginAtZero: true, suggestedMax: 5, grid: {{ color: gridColor }}, ticks: {{ color: textColor, stepSize: 1, precision: 0 }} }}
            }}
        }}
    }});

    charts.auditor = new Chart(document.getElementById('auditorChart').getContext('2d'), {{
        type: 'doughnut',
        data: {{
            labels: [],
            datasets: [{{ data: [], backgroundColor: ['#10b981', '#3b82f6', '#8b5cf6', '#f59e0b', '#ec4899', '#06b6d4', '#14b8a6', '#f97316'], borderWidth: 2, borderColor: isDark ? '#1e293b' : '#ffffff' }}]
        }},
        options: {{
            responsive: true, maintainAspectRatio: false, cutout: '62%',
            plugins: {{ legend: {{ position: 'bottom', labels: {{ color: textColor, font: {{ family: 'Cairo', size: 11 }}, padding: 12 }} }} }}
        }}
    }});

    charts.dept = new Chart(document.getElementById('deptChart').getContext('2d'), {{
        type: 'bar',
        data: {{
            labels: [],
            datasets: [
                {{ label: 'مطابق', data: [], backgroundColor: 'rgba(16,185,129,0.85)', borderRadius: 5 }},
                {{ label: 'غير مطابق', data: [], backgroundColor: 'rgba(244,63,94,0.85)', borderRadius: 5 }}
            ]
        }},
        options: {{
            indexAxis: 'y', responsive: true, maintainAspectRatio: false,
            plugins: {{ legend: {{ position: 'top', labels: {{ color: textColor, font: {{ family: 'Cairo' }} }} }} }},
            scales: {{
                x: {{ stacked: true, grid: {{ color: gridColor }}, ticks: {{ color: textColor, precision: 0 }} }},
                y: {{ stacked: true, grid: {{ display: false }}, ticks: {{ color: textColor, font: {{ family: 'Cairo', weight: 'bold', size: 11 }} }} }}
            }}
        }}
    }});

    charts.docs = new Chart(document.getElementById('docsChart').getContext('2d'), {{
        type: 'bar',
        data: {{
            labels: [],
            datasets: [{{ label: 'حالات عدم المطابقة', data: [], backgroundColor: 'rgba(244,63,94,0.85)', borderRadius: 6 }}]
        }},
        options: {{
            indexAxis: 'y',
            responsive: true, maintainAspectRatio: false,
            plugins: {{ legend: {{ display: false }} }},
            scales: {{
                x: {{ beginAtZero: true, grid: {{ color: gridColor }}, ticks: {{ color: textColor, stepSize: 1, precision: 0 }} }},
                y: {{ grid: {{ display: false }}, ticks: {{ color: textColor, font: {{ family: 'Cairo', weight: 'bold', size: 11 }} }} }}
            }}
        }}
    }});
}}

function updateCharts() {{
    if (!charts.trend) return;
    const isAr = currentLang === 'ar';

    const mNc = Array(12).fill(0);
    filteredArch.forEach(r => {{
        if (r.month >= 1 && r.month <= 12) {{
            if (r.verification === 'غير مطابق') mNc[r.month - 1]++;
        }}
    }});
    charts.trend.data.labels = isAr ? MONTHS_AR : MONTHS_EN;
    charts.trend.data.datasets[0].label = isAr ? 'غير مطابق' : 'Non-Compliant';
    charts.trend.data.datasets[0].data = mNc.map(v => (v > 0 ? v : null));
    charts.trend.update();

    const audMap = {{}};
    filteredSched.forEach(r => {{
        if (r.auditor) audMap[r.auditor] = (audMap[r.auditor] || 0) + 1;
    }});
    const audEntries = Object.entries(audMap).sort((a, b) => b[1] - a[1]);
    charts.auditor.data.labels = audEntries.map(e => `${{e[0]}} (${{e[1]}})`);
    charts.auditor.data.datasets[0].data = audEntries.map(e => e[1]);
    charts.auditor.update();

    const deptComp = {{}}, deptNc = {{}};
    filteredArch.forEach(r => {{
        if (r.verification === 'مطابق') deptComp[r.department] = (deptComp[r.department] || 0) + 1;
        if (r.verification === 'غير مطابق') deptNc[r.department] = (deptNc[r.department] || 0) + 1;
    }});
    const allDepts = Array.from(new Set([...Object.keys(deptComp), ...Object.keys(deptNc)]));
    const dynamicHeight = Math.max(360, allDepts.length * 36);
    const deptWrap = document.getElementById('dept-chart-wrap');
    if (deptWrap) {{
        deptWrap.style.height = `${{dynamicHeight}}px`;
    }}
    charts.dept.data.labels = allDepts;
    charts.dept.data.datasets[0].label = isAr ? 'مطابق' : 'Compliant';
    charts.dept.data.datasets[1].label = isAr ? 'غير مطابق' : 'Non-Compliant';
    charts.dept.data.datasets[0].data = allDepts.map(d => deptComp[d] || 0);
    charts.dept.data.datasets[1].data = allDepts.map(d => deptNc[d] || 0);
    charts.dept.resize();
    charts.dept.update();

    const docMap = {{}};
    filteredArch.filter(r => r.verification === 'غير مطابق' && r.doc_code).forEach(r => {{
        docMap[r.doc_code] = (docMap[r.doc_code] || 0) + 1;
    }});
    const topDocs = Object.entries(docMap).sort((a, b) => b[1] - a[1]).slice(0, 8);
    charts.docs.data.labels = topDocs.length ? topDocs.map(d => d[0]) : [I18N[currentLang].zeroNotes];
    charts.docs.data.datasets[0].label = isAr ? 'حالات عدم المطابقة' : 'Non-Conformities';
    charts.docs.data.datasets[0].data = topDocs.length ? topDocs.map(d => d[1]) : [0];
    charts.docs.update();
}}

function updateSim() {{
    const isAr = currentLang === 'ar';
    const depts = parseInt(document.getElementById('sim-in-depts').value);
    const auds = parseInt(document.getElementById('sim-in-auds').value);
    const hrs = parseInt(document.getElementById('sim-in-hrs').value);

    document.getElementById('sim-v-depts').innerText = isAr ? `${{depts}} إدارة` : `${{depts}} Depts`;
    document.getElementById('sim-v-auds').innerText = isAr ? `${{auds}} مراجعين` : `${{auds}} Auditors`;
    document.getElementById('sim-v-hrs').innerText = isAr ? `${{hrs}} ساعات` : `${{hrs}} Hours`;

    const load = (depts / auds).toFixed(1);
    const totHrs = depts * hrs;
    const audHrs = (totHrs / auds).toFixed(1);
    const utilPct = Math.min(100, Math.round((audHrs / 24) * 100));

    document.getElementById('sim-out-load').innerText = isAr ? `${{load}} مراجعة` : `${{load}} Audits`;
    document.getElementById('sim-out-hrs').innerText = isAr ? `${{totHrs}} ساعة` : `${{totHrs}} Hrs`;
    document.getElementById('sim-out-audhrs').innerText = isAr ? `${{audHrs}} ساعة` : `${{audHrs}} Hrs`;
    document.getElementById('sim-out-status').innerText = load <= 5
        ? (isAr ? 'متوازن ✓' : 'Balanced ✓')
        : (isAr ? 'ضغط مرتفع !' : 'High Load !');
    document.getElementById('sim-bar-pct').innerText = `${{utilPct}}%`;
    document.getElementById('sim-bar-fill').style.width = `${{utilPct}}%`;
    document.getElementById('sim-note-desc').innerText = isAr
        ? `توزيع ${{depts}} إدارة على ${{auds}} مراجعين يحقق عبء (${{load}} مراجعة/مراجع) بإجمالي ${{audHrs}} ساعة لكل مراجع في الدورة مع مراعاة استقلالية المراجع (ISO 19011).`
        : `Distributing ${{depts}} departments across ${{auds}} auditors yields ${{load}} audits/auditor (${{audHrs}} hrs/auditor per cycle) while preserving ISO 19011 independence.`;
}}

function renderTable() {{
    const isAr = currentLang === 'ar';
    const q = document.getElementById('tbl-search').value.toLowerCase().trim();
    const rows = filteredSched.filter(r => {{
        return !q || r.department.toLowerCase().includes(q) || r.auditor.toLowerCase().includes(q) || r.factory.toLowerCase().includes(q);
    }});

    const total = rows.length;
    const pages = Math.ceil(total / pageSize) || 1;
    if (currentPage > pages) currentPage = pages;
    const start = (currentPage - 1) * pageSize;
    const slice = rows.slice(start, start + pageSize);

    const tbody = document.getElementById('tbl-body');
    if (slice.length === 0) {{
        tbody.innerHTML = `<tr><td colspan="9" class="py-8 text-center text-slate-500">${{escapeHtml(I18N[currentLang].noRows)}}</td></tr>`;
    }} else {{
        tbody.innerHTML = slice.map((r, i) => {{
            let badge = isAr
                ? `<span class="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-slate-800 text-slate-300 border border-slate-700">⏳ مخطط</span>`
                : `<span class="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-slate-800 text-slate-300 border border-slate-700">⏳ PLANNED</span>`;
            if (r.status === 'CLOSE') {{
                badge = isAr
                    ? `<span class="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-emerald-500/15 text-emerald-400 border border-emerald-500/30">🔒 مغلق CLOSE</span>`
                    : `<span class="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-emerald-500/15 text-emerald-400 border border-emerald-500/30">🔒 CLOSED</span>`;
            }} else if (r.status === 'OPEN') {{
                badge = isAr
                    ? `<span class="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-amber-500/15 text-amber-400 border border-amber-500/30">📝 مسودة OPEN</span>`
                    : `<span class="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-amber-500/15 text-amber-400 border border-amber-500/30">📝 DRAFT OPEN</span>`;
            }}
            if (r.is_overdue) {{
                badge += isAr
                    ? ` <span class="px-2.5 py-0.5 rounded-full text-[10px] font-bold bg-rose-500/20 text-rose-400">متأخر ${{r.delay_days}}ي</span>`
                    : ` <span class="px-2.5 py-0.5 rounded-full text-[10px] font-bold bg-rose-500/20 text-rose-400">Overdue ${{r.delay_days}}d</span>`;
            }}

            const pDisp = isAr ? escapeHtml(r.planned_ar) : escapeHtml(r.planned_date || '-');
            const aDisp = isAr ? escapeHtml(r.actual_ar) : escapeHtml(r.actual_date || '-');

            const rowOverdueCls = r.is_overdue ? 'dash-row-overdue ' : '';
            return `<tr class="${{rowOverdueCls}}hover:bg-slate-900/60 transition">
                <td class="py-2.5 px-3 text-center font-mono text-slate-500">${{start + i + 1}}</td>
                <td class="py-2.5 px-3 font-semibold">${{escapeHtml(r.factory)}}</td>
                <td class="py-2.5 px-3 font-bold text-white">${{escapeHtml(r.department)}}</td>
                <td class="py-2.5 px-3 text-cyan-300 font-semibold">${{escapeHtml(r.auditor || '-')}}</td>
                <td class="py-2.5 px-3">${{escapeHtml(r.quarter)}}</td>
                <td class="py-2.5 px-3 font-mono" dir="ltr">${{pDisp}}</td>
                <td class="py-2.5 px-3 font-mono text-emerald-400" dir="ltr">${{aDisp}}</td>
                <td class="py-2.5 px-3 text-center font-mono font-bold">${{r.sigs}}/5</td>
                <td class="py-2.5 px-3 text-center">${{badge}}</td>
            </tr>`;
        }}).join('');
    }}

    document.getElementById('tbl-info').innerText = isAr
        ? `عرض ${{total === 0 ? 0 : start + 1}} إلى ${{Math.min(start + pageSize, total)}} من إجمالي ${{total}} سجل`
        : `Showing ${{total === 0 ? 0 : start + 1}} to ${{Math.min(start + pageSize, total)}} of ${{total}} records`;
    document.getElementById('page-disp').innerText = isAr ? `صفحة ${{currentPage}} من ${{pages}}` : `Page ${{currentPage}} of ${{pages}}`;
    document.getElementById('btn-prev').disabled = currentPage === 1;
    document.getElementById('btn-next').disabled = currentPage === pages;
}}

function changePage(d) {{ currentPage += d; renderTable(); }}

function exportCSV() {{
    let csv = "\\uFEFFFactory,Department,Auditor,Year,Quarter,PlannedDate,ActualDate,Signatures,Status\\n";
    filteredSched.forEach(r => {{
        const escCsv = (v) => `"${{String(v || '').replace(/"/g, '""')}}"`;
        csv += `${{escCsv(r.factory)}},${{escCsv(r.department)}},${{escCsv(r.auditor)}},${{r.year}},${{escCsv(r.quarter)}},${{escCsv(r.planned_date)}},${{escCsv(r.actual_date)}},${{r.sigs}}/5,${{escCsv(r.status)}}\\n`;
    }});
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([csv], {{ type: 'text/csv;charset=utf-8;' }}));
    a.download = `IMS_Audit_Dashboard_${{Date.now()}}.csv`;
    a.click();
}}

function exportJSON() {{
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([JSON.stringify(filteredSched, null, 2)], {{ type: 'application/json' }}));
    a.download = `IMS_Audit_Dashboard_${{Date.now()}}.json`;
    a.click();
}}

function _setTxt(id, val) {{
    const el = document.getElementById(id);
    if (el) el.innerText = val;
}}

function applyLangToUI() {{
    const isAr = currentLang === 'ar';
    const t = I18N[currentLang];

    document.documentElement.lang = currentLang;
    document.documentElement.dir = isAr ? 'rtl' : 'ltr';
    document.getElementById('master-table').className = `w-full text-xs text-slate-300 ${{isAr ? 'text-right' : 'text-left'}}`;

    _setTxt('lang-label', t.langLabel);
    _setTxt('app-title', t.appTitle);
    _setTxt('app-subtitle', t.appSubtitle);
    _setTxt('theme-label', currentTheme === 'dark' ? t.themeDark : t.themeLight);
    _setTxt('btn-export-pdf', t.btnPrint);

    _setTxt('filter-title', t.filterTitle);
    _setTxt('active-filter-badge', t.filterBadge);
    _setTxt('btn-reset-filters', t.btnReset);
    _setTxt('lbl-filter-factory', t.lblFactory);
    _setTxt('lbl-filter-year', t.lblYear);
    _setTxt('lbl-filter-quarter', t.lblQuarter);
    _setTxt('lbl-filter-dept', t.lblDept);
    _setTxt('lbl-filter-auditor', t.lblAuditor);

    _setTxt('kpi-t-1', t.kpi1);
    _setTxt('kpi-t-2', t.kpi2);
    _setTxt('kpi-t-3', t.kpi3);
    _setTxt('kpi-t-4', t.kpi4);
    _setTxt('kpi-t-5', t.kpi5);

    _setTxt('ch-title-trend', t.chTrendT);
    _setTxt('ch-sub-trend', t.chTrendS);
    _setTxt('leg-nc', t.legNc);
    const tf1 = document.getElementById('trend-foot-1');
    if (tf1) tf1.innerHTML = `<i class="fa-solid fa-circle-info text-emerald-400 ${{isAr ? 'ml-1' : 'mr-1'}}"></i> ${{escapeHtml(t.trendFoot1)}}`;

    _setTxt('ch-title-aud', t.chAudT);
    _setTxt('ch-sub-aud', t.chAudS);
    _setTxt('aud-insight-foot', t.audFoot);

    _setTxt('ch-title-dept', t.chDeptT);
    _setTxt('ch-sub-dept', t.chDeptS);
    _setTxt('badge-top-dept', t.badgeDept);

    _setTxt('ch-title-docs', t.chDocsT);
    _setTxt('ch-sub-docs', t.chDocsS);

    _setTxt('sim-title', t.simTitle);
    _setTxt('sim-sub', t.simSub);
    const sb = document.getElementById('sim-badge');
    if (sb) sb.innerHTML = `<i class="fa-solid fa-bolt text-amber-400 ${{isAr ? 'ml-1' : 'mr-1'}}"></i> ${{escapeHtml(t.simBadge)}}`;
    _setTxt('sim-l-1', t.simL1);
    _setTxt('sim-l-2', t.simL2);
    _setTxt('sim-l-3', t.simL3);
    _setTxt('sim-r-1', t.simR1);
    _setTxt('sim-r-1-sub', t.simR1Sub);
    _setTxt('sim-r-2', t.simR2);
    _setTxt('sim-r-2-sub', t.simR2Sub);
    _setTxt('sim-r-3', t.simR3);
    _setTxt('sim-r-3-sub', t.simR3Sub);
    _setTxt('sim-r-4', t.simR4);
    _setTxt('sim-note-title-txt', t.simNoteT);
    _setTxt('sim-cap-lbl', t.simCapLbl);

    _setTxt('exec-t', t.execT);
    _setTxt('exec-s', t.execS);
    _setTxt('card-1-t', t.card1T);
    _setTxt('card-2-t', t.card2T);
    _setTxt('card-3-t', t.card3T);
    _setTxt('card-4-t', t.card4T);

    _setTxt('tbl-title', t.tblTitle);
    _setTxt('tbl-sub', t.tblSub);
    const ts = document.getElementById('tbl-search');
    if (ts) ts.placeholder = t.tblSearch;
    _setTxt('th-factory', t.thFactory);
    _setTxt('th-dept', t.thDept);
    _setTxt('th-auditor', t.thAuditor);
    _setTxt('th-quarter', t.thQuarter);
    _setTxt('th-planned', t.thPlanned);
    _setTxt('th-actual', t.thActual);
    _setTxt('th-sigs', t.thSigs);
    _setTxt('th-status', t.thStatus);
    _setTxt('btn-prev', t.btnPrev);
    _setTxt('btn-next', t.btnNext);
}}

function toggleLanguage() {{
    currentLang = currentLang === 'ar' ? 'en' : 'ar';
    applyLangToUI();
    initFilters();
    updateKPIsAndInsights();
    updateCharts();
    updateSim();
    renderTable();
}}

function toggleTheme() {{
    const html = document.documentElement;
    const t = I18N[currentLang];
    if (currentTheme === 'dark') {{
        currentTheme = 'light';
        html.classList.remove('dark'); html.classList.add('light');
        document.body.classList.remove('bg-[#0B1120]', 'text-[#E2E8F0]');
        document.body.classList.add('bg-[#F3F5F8]', 'text-[#1E293B]');
        const ti = document.getElementById('theme-icon'); if (ti) ti.className = 'fa-solid fa-sun text-amber-500';
        _setTxt('theme-label', t.themeLight);
    }} else {{
        currentTheme = 'dark';
        html.classList.remove('light'); html.classList.add('dark');
        document.body.classList.remove('bg-[#F3F5F8]', 'text-[#1E293B]');
        document.body.classList.add('bg-[#0B1120]', 'text-[#E2E8F0]');
        const ti = document.getElementById('theme-icon'); if (ti) ti.className = 'fa-solid fa-moon text-amber-400';
        _setTxt('theme-label', t.themeDark);
    }}
    Object.values(charts).forEach(ch => {{ if (ch) ch.destroy(); }});
    initCharts();
    updateCharts();
}}

window.onload = function() {{
    initSimulatorDefaults();
    applyLangToUI();
    initFilters();
    initCharts();
    applyFilters();
    updateSim();
}};
</script>
</body>
</html>'''

    fonts_tag = f"<style>{vendor_bundle['fonts_css']}</style>" if vendor_bundle.get("fonts_css") else ""
    fa_tag = f"<style>{vendor_bundle['fontawesome_css']}</style>" if vendor_bundle.get("fontawesome_css") else ""
    tw_tag = f"<script>{vendor_bundle['tailwindcss_js'].replace('</script>', '<\\/script>')}</script>" if vendor_bundle.get("tailwindcss_js") else ""
    chart_tag = f"<script>{vendor_bundle['chart_js'].replace('</script>', '<\\/script>')}</script>" if vendor_bundle.get("chart_js") else ""

    html_code = (
        html_code
        .replace("__OFFLINE_FONTS_TAG__", fonts_tag)
        .replace("__OFFLINE_FA_TAG__", fa_tag)
        .replace("__OFFLINE_TW_TAG__", tw_tag)
        .replace("__OFFLINE_CHART_TAG__", chart_tag)
        .replace("__ORG_SUB_AR__", sub_ar_js)
        .replace("__ORG_SUB_EN__", sub_en_js)
    )

    st.iframe(html_code, height=2350, alt="لوحة المؤشرات التنفيذية التفاعلية")