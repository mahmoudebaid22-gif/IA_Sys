import html
import threading
from datetime import datetime
import streamlit as st
from database import (
    clear_db_cache,
    ensure_tables,
    get_active_factories,
    get_conn,
    get_org_profile,
    log_system_event,
    save_org_logo,
    seed_iso9001_starter_pack,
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
from ui_components import get_global_light_enterprise_css, get_nav_icons_css
from i18n import fmt_tr, get_lang, get_theme, t, t_fmt
from tabs.tab_dashboard import render_tab_dashboard
from tabs.tab_plan import render_tab_plan
from tabs.tab_exec import render_tab_exec
from tabs.tab_reports import render_tab_reports
from tabs.tab_master import render_tab_master
from tabs.tab_admin import render_tab_admin
from tabs.tab_qualifications import render_tab_qualifications

st.set_page_config(
    page_title="منصة المراجعة الداخلية | Internal Audit Suite",
    page_icon=":material/verified_user:",
    layout="wide",
    initial_sidebar_state="expanded"
)

_LOCAL_FONT_RULES = get_local_font_css()
_DAILY_JOBS_LOCK = threading.Lock()
_DAILY_JOBS_TRIGGERED_DATE = ""


def _run_daily_background_jobs_async() -> None:
    """تشغيل النسخ الاحتياطي اليومي وتذكيرات CAPA في خيط خلفي مرة واحدة يومياً بدون تجميد شاشات المستخدمين."""
    global _DAILY_JOBS_TRIGGERED_DATE
    today_str = datetime.now().strftime("%Y-%m-%d")
    with _DAILY_JOBS_LOCK:
        if _DAILY_JOBS_TRIGGERED_DATE == today_str:
            return
        _DAILY_JOBS_TRIGGERED_DATE = today_str

    def _worker():
        bg_conn = None
        try:
            bg_conn = get_conn()
            try:
                bk_cfg = get_backup_config(bg_conn)
                if bk_cfg.get("auto_daily_backup", "1") == "1":
                    create_full_zip_backup(conn=bg_conn, is_auto_daily=True)
            except Exception as bk_ex:
                sys_logger.warning(f"Auto daily ZIP backup skipped: {bk_ex}")
            try:
                run_automated_capa_reminders(bg_conn)
            except Exception as rem_ex:
                sys_logger.warning(f"Auto CAPA reminders skipped: {rem_ex}")
        except Exception as bg_ex:
            sys_logger.warning(f"Daily background jobs worker error: {bg_ex}")
        finally:
            if bg_conn is not None:
                try:
                    bg_conn.close()
                except Exception:
                    pass

    threading.Thread(target=_worker, name="DailyQMSJobs", daemon=True).start()


def _toggle_ui_lang() -> None:
    st.session_state["ui_lang"] = "en" if get_lang() == "ar" else "ar"


def _toggle_ui_theme() -> None:
    st.session_state["ui_theme"] = "dark" if get_theme() == "light" else "light"


def main():
    st.session_state.setdefault("ui_lang", "ar")
    st.session_state.setdefault("ui_theme", "light")
    st.html(get_global_light_enterprise_css(_LOCAL_FONT_RULES, theme=get_theme(), lang=get_lang()))

    ensure_tables()
    conn = get_conn()

    try:
        # 1. التحقق من تسجيل الدخول المؤسسي (Sprint 4)
        user = render_login_screen(conn)
        if not user:
            return

        if not st.session_state.get("daily_background_jobs_checked"):
            st.session_state["daily_background_jobs_checked"] = True
            _run_daily_background_jobs_async()

        user_role = str(user.get("role") or "auditor").lower().strip()
        role_ar = user.get("role_label") or ROLE_LABELS_AR.get(user_role, user_role)
        role_disp = t(role_ar)
        user_scope = get_user_scope()

        safe_full_name = html.escape(str(user.get("full_name") or ""), quote=True)
        safe_role_disp = html.escape(str(role_disp), quote=True)

        # الهيدر الرئيسي الموحد مع أزرار اللغة والوضع المضيء/المظلم للنظام بالكامل
        shield_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="22" height="22" viewBox="0 0 24 24" '
            'fill="currentColor" aria-hidden="true">'
            '<path d="M12 2L4 5v6.09c0 5.05 3.41 9.76 8 10.91 4.59-1.15 8-5.86 8-10.91V5l-8-3zm0 2.18l6 2.25v4.66c0 4.08-2.66 7.93-6 8.94V4.18z"/>'
            '</svg>'
        )
        org_prof = get_org_profile(conn)
        hdr_title_raw = org_prof.get("org_name_en") if get_lang() == "en" else org_prof.get("org_name_ar")
        hdr_sub_raw = org_prof.get("org_subtitle_en") if get_lang() == "en" else org_prof.get("org_subtitle_ar")
        hdr_title = html.escape(hdr_title_raw or t("منصة المراجعة الداخلية"), quote=True)
        hdr_sub = html.escape(hdr_sub_raw or t("النظام الإداري المتكامل — مؤشرات الامتثال، الأداء الزمني، وحوكمة ISO 19011"), quote=True)

        with st.container(border=True, key="app_main_header_card"):
            hdr_brand_col, hdr_ctrl_col = st.columns([3.4, 1.25], vertical_alignment="center")
            hdr_dir_attr = "ltr" if get_lang() == "en" else "rtl"
            hdr_align_css = "left" if get_lang() == "en" else "right"
            with hdr_brand_col:
                st.html(
                    f"""<div class="app-hdr-brand" dir="{hdr_dir_attr}" style="display:flex;align-items:center;justify-content:flex-start;gap:14px;width:100%;direction:{hdr_dir_attr};text-align:{hdr_align_css};">
<div class="app-hdr-shield">{shield_svg}</div>
<div class="app-hdr-text" style="flex:1 1 auto;min-width:0;direction:{hdr_dir_attr};text-align:{hdr_align_css};">
<div class="app-hdr-title" style="text-align:{hdr_align_css};">{hdr_title}</div>
<div class="app-hdr-sub" style="text-align:{hdr_align_css};">{hdr_sub}</div>
</div>
</div>"""
                )
            with hdr_ctrl_col:
                c_lang, c_theme = st.columns(2, gap="small")
                with c_lang:
                    lang_btn_lbl = "English" if get_lang() == "ar" else "العربية"
                    st.button(
                        lang_btn_lbl,
                        icon=":material/translate:",
                        key="global_lang_toggle",
                        on_click=_toggle_ui_lang,
                        width="stretch",
                    )
                with c_theme:
                    is_dark = get_theme() == "dark"
                    theme_btn_lbl = (
                        t_fmt("الوضع المظلم", "Dark Mode")
                        if is_dark
                        else t_fmt("الوضع المضيء", "Light Mode")
                    )
                    theme_icon = ":material/dark_mode:" if is_dark else ":material/light_mode:"
                    st.button(
                        theme_btn_lbl,
                        icon=theme_icon,
                        key="global_theme_toggle",
                        on_click=_toggle_ui_theme,
                        width="stretch",
                    )

        with st.sidebar:
            # بطاقة المستخدم المسجل وزر الخروج وإعدادات مسار الشبكة
            scope_line_html = ""
            if user_scope["is_restricted"]:
                facs_list = user_scope.get("factories") or []
                depts_list = user_scope.get("departments") or []
                fac_txt = "، ".join(t(f) for f in facs_list) if facs_list else t("كافة المصانع")
                dept_txt = "، ".join(depts_list) if depts_list else (t("كل الإدارات") if not user_scope.get("is_dept_restricted") else t("غير محدد"))
                safe_fac = html.escape(fac_txt, quote=True)
                safe_dept = html.escape(dept_txt, quote=True)
                scope_lbl = html.escape(t("النطاق"), quote=True)
                scope_line_html = f'<div class="sb-scope-text">{scope_lbl}: {safe_fac} — {safe_dept}</div>'

            st.markdown(f"""<div class="sb-user-card">
<div class="sb-user-eyebrow">AUTHENTICATED USER</div>
<div class="sb-user-name">{safe_full_name}</div>
<div><span class="sb-role-pill">{safe_role_disp}</span></div>
{scope_line_html}
</div>""", unsafe_allow_html=True)

            if st.button(t("تسجيل الخروج"), icon=":material/logout:", width="stretch", key="sidebar_logout_btn"):
                logout_user(conn)

            if has_permission("view_master") or has_permission("edit_master_db") or has_permission("manage_system_ops"):
                with st.expander(t("إعدادات مسار الشبكة"), icon=":material/folder_shared:"):
                    curr_net_path = get_network_path(conn)
                    new_net_path = st.text_input(t("مسار ملفات التأهيل:"), value=curr_net_path)
                    if st.button(t("حفظ المسار"), icon=":material/save:", width="stretch"):
                        if not (has_permission("view_master") or has_permission("edit_master_db") or has_permission("manage_system_ops")):
                            st.error(t("⛔ غير مصرح لك بتعديل إعدادات الشبكة."))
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
                            st.success(t("✅ تم تحديث المسار."))
                            st.rerun()

        if org_prof.get("onboarding_completed") == "0" and (has_permission("manage_users") or has_permission("edit_master_db")):
            with st.expander(t("🚀 معالج التأسيس السريع للمؤسسة الجديدة (اضغط هنا لإعداد الشركة وأول موقع)"), icon=":material/rocket_launch:", expanded=True):
                ob_c1, ob_c2 = st.columns(2, gap="medium")
                with ob_c1:
                    ob_name_ar = st.text_input(t("اسم المؤسسة / الشركة بالعربية:"), value=org_prof.get("org_name_ar", ""), key="ob_org_ar")
                    ob_name_en = st.text_input(t("اسم المؤسسة بالإنجليزية:"), value=org_prof.get("org_name_en", ""), key="ob_org_en")
                    ob_logo = st.file_uploader(t("شعار الشركة (PNG/JPG — اختياري):"), type=["png", "jpg", "jpeg", "webp"], key="ob_org_logo")
                with ob_c2:
                    existing_facs_ob = get_active_factories(conn)
                    ob_site = st.text_input(
                        t("اسم أول موقع / مصنع / فرع:"),
                        value=existing_facs_ob[0] if existing_facs_ob else "",
                        placeholder=t("مثال: المصنع الرئيسي / فرع القاهرة"),
                        key="ob_first_site",
                    )
                    ob_seed_iso = st.checkbox(
                        t("تجهيز هيكل ISO 9001 مبدئي تلقائياً (5 إدارات + وثائق + بنود فحص نموذجية)"),
                        value=True,
                        key="ob_seed_iso",
                    )
                ob_b1, ob_b2 = st.columns([1.6, 1.0])
                with ob_b1:
                    if st.button(t("✅ حفظ التأسيس والبدء فوراً"), type="primary", width="stretch", key="ob_save_btn"):
                        updates_ob = [
                            ("org_name_ar", ob_name_ar.strip() or org_prof.get("org_name_ar", "")),
                            ("org_name_en", ob_name_en.strip() or org_prof.get("org_name_en", "")),
                            ("org_company1_ar", ob_name_ar.strip() or org_prof.get("org_company1_ar", "")),
                            ("org_company1_en", ob_name_en.strip() or org_prof.get("org_company1_en", "")),
                            ("onboarding_completed", "1"),
                        ]
                        if ob_logo is not None:
                            logo_rel = save_org_logo(ob_logo, slot=1)
                            updates_ob.append(("org_logo1_path", logo_rel))
                        for k_ob, v_ob in updates_ob:
                            conn.execute("INSERT OR REPLACE INTO app_config (cfg_key, cfg_value) VALUES (?, ?)", (k_ob, v_ob))
                        if ob_site.strip():
                            if ob_seed_iso:
                                seed_iso9001_starter_pack(conn, ob_site.strip())
                            else:
                                conn.execute("INSERT OR IGNORE INTO factories_master (factory_code, factory_name, is_active) VALUES ('SITE-01', ?, 1)", (ob_site.strip(),))
                        conn.commit()
                        clear_db_cache()
                        st.success(t("🎉 تم تأسيس بيانات المؤسسة بنجاح!"))
                        st.rerun()
                with ob_b2:
                    if st.button(t("تخطي المعالج حالياً"), width="stretch", key="ob_skip_btn"):
                        conn.execute("INSERT OR REPLACE INTO app_config (cfg_key, cfg_value) VALUES ('onboarding_completed', '1')")
                        conn.commit()
                        clear_db_cache()
                        st.rerun()

        # بناء شريط التنقل ديناميكياً حسب مصفوفة الصلاحيات (has_permission)
        tab_definitions = [
            ("لوحة المؤشرات التنفيذية", has_permission("view_dashboard"), render_tab_dashboard),
            ("خطة توزيع المراجعين", has_permission("view_plan") or has_permission("edit_plan") or has_permission("approve_plan"), render_tab_plan),
            ("التنفيذ والتوقيع والـ CAPA", has_permission("exec_audit") or has_permission("manage_capa") or has_permission("sign_auditor") or has_permission("sign_auditee") or has_permission("sign_qa_manager") or has_permission("verify_capa_voe"), render_tab_exec),
            ("تأهيل المراجعين والشهادات", has_permission("view_qualifications") or has_permission("manage_qualifications"), render_tab_qualifications),
            ("النماذج الرسمية A4", has_permission("view_reports") or has_permission("export_mrm"), render_tab_reports),
            ("البيانات المرجعية والأرشيف", has_permission("view_master") or has_permission("edit_master_db") or has_permission("import_bulk_data") or has_permission("run_sql_console"), render_tab_master),
            ("الصلاحيات وسجل التدقيق", has_permission("manage_users") or has_permission("view_audit_log") or has_permission("manage_system_ops"), render_tab_admin),
        ]
        allowed_tabs = {label: render_fn for label, is_allowed, render_fn in tab_definitions if is_allowed}
        if not allowed_tabs:
            st.error(t("⛔ لا تملك صلاحية الوصول إلى أي من تبويبات النظام."))
            return

        nav_options = list(allowed_tabs.keys())
        if st.session_state.get("main_nav_bar") not in allowed_tabs:
            st.session_state["main_nav_bar"] = nav_options[0]

        st.html(get_nav_icons_css(nav_options))
        active_tab = st.radio(
            t("التنقل الرئيسي"),
            options=nav_options,
            format_func=fmt_tr(),
            horizontal=True,
            label_visibility="collapsed",
            key="main_nav_bar",
        )

        render_target = allowed_tabs.get(active_tab)
        if render_target is None:
            st.error(t("⛔ غير مصرح لك بالوصول إلى هذا التبويب."))
            return
        render_target(conn)
    except Exception as ex:
        sys_logger.exception(f"Unhandled application error: {ex}")
        st.error(f"{t('حدث خطأ غير متوقع وتم تسجيله في السجل:')} {ex}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()