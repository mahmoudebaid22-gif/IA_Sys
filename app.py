import os
import html
import base64
from datetime import datetime
import streamlit as st
from database import (
    BASE_DIR,
    DB_PATH,
    get_conn,
    ensure_tables,
    cached_sidebar_stats,
    cached_query_rows,
    get_db_mtime,
    clear_db_cache,
    log_system_event,
)
from utils import get_network_path, QUARTERS_LIST, format_date_ar, get_local_font_css
from auth import (
    ROLE_LABELS_AR,
    get_user_scope,
    has_permission,
    logout_user,
    render_login_screen,
)
from logger_setup import sys_logger
from backup_manager import get_backup_config, create_full_zip_backup
from email_notifier import run_automated_capa_reminders
from tabs.tab_dashboard import render_tab_dashboard
from tabs.tab_plan import render_tab_plan
from tabs.tab_exec import render_tab_exec
from tabs.tab_reports import render_tab_reports
from tabs.tab_master import render_tab_master
from tabs.tab_admin import render_tab_admin
from tabs.tab_qualifications import render_tab_qualifications

st.set_page_config(
    page_title="IMS Audit Intelligence | Pack Line & First",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="expanded"
)


def _get_logo_b64(rel_path: str) -> str:
    full_path = os.path.join(BASE_DIR, rel_path)
    if os.path.exists(full_path):
        with open(full_path, "rb") as f:
            data = base64.b64encode(f.read()).decode("utf-8")
        return f"data:image/png;base64,{data}"
    return ""


_LOCAL_FONT_RULES = get_local_font_css()

st.markdown(f"""<style>
{_LOCAL_FONT_RULES}

/* 1. كسر متغيرات Streamlit الجذرية لإجبار جميع المكونات الداخلية على الوضع الداكن */
:root, .stApp, [data-testid="stAppViewContainer"] {{
    --primary-color: #10B981 !important;
    --background-color: #0B1120 !important;
    --secondary-background-color: #0F172A !important;
    --text-color: #F8FAFC !important;
    --font: 'Cairo', 'Tajawal', 'Segoe UI', Tahoma, sans-serif !important;
}}

/* 2. توحيد الخط مع حماية أيقونات Material Symbols */
html, body, .stApp, p, h1, h2, h3, h4, h5, h6, label, input, textarea, select, button, li, td, th {{
    font-family: 'Cairo', 'Tajawal', 'Segoe UI', Tahoma, sans-serif !important;
    font-variant-numeric: tabular-nums;
}}

[data-testid="stIconMaterial"],
.material-symbols-rounded,
.material-symbols-outlined,
.material-icons,
span[translate="no"] {{
    font-family: 'Material Symbols Rounded', 'Material Symbols Outlined', 'Material Icons' !important;
    font-feature-settings: 'liga' 1 !important;
    direction: ltr !important;
}}

/* 3. الخلفية الرئيسية */
.stApp {{
    direction: rtl;
    text-align: right;
    background: radial-gradient(circle at top right, #111C33 0%, #0B1120 55%, #070B14 100%) !important;
    color: #F8FAFC !important;
}}

div[data-testid="stArrowVegaLiteChart"],
div[data-testid="stVegaLiteChart"],
.vega-embed, .vega-embed svg, .vega-embed canvas {{
    direction: ltr !important;
    text-align: left !important;
}}

header[data-testid="stHeader"] {{
    background: rgba(11, 17, 32, 0.88) !important;
    backdrop-filter: blur(12px);
    border-bottom: 1px solid rgba(255, 255, 255, 0.08);
}}

#MainMenu, footer {{ visibility: hidden; }}

.block-container {{
    padding-top: 2rem !important;
    padding-bottom: 2.5rem !important;
    max-width: 1520px;
}}

/* 4. الترويسة التنفيذية الزجاجية */
.mk-topbar {{
    background: linear-gradient(135deg, rgba(15, 23, 42, 0.94) 0%, rgba(30, 41, 59, 0.75) 100%);
    backdrop-filter: blur(16px);
    border: 1px solid rgba(255, 255, 255, 0.1);
    border-right: 5px solid #10B981;
    border-radius: 14px;
    padding: 18px 24px;
    margin-bottom: 18px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 20px;
    box-shadow: 0 8px 32px rgba(0, 0, 0, 0.35);
}}
.mk-brand-group {{ display: flex; align-items: center; gap: 16px; }}
.mk-logos-box {{
    display: flex; align-items: center; gap: 10px; padding: 6px 12px;
    background: rgba(255, 255, 255, 0.96); border-radius: 10px;
}}
.mk-logos-box img {{ height: 34px; width: auto; object-fit: contain; }}
.mk-eyebrow {{
    font-size: 11px; font-weight: 800; letter-spacing: 0.9px;
    color: #10B981; text-transform: uppercase; margin-bottom: 3px;
}}
.mk-title {{ margin: 0; font-size: 22px; font-weight: 900; color: #FFFFFF !important; line-height: 1.3; }}
.mk-subtitle {{ margin: 4px 0 0 0; font-size: 13px; color: #94A3B8; font-weight: 500; }}
.mk-meta-pills {{ display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }}
.mk-pill {{
    background: rgba(30, 41, 59, 0.85); border: 1px solid #334155; color: #F8FAFC;
    padding: 7px 14px; border-radius: 9px; font-size: 13px; font-weight: 700; white-space: nowrap;
}}
.mk-pill-active {{
    background: rgba(16, 185, 129, 0.16); border-color: rgba(16, 185, 129, 0.5); color: #34D399;
}}

/* 5. شريط التنقل الرئيسي */
div[data-testid="stRadio"].main-nav-radio > div[role="radiogroup"],
div.st-key-main_nav_bar div[role="radiogroup"] {{
    display: flex !important;
    flex-direction: row !important;
    width: 100% !important;
    gap: 10px !important;
    direction: rtl !important;
    background: #0F172A !important;
    padding: 8px !important;
    border-radius: 14px !important;
    border: 1px solid #334155 !important;
    margin-bottom: 22px !important;
}}
div.st-key-main_nav_bar div[role="radiogroup"] > label {{
    flex: 1 1 0% !important;
    display: flex !important;
    justify-content: center !important;
    align-items: center !important;
    background: #162036 !important;
    border: 1px solid #2A3954 !important;
    border-radius: 10px !important;
    padding: 11px 12px !important;
    min-height: 46px !important;
    margin: 0 !important;
    cursor: pointer !important;
    transition: all 0.18s ease !important;
}}
div.st-key-main_nav_bar div[role="radiogroup"] > label > div:first-child {{
    display: none !important;
}}
div.st-key-main_nav_bar div[role="radiogroup"] > label p,
div.st-key-main_nav_bar div[role="radiogroup"] > label span {{
    color: #E2E8F0 !important;
    -webkit-text-fill-color: #E2E8F0 !important;
    font-size: 14px !important;
    font-weight: 700 !important;
    margin: 0 !important;
    text-align: center !important;
}}
div.st-key-main_nav_bar div[role="radiogroup"] > label:hover {{
    background: #1E2D4A !important;
    border-color: #10B981 !important;
}}
div.st-key-main_nav_bar div[role="radiogroup"] > label:has(input:checked) {{
    background: linear-gradient(135deg, #059669 0%, #0D9488 100%) !important;
    border: 1px solid #34D399 !important;
    box-shadow: 0 4px 16px rgba(16, 185, 129, 0.35) !important;
}}
div.st-key-main_nav_bar div[role="radiogroup"] > label:has(input:checked) p,
div.st-key-main_nav_bar div[role="radiogroup"] > label:has(input:checked) span {{
    color: #FFFFFF !important;
    -webkit-text-fill-color: #FFFFFF !important;
    font-weight: 900 !important;
}}

/* دعم التبويبات الفرعية st.tabs */
.stTabs [data-baseweb="tab-list"] {{
    display: flex !important;
    width: 100% !important;
    gap: 10px !important;
    direction: rtl !important;
    background: #0F172A !important;
    padding: 8px !important;
    border-radius: 14px !important;
    border: 1px solid #334155 !important;
    margin-bottom: 18px !important;
}}
.stTabs [data-baseweb="tab-highlight"],
.stTabs [data-baseweb="tab-border"] {{
    display: none !important;
}}
.stTabs button[data-baseweb="tab"] {{
    flex: 1 1 0% !important;
    justify-content: center !important;
    align-items: center !important;
    background: #162036 !important;
    border: 1px solid #2A3954 !important;
    border-radius: 10px !important;
    padding: 10px 12px !important;
    min-height: 42px !important;
    opacity: 1 !important;
}}
.stTabs button[data-baseweb="tab"] p,
.stTabs button[data-baseweb="tab"] span {{
    color: #E2E8F0 !important;
    -webkit-text-fill-color: #E2E8F0 !important;
    font-size: 14px !important;
    font-weight: 700 !important;
    opacity: 1 !important;
    margin: 0 !important;
}}
.stTabs button[data-baseweb="tab"]:hover {{
    background: #1E2D4A !important;
    border-color: #10B981 !important;
}}
.stTabs button[data-baseweb="tab"][aria-selected="true"] {{
    background: linear-gradient(135deg, #059669 0%, #0D9488 100%) !important;
    border: 1px solid #34D399 !important;
    box-shadow: 0 4px 16px rgba(16, 185, 129, 0.35) !important;
}}
.stTabs button[data-baseweb="tab"][aria-selected="true"] p,
.stTabs button[data-baseweb="tab"][aria-selected="true"] span {{
    color: #FFFFFF !important;
    -webkit-text-fill-color: #FFFFFF !important;
    font-weight: 900 !important;
}}

div[data-testid="stWidgetLabel"] p,
div[data-testid="stWidgetLabel"] label {{
    color: #CBD5E1 !important;
    -webkit-text-fill-color: #CBD5E1 !important;
    font-size: 13px !important;
    font-weight: 700 !important;
    margin-bottom: 4px !important;
}}

div[data-baseweb="select"] > div,
div[data-baseweb="input"],
div[data-baseweb="base-input"],
div[data-baseweb="textarea"],
.stTextInput > div > div,
.stNumberInput > div > div,
.stDateInput > div > div,
.stSelectbox > div > div,
.stMultiSelect > div > div {{
    background: #0F172A !important;
    background-color: #0F172A !important;
    border-color: #334155 !important;
    border-radius: 9px !important;
    color: #F8FAFC !important;
}}

div[data-baseweb="select"] div,
div[data-baseweb="input"] div,
div[data-baseweb="base-input"] div,
div[data-baseweb="textarea"] div {{
    background: transparent !important;
    background-color: transparent !important;
}}

input, textarea,
div[data-baseweb="select"] span:not([data-testid="stIconMaterial"]),
div[data-baseweb="select"] div {{
    color: #F8FAFC !important;
    -webkit-text-fill-color: #F8FAFC !important;
    font-size: 14px !important;
    font-weight: 600 !important;
    background: transparent !important;
}}
input:disabled, textarea:disabled {{
    color: #CBD5E1 !important;
    -webkit-text-fill-color: #CBD5E1 !important;
    opacity: 0.95 !important;
}}

ul[data-baseweb="menu"],
div[data-baseweb="popover"] > div,
div[role="listbox"],
div[data-baseweb="calendar"] {{
    background: #0F172A !important;
    background-color: #0F172A !important;
    border: 1px solid #334155 !important;
    color: #F8FAFC !important;
}}
ul[data-baseweb="menu"] li,
div[role="option"] {{
    background: #0F172A !important;
    color: #F8FAFC !important;
}}
ul[data-baseweb="menu"] li:hover,
div[role="option"]:hover,
ul[data-baseweb="menu"] li[aria-selected="true"] {{
    background: rgba(16, 185, 129, 0.25) !important;
    color: #FFFFFF !important;
}}

div[data-testid="stAlert"] {{
    background: rgba(30, 41, 59, 0.85) !important;
    border: 1px solid #334155 !important;
    border-right: 4px solid #3B82F6 !important;
    border-radius: 10px !important;
    color: #F8FAFC !important;
}}
div[data-testid="stAlert"] p {{
    color: #F8FAFC !important;
    font-weight: 600 !important;
}}

.stButton > button,
.stDownloadButton > button,
div[data-testid="stFormSubmitButton"] > button {{
    border-radius: 9px !important;
    font-weight: 700 !important;
    font-size: 14px !important;
    border: 1px solid #334155 !important;
    background: #1E293B !important;
    color: #F8FAFC !important;
    min-height: 42px !important;
}}
.stButton > button p, .stDownloadButton > button p, div[data-testid="stFormSubmitButton"] > button p {{
    color: #F8FAFC !important;
}}
.stButton > button:hover, .stDownloadButton > button:hover, div[data-testid="stFormSubmitButton"] > button:hover {{
    border-color: #10B981 !important;
    background: rgba(16, 185, 129, 0.2) !important;
}}
.stButton > button[kind="primary"], div[data-testid="stFormSubmitButton"] > button[kind="primary"] {{
    background: linear-gradient(135deg, #059669 0%, #10B981 100%) !important;
    border: 1px solid #34D399 !important;
}}

div[data-testid="stMetric"] {{
    background: #0F172A !important;
    border: 1px solid #334155 !important;
    border-radius: 12px;
    padding: 14px 16px;
}}
div[data-testid="stMetricLabel"] p {{ font-size: 12.5px !important; color: #94A3B8 !important; }}
div[data-testid="stMetricValue"] div {{ font-size: 24px !important; font-weight: 900 !important; color: #FFFFFF !important; }}

div[data-testid="stExpander"],
div[data-testid="stVerticalBlockBorderWrapper"] {{
    background: rgba(15, 23, 42, 0.88) !important;
    border-radius: 14px !important;
    border: 1px solid #334155 !important;
}}
div[data-testid="stExpander"] summary p {{ color: #F8FAFC !important; font-weight: 700 !important; }}

h1, h2, h3, h4 {{ color: #FFFFFF !important; font-weight: 800 !important; }}
.stMarkdown p, .stMarkdown li, .stCaption, small {{ color: #CBD5E1 !important; font-size: 13.5px !important; }}

section[data-testid="stSidebar"] {{
    background: linear-gradient(180deg, #0D1526 0%, #090E1A 100%) !important;
    border-left: 1px solid #1E293B !important;
}}
.sb-header {{
    padding: 13px 15px; background: rgba(30, 41, 59, 0.65);
    border: 1px solid #334155; border-right: 3px solid #10B981; border-radius: 11px; margin-bottom: 14px;
}}
.sb-kpi-box {{
    background: rgba(30, 41, 59, 0.55); border: 1px solid #334155;
    border-radius: 11px; padding: 12px 14px; margin-bottom: 10px;
}}
.sb-kpi-label {{ font-size: 12px; font-weight: 700; color: #94A3B8; }}
.sb-kpi-val {{ font-size: 22px; font-weight: 900; color: #FFFFFF; margin-top: 2px; }}
.sb-bar-track {{ width: 100%; height: 6px; background: rgba(255, 255, 255, 0.12); border-radius: 99px; overflow: hidden; margin-top: 8px; }}
.sb-bar-fill {{ height: 100%; background: linear-gradient(90deg, #10B981 0%, #3B82F6 100%); border-radius: 99px; }}

.closed-banner {{ background: rgba(239, 68, 68, 0.16); color: #FECACA; border: 1px solid rgba(239, 68, 68, 0.45); border-right: 4px solid #EF4444; padding: 12px 16px; border-radius: 10px; font-weight: 700; font-size: 13.5px; margin-bottom: 14px; }}
.draft-banner {{ background: rgba(245, 158, 11, 0.16); color: #FDE68A; border: 1px solid rgba(245, 158, 11, 0.45); border-right: 4px solid #F59E0B; padding: 12px 16px; border-radius: 10px; font-weight: 700; font-size: 13.5px; margin-bottom: 14px; }}
.approved-plan-banner {{ background: rgba(16, 185, 129, 0.16); color: #A7F3D0; border: 1px solid rgba(16, 185, 129, 0.45); border-right: 4px solid #10B981; padding: 12px 16px; border-radius: 10px; font-weight: 700; font-size: 13.5px; margin-bottom: 14px; }}
code {{ background: rgba(16, 185, 129, 0.18) !important; color: #6EE7B7 !important; padding: 2px 6px; border-radius: 5px; }}
</style>""", unsafe_allow_html=True)


def _get_scoped_sidebar_stats(scope: dict, db_mtime: float) -> dict:
    """إرجاع إحصائيات الشريط الجانبي مع عزل نطاق الـ auditee حسب المصنع والإدارة."""
    if not scope.get("is_restricted"):
        return cached_sidebar_stats(db_mtime)

    fac = str(scope.get("factory") or "").strip()
    dept = str(scope.get("department") or "").strip()
    clauses = []
    params = []
    if fac and fac != "الكل":
        clauses.append("TRIM(COALESCE(factory, '')) = ?")
        params.append(fac)
    if dept:
        clauses.append("TRIM(COALESCE(department, '')) = ?")
        params.append(dept)

    if not clauses:
        return {"total_sched": 0, "done_sched": 0, "open_drafts": 0, "open_capas": 0}

    where_sql = " WHERE " + " AND ".join(clauses)
    params_t = tuple(params)

    total_rows = cached_query_rows(f"SELECT COUNT(*) AS cnt FROM audit_schedule{where_sql}", params_t, db_mtime)
    done_rows = cached_query_rows(
        f"SELECT COUNT(*) AS cnt FROM audit_schedule{where_sql} AND actual_date IS NOT NULL AND TRIM(actual_date) != ''",
        params_t,
        db_mtime,
    )
    draft_rows = cached_query_rows(
        f"SELECT COUNT(*) AS cnt FROM audit_headers{where_sql} AND UPPER(COALESCE(workflow_status, '')) = 'OPEN'",
        params_t,
        db_mtime,
    )
    open_capas = 0
    try:
        capa_rows = cached_query_rows(
            f"SELECT COUNT(*) AS cnt FROM capa_actions{where_sql} AND COALESCE(capa_status, '') != 'مغلق'",
            params_t,
            db_mtime,
        )
        open_capas = int(capa_rows[0]["cnt"]) if capa_rows else 0
    except Exception:
        open_capas = 0

    return {
        "total_sched": int(total_rows[0]["cnt"]) if total_rows else 0,
        "done_sched": int(done_rows[0]["cnt"]) if done_rows else 0,
        "open_drafts": int(draft_rows[0]["cnt"]) if draft_rows else 0,
        "open_capas": open_capas,
    }


def main():
    ensure_tables()
    conn = get_conn()

    try:
        # 1. التحقق من تسجيل الدخول المؤسسي (Sprint 4)
        user = render_login_screen(conn)
        if not user:
            return

        if not st.session_state.get("daily_background_jobs_checked"):
            st.session_state["daily_background_jobs_checked"] = True
            try:
                bk_cfg = get_backup_config(conn)
                if bk_cfg.get("auto_daily_backup", "1") == "1":
                    create_full_zip_backup(conn=conn, is_auto_daily=True)
            except Exception as bk_ex:
                sys_logger.warning(f"Auto daily ZIP backup skipped: {bk_ex}")
            try:
                run_automated_capa_reminders(conn)
            except Exception as rem_ex:
                sys_logger.warning(f"Auto CAPA reminders skipped: {rem_ex}")

        user_role = str(user.get("role") or "auditor").lower().strip()
        role_ar = ROLE_LABELS_AR.get(user_role, user_role)
        user_scope = get_user_scope()

        today_dt = datetime.now().date()
        curr_q_name = QUARTERS_LIST[(today_dt.month - 1) // 3]
        today_ar = format_date_ar(today_dt)

        packline_b64 = _get_logo_b64("logos/packline.png")
        first_b64 = _get_logo_b64("logos/first.png")
        logos_html = ""
        if packline_b64 or first_b64:
            imgs = []
            if packline_b64:
                imgs.append(f'<img src="{packline_b64}" alt="Pack Line">')
            if first_b64:
                imgs.append(f'<img src="{first_b64}" alt="First">')
            logos_html = f'<div class="mk-logos-box">{"".join(imgs)}</div>'

        safe_q_name = html.escape(str(curr_q_name), quote=True)
        safe_today_ar = html.escape(str(today_ar), quote=True)
        safe_full_name = html.escape(str(user.get("full_name") or ""), quote=True)
        safe_role_ar = html.escape(str(role_ar), quote=True)
        safe_db_name = html.escape(os.path.basename(DB_PATH), quote=True)

        st.markdown(f"""<div class="mk-topbar">
<div class="mk-brand-group">
{logos_html}
<div>
<div class="mk-eyebrow">INTEGRATED MANAGEMENT SYSTEM • INTERNAL AUDIT SUITE</div>
<h1 class="mk-title">منصة حوكمة والمراجعة الداخلية — باك لاين & فيرست</h1>
<p class="mk-subtitle">نظام التخطيط الربعي، التحقق الميداني، الاعتماد الرقمي، وإصدار السجلات الرسمية ISO</p>
</div>
</div>
<div class="mk-meta-pills">
<div class="mk-pill mk-pill-active">● الدورة الحالية: {safe_q_name} {today_dt.year}</div>
<div class="mk-pill">📅 {safe_today_ar}</div>
</div>
</div>""", unsafe_allow_html=True)

        with st.sidebar:
            # بطاقة المستخدم المسجل وزر الخروج
            scope_line_html = ""
            if user_scope["is_restricted"]:
                safe_fac = html.escape(user_scope["factory"] or "غير محدد", quote=True)
                safe_dept = html.escape(user_scope["department"] or "غير محدد", quote=True)
                scope_line_html = (
                    f'<div style="font-size: 11.5px; color: #94A3B8; margin-top: 4px;">'
                    f'🔒 النطاق: {safe_fac} — {safe_dept}</div>'
                )

            st.markdown(f"""<div class="sb-header" style="border-right-color: #3B82F6;">
<div style="font-size: 11px; font-weight: 800; color: #60A5FA; letter-spacing: 0.5px;">AUTHENTICATED USER</div>
<div style="font-size: 15px; font-weight: 900; color: #FFFFFF; margin-top: 2px;">👤 {safe_full_name}</div>
<div style="font-size: 12px; color: #34D399; font-weight: 700; margin-top: 3px;">🛡️ {safe_role_ar}</div>
{scope_line_html}
</div>""", unsafe_allow_html=True)

            if st.button("🚪 تسجيل الخروج", width="stretch"):
                logout_user(conn)

            st.divider()

            pulse_title = "الموقف التنفيذي للإدارة" if user_scope["is_restricted"] else "الموقف التنفيذي العام"
            st.markdown(f"""<div class="sb-header">
<div style="font-size: 11px; font-weight: 800; color: #10B981; letter-spacing: 0.6px;">EXECUTIVE PULSE</div>
<div style="font-size: 15px; font-weight: 800; color: #F8FAFC; margin-top: 2px;">{html.escape(pulse_title, quote=True)}</div>
</div>""", unsafe_allow_html=True)

            try:
                stats = _get_scoped_sidebar_stats(user_scope, get_db_mtime())
                total_sched = stats["total_sched"]
                done_sched = stats["done_sched"]
                open_drafts = stats["open_drafts"]
                open_capas = stats["open_capas"]
                pct_overall = int(round((done_sched / total_sched) * 100)) if total_sched > 0 else 0

                st.markdown(f"""<div class="sb-kpi-box">
<div class="sb-kpi-label">معدل إغلاق الخطة الكلي (CLOSE)</div>
<div style="display:flex; justify-content:space-between; align-items:baseline;">
<div class="sb-kpi-val">{pct_overall}%</div>
<div style="font-size:12.5px; font-weight:700; color:#CBD5E1;">{done_sched} من {total_sched}</div>
</div>
<div class="sb-bar-track"><div class="sb-bar-fill" style="width: {pct_overall}%;"></div></div>
</div>
<div style="display:grid; grid-template-columns:1fr 1fr 1fr; gap:6px; margin-bottom:12px;">
<div class="sb-kpi-box" style="margin:0; padding:10px 8px; text-align:center;">
<div class="sb-kpi-label" style="font-size:11px;">المخطط</div>
<div class="sb-kpi-val" style="font-size:18px;">{total_sched}</div>
</div>
<div class="sb-kpi-box" style="margin:0; padding:10px 8px; text-align:center;">
<div class="sb-kpi-label" style="font-size:11px;">مسودات</div>
<div class="sb-kpi-val" style="font-size:18px; color:#F59E0B;">{open_drafts}</div>
</div>
<div class="sb-kpi-box" style="margin:0; padding:10px 8px; text-align:center;">
<div class="sb-kpi-label" style="font-size:11px;">CAPA مفتوح</div>
<div class="sb-kpi-val" style="font-size:18px; color:#EF4444;">{open_capas}</div>
</div>
</div>""", unsafe_allow_html=True)
            except Exception as e:
                sys_logger.error(f"Sidebar stats error: {e}")
                st.warning(f"تنبيه قراءة الإحصائيات: {e}")

            st.divider()
            if has_permission("view_master"):
                with st.expander("⚙️ إعدادات مسار الشبكة"):
                    curr_net_path = get_network_path(conn)
                    new_net_path = st.text_input("مسار ملفات التأهيل:", value=curr_net_path)
                    if st.button("💾 حفظ المسار", width="stretch"):
                        if not has_permission("view_master"):
                            st.error("⛔ غير مصرح لك بتعديل إعدادات الشبكة.")
                        else:
                            conn.execute("INSERT OR REPLACE INTO app_config (cfg_key, cfg_value) VALUES ('network_path', ?)", (new_net_path,))
                            conn.commit()
                            clear_db_cache()
                            log_system_event(
                                conn,
                                username=user.get("username", ""),
                                full_name=user.get("full_name", ""),
                                role=user_role,
                                action="UPDATE_CONFIG",
                                target="network_path",
                                details=f"تحديث مسار الشبكة إلى: {new_net_path}",
                            )
                            sys_logger.info(f"UPDATE_NETWORK_PATH by {user.get('username')}: {new_net_path}")
                            st.success("✅ تم تحديث المسار.")
                            st.rerun()

            st.markdown(f"""<div class="sb-header" style="font-size: 12px; color: #CBD5E1; margin-top: 12px; border-right-color: #3B82F6;">
<div>🗄️ <strong style="color:#FFFFFF;">Database:</strong> <code>{safe_db_name}</code></div>
<div style="margin-top: 5px;">🔐 <strong style="color:#FFFFFF;">Security:</strong> RBAC + Audit Log + Rotating Logs</div>
</div>""", unsafe_allow_html=True)

        # بناء شريط التنقل ديناميكياً حسب مصفوفة الصلاحيات (has_permission)
        tab_definitions = [
            ("📊 لوحة المؤشرات التنفيذية", has_permission("view_dashboard"), render_tab_dashboard),
            ("📅 خطة توزيع المراجعين", has_permission("view_dashboard") or has_permission("edit_plan") or has_permission("approve_plan"), render_tab_plan),
            ("✍️ التنفيذ والتوقيع والـ CAPA", has_permission("exec_audit") or has_permission("manage_capa"), render_tab_exec),
            ("🪪 تأهيل المراجعين والشهادات", has_permission("view_qualifications"), render_tab_qualifications),
            ("🖨️ النماذج الرسمية A4", has_permission("view_dashboard"), render_tab_reports),
            ("🗂️ البيانات المرجعية والأرشيف", has_permission("view_master"), render_tab_master),
            ("🛡️ الصلاحيات وسجل التدقيق", has_permission("manage_users"), render_tab_admin),
        ]
        allowed_tabs = {label: render_fn for label, is_allowed, render_fn in tab_definitions if is_allowed}
        if not allowed_tabs:
            st.error("⛔ لا تملك صلاحية الوصول إلى أي من تبويبات النظام.")
            return

        nav_options = list(allowed_tabs.keys())
        if st.session_state.get("main_nav_bar") not in allowed_tabs:
            st.session_state["main_nav_bar"] = nav_options[0]

        active_tab = st.radio(
            "التنقل الرئيسي",
            options=nav_options,
            horizontal=True,
            label_visibility="collapsed",
            key="main_nav_bar",
        )

        render_target = allowed_tabs.get(active_tab)
        if render_target is None:
            st.error("⛔ غير مصرح لك بالوصول إلى هذا التبويب.")
            return
        render_target(conn)
    except Exception as ex:
        sys_logger.exception(f"Unhandled application error: {ex}")
        st.error(f"حدث خطأ غير متوقع وتم تسجيله في السجل: {ex}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()