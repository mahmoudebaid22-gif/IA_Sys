import os
import html
from pathlib import Path
from datetime import datetime, date
import pandas as pd
import streamlit as st
from database import (
    AUDITOR_DOCS_DIR,
    clear_db_cache,
    get_active_factories,
    log_system_event,
    resolve_safe_auditor_doc_path,
    save_auditor_document,
)
from auth import get_current_user, has_permission
from i18n import fmt_tr, get_theme, t, t_fmt
from logger_setup import sys_logger
from ui_components import (
    _classify_status_badge,
    render_enterprise_divider,
    render_enterprise_html_table,
    render_enterprise_section_heading,
    render_kpi_strip,
    render_page_header,
)
from utils import clean_text, strip_arabic_titles, format_date_ar
from print_templates import render_auditor_dossier_html


def _parse_optional_date(val: str) -> tuple[bool, str]:
    s = str(val or "").strip()
    if not s:
        return True, ""
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return True, datetime.strptime(s[:10], fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return False, s


def _cert_validity_badge(expiry_str: str) -> tuple[str, str]:
    s = str(expiry_str or "").strip()
    if not s:
        return t_fmt("✅ معتمدة (سارية)", "✅ Approved (Valid)"), "#10B981"
    ok, iso_s = _parse_optional_date(s)
    if not ok:
        return t_fmt("📌 معتمدة", "📌 Approved"), "#3B82F6"
    try:
        exp_dt = datetime.strptime(iso_s, "%Y-%m-%d").date()
        days_left = (exp_dt - date.today()).days
        if days_left < 0:
            return t_fmt("❌ منتهية الصلاحية", "❌ Expired"), "#EF4444"
        if days_left <= 45:
            return t_fmt(f"⚠️ تنتهي خلال {days_left} يوم", f"⚠️ Expires in {days_left}d"), "#F59E0B"
        return t_fmt("✅ سارية", "✅ Valid"), "#10B981"
    except Exception:
        return t_fmt("✅ معتمدة", "✅ Approved"), "#10B981"


def find_auditor_row_by_name(conn, auditor_name: str) -> dict | None:
    """البحث عن سجل المراجع في auditors_team بالاسم الكامل أو بعد إزالة الألقاب."""
    target_c = clean_text(auditor_name)
    if not target_c:
        return None
    target_s = strip_arabic_titles(target_c).replace(" ", "")
    rows = conn.execute("SELECT * FROM auditors_team ORDER BY id ASC").fetchall()
    for r in rows:
        fn = clean_text(r["full_name"])
        if fn == target_c:
            return dict(r)
    for r in rows:
        fn = clean_text(r["full_name"])
        if target_s and strip_arabic_titles(fn).replace(" ", "") == target_s:
            return dict(r)
    return None


def fetch_auditor_history(conn, auditor_name: str) -> list[dict]:
    """جلب سجل المراجعات المنفذة للمراجع من جدول الخطة."""
    target_s = strip_arabic_titles(clean_text(auditor_name)).replace(" ", "")
    rows = conn.execute(
        "SELECT factory, department, audit_number, planned_date, actual_date, status, auditor_name FROM audit_schedule ORDER BY COALESCE(NULLIF(actual_date,''), planned_date) DESC"
    ).fetchall()
    matched = []
    for r in rows:
        rn = strip_arabic_titles(clean_text(r["auditor_name"])).replace(" ", "")
        if rn and target_s and (rn == target_s or target_s in rn or rn in target_s):
            matched.append(dict(r))
    return matched


def _render_file_preview(safe_path: str | None, doc_label: str, key_suffix: str):
    """عرض مباشر داخل المتصفح لملفات الصور (st.image) والـ PDF (st.iframe) مع زر تحميل."""
    if not safe_path:
        st.warning(t_fmt("⚠️ الملف غير مرفوع أو غير موجود على القرص.", "⚠️ File not uploaded or missing on disk."))
        return

    ext = os.path.splitext(safe_path)[1].lower()
    fname = os.path.basename(safe_path)

    with open(safe_path, "rb") as f:
        file_bytes = f.read()

    c_info, c_dl = st.columns([2.2, 1])
    with c_info:
        st.caption(f"{t_fmt('📄 المستند:', '📄 Document:')} **{doc_label}** (`{fname}`)")
    with c_dl:
        mime_t = "application/pdf" if ext == ".pdf" else "application/octet-stream"
        st.download_button(
            t("تحميل الملف"),
            icon=":material/download:",
            data=file_bytes,
            file_name=fname,
            mime=mime_t,
            width="stretch",
            key=f"dl_{key_suffix}",
        )

    if ext == ".pdf":
        st.iframe(Path(safe_path), height=520, alt=f"{t('معاينة')} {doc_label}")
    else:
        st.image(safe_path, caption=doc_label, width="stretch")


def render_single_auditor_dossier(conn, auditor: dict, allow_manage: bool = False, key_prefix: str = "qual"):
    """عرض البطاقة الشخصية والشهادات المرفقة لمرجع واحد (قابل لإعادة الاستخدام في التبويبات)."""
    if not auditor or auditor.get("id") is None:
        st.info(t_fmt("ℹ️ لم يتم العثور على سجل لهذا المراجع في جدول `auditors_team`.", "ℹ️ Auditor record not found in `auditors_team`."))
        return

    aud_id = int(auditor["id"])
    curr_u = get_current_user() or {}
    u_name = curr_u.get("username", "unknown")
    u_fname = curr_u.get("full_name", "غير معروف")
    u_role = str(curr_u.get("role", "auditor")).lower().strip()

    certs = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM auditor_certificates WHERE auditor_id = ? ORDER BY issue_date DESC, id DESC",
            (aud_id,),
        ).fetchall()
    ]
    audits_history = fetch_auditor_history(conn, auditor.get("full_name", ""))

    col_card, col_certs = st.columns([1.05, 1.45])
    is_dark = get_theme() == "dark"
    c_bg = "#1E293B" if is_dark else "#F8FAFC"
    c_bd = "#334155" if is_dark else "#DCE2EA"
    c_top = "#2563EB" if is_dark else "#183B63"
    c_hi = "#93C5FD" if is_dark else "#183B63"
    c_strong = "#F8FAFC" if is_dark else "#0F172A"
    c_sub = "#94A3B8" if is_dark else "#64748B"
    c_txt = "#E2E8F0" if is_dark else "#1E293B"

    # 1. البطاقة الشخصية (Personal Card)
    with col_card:
        with st.container(border=True):
            safe_name = html.escape(str(auditor.get("full_name") or ""), quote=True)
            safe_job = html.escape(t(str(auditor.get("job_title") or "مراجع داخلي")), quote=True)
            safe_code = html.escape(str(auditor.get("emp_code") or "-"), quote=True)
            safe_dept = html.escape(str(auditor.get("auditor_dept") or "-"), quote=True)
            safe_role = html.escape(t(str(auditor.get("team_role") or "عضو")), quote=True)
            safe_deg = html.escape(t(str(auditor.get("qualification_degree") or "غير محدد")), quote=True)
            safe_app = html.escape(str(format_date_ar(auditor.get("approval_date") or "") or t("غير محدد")), quote=True)
            safe_stat = html.escape(t(str(auditor.get("qualification_status") or "مؤهل")), quote=True)
            safe_scopes = html.escape(str(auditor.get("audit_scopes") or "ISO 9001:2015 / ISO 19011"), quote=True)

            card_tag = t_fmt("AUDITOR PERSONAL CARD • بطاقة المراجع", "AUDITOR PERSONAL CARD")
            lbl_code = t_fmt("الكود الوظيفي", "Employee Code")
            lbl_role = t_fmt("الدور بالفريق", "Team Role")
            lbl_dept = t_fmt("الإدارة", "Department")
            lbl_app = t_fmt("تاريخ الاعتماد", "Approval Date")
            lbl_deg = t_fmt("المؤهل الدراسي", "Qualification")
            lbl_hist = t_fmt("المراجعات المنفذة", "Completed Audits")
            lbl_hist_u = t_fmt("مراجعة", "audits")
            lbl_sc = t_fmt("نطاق المواصفات:", "Audit Standards Scope:")
            stat_cls = _classify_status_badge(auditor.get("qualification_status") or "مؤهل")
            app_color = c_sub if str(safe_app) == html.escape(t("غير محدد"), quote=True) else c_strong
            deg_color = c_sub if str(safe_deg) == html.escape(t("غير محدد"), quote=True) else c_strong

            st.html(
                f'<div class="aud-card">'
                f'  <div class="aud-card-top">'
                f'    <div>'
                f'      <div class="aud-card-tag">{card_tag}</div>'
                f'      <div class="aud-card-name">{safe_name}</div>'
                f'      <div class="aud-card-job">{safe_job}</div>'
                f'    </div>'
                f'    <span class="chk-status-pill {stat_cls}">{safe_stat}</span>'
                f'  </div>'
                f'  <div class="aud-meta-grid">'
                f'    <div class="aud-meta-box"><span class="aud-meta-k">{lbl_code}</span><span class="aud-meta-v chk-ltr" dir="ltr">{safe_code}</span></div>'
                f'    <div class="aud-meta-box"><span class="aud-meta-k">{lbl_role}</span><span class="aud-meta-v" style="color:{c_hi};">{safe_role}</span></div>'
                f'    <div class="aud-meta-box"><span class="aud-meta-k">{lbl_dept}</span><span class="aud-meta-v">{safe_dept}</span></div>'
                f'    <div class="aud-meta-box"><span class="aud-meta-k">{lbl_app}</span><span class="aud-meta-v chk-ltr" dir="ltr" style="color:{app_color};">{safe_app}</span></div>'
                f'    <div class="aud-meta-box"><span class="aud-meta-k">{lbl_deg}</span><span class="aud-meta-v" style="color:{deg_color};">{safe_deg}</span></div>'
                f'    <div class="aud-meta-box"><span class="aud-meta-k">{lbl_hist}</span><span class="aud-meta-v" style="color:#15803D;">{len(audits_history)} {lbl_hist_u}</span></div>'
                f'  </div>'
                f'  <div class="aud-meta-scope">'
                f'    <span style="color:{c_sub};font-weight:600;">{lbl_sc}</span>'
                f'    <strong class="chk-ltr" dir="ltr" style="color:{c_strong};">{safe_scopes}</strong>'
                f'  </div>'
                f'</div>'
            )

            safe_card_path = resolve_safe_auditor_doc_path(auditor.get("personal_card_path", ""))
            if safe_card_path:
                with st.expander(t("معاينة البطاقة الشخصية المرفقة (Personal Card Scan)"), icon=":material/visibility:", expanded=False, on_change="rerun") as card_exp:
                    if card_exp.open:
                        _render_file_preview(safe_card_path, f"{t_fmt('البطاقة الشخصية', 'Personal Card')} — {auditor['full_name']}", f"{key_prefix}_card_{aud_id}")
            else:
                st.info(t("ℹ️ لم يتم إرفاق صورة أو ملف PDF للبطاقة الشخصية لهذا المراجع بعد."))

            if allow_manage and has_permission("manage_qualifications"):
                with st.expander(t("تعديل بيانات البطاقة الشخصية ورفع ملف البطاقة"), icon=":material/edit:", expanded=False):
                    fac_opts_aud = ["الكل"] + get_active_factories(conn, include_inactive=True)
                    cur_fac_aud = str(auditor.get("factory") or "الكل").strip() or "الكل"
                    if cur_fac_aud not in fac_opts_aud:
                        fac_opts_aud.append(cur_fac_aud)
                    ed_fac = st.selectbox(t("المصنع:"), fac_opts_aud, index=fac_opts_aud.index(cur_fac_aud), format_func=fmt_tr(), key=f"{key_prefix}_ed_fac_{aud_id}")
                    ed_code = st.text_input(t("الكود الوظيفي:"), value=str(auditor.get("emp_code") or ""), key=f"{key_prefix}_ed_code_{aud_id}")
                    ed_job = st.text_input(t("المسمى الوظيفي:"), value=str(auditor.get("job_title") or ""), key=f"{key_prefix}_ed_job_{aud_id}")
                    ed_dept = st.text_input(t("الإدارة التابع لها:"), value=str(auditor.get("auditor_dept") or ""), key=f"{key_prefix}_ed_dept_{aud_id}")
                    role_opts = ["رئيس الفريق", "نائب رئيس الفريق", "عضو"]
                    cur_r = str(auditor.get("team_role") or "عضو").strip()
                    if cur_r not in role_opts:
                        role_opts.append(cur_r)
                    ed_role = st.selectbox(t("الدور في فريق المراجعة:"), role_opts, index=role_opts.index(cur_r), format_func=fmt_tr(), key=f"{key_prefix}_ed_role_{aud_id}")
                    ed_deg = st.text_input(t("المؤهل الدراسي:"), value=str(auditor.get("qualification_degree") or ""), placeholder=t("مثال: بكالوريوس هندسة"), key=f"{key_prefix}_ed_deg_{aud_id}")
                    ed_app = st.text_input(t("تاريخ الاعتماد (YYYY-MM-DD):"), value=str(auditor.get("approval_date") or ""), placeholder="2024-01-15", key=f"{key_prefix}_ed_app_{aud_id}")
                    ed_scopes = st.text_input(t("المواصفات المصرح بالمراجعة عليها:"), value=str(auditor.get("audit_scopes") or "ISO 9001:2015 / ISO 19011"), key=f"{key_prefix}_ed_scopes_{aud_id}")
                    stat_opts = ["مؤهل", "تحت التدريب", "موقوف مؤقتاً"]
                    cur_st = str(auditor.get("qualification_status") or "مؤهل").strip()
                    if cur_st not in stat_opts:
                        stat_opts.append(cur_st)
                    ed_stat = st.selectbox(t("حالة التأهيل:"), stat_opts, index=stat_opts.index(cur_st), format_func=fmt_tr(), key=f"{key_prefix}_ed_stat_{aud_id}")
                    up_card = st.file_uploader(
                        t("رفع/تحديث ملف البطاقة الشخصية (PDF أو صورة):"),
                        type=["pdf", "png", "jpg", "jpeg", "webp"],
                        key=f"{key_prefix}_up_card_{aud_id}",
                    )
                    if st.button(t("حفظ بيانات البطاقة الشخصية"), icon=":material/save:", type="primary", width="stretch", key=f"{key_prefix}_save_card_{aud_id}"):
                        if not has_permission("manage_qualifications"):
                            st.error(t("⛔ غير مصرح لك بتعديل ملفات تأهيل المراجعين."))
                            st.stop()
                        ok_dt, app_norm = _parse_optional_date(ed_app)
                        if not ok_dt:
                            st.error(t("❌ صيغة تاريخ الاعتماد غير صحيحة. استخدم YYYY-MM-DD."))
                            st.stop()
                        new_card_path = str(auditor.get("personal_card_path") or "")
                        if up_card is not None:
                            try:
                                new_card_path = save_auditor_document(aud_id, up_card, doc_prefix="personal_card")
                            except ValueError as ve:
                                st.error(str(ve))
                                st.stop()
                        conn.execute(
                            """
                            UPDATE auditors_team
                            SET factory = ?, emp_code = ?, job_title = ?, auditor_dept = ?, team_role = ?,
                                qualification_degree = ?, approval_date = ?, audit_scopes = ?,
                                qualification_status = ?, personal_card_path = ?
                            WHERE id = ?
                            """,
                            (
                                ed_fac.strip(), ed_code.strip(), ed_job.strip(), ed_dept.strip(), ed_role.strip(),
                                ed_deg.strip(), app_norm, ed_scopes.strip(), ed_stat.strip(),
                                new_card_path, aud_id,
                            ),
                        )
                        conn.commit()
                        clear_db_cache()
                        log_system_event(
                            conn, u_name, u_fname, u_role,
                            action="UPDATE_AUDITOR_CARD",
                            target=f"auditors_team:{aud_id}",
                            details=f"تحديث البطاقة الشخصية للمراجع ({auditor['full_name']}) | مرفق البطاقة: {bool(new_card_path)}"
                        )
                        sys_logger.info(f"UPDATE_AUDITOR_CARD: aud_id={aud_id} by={u_name}")
                        st.success(t("✅ تم حفظ بيانات وبطاقة المراجع بنجاح."))
                        st.rerun()

            render_enterprise_divider()
            render_enterprise_section_heading(t_fmt(
                f"سجل المراجعات المنفذة ({len(audits_history)})",
                f"Executed Audits Log ({len(audits_history)})",
            ))
            if audits_history:
                hist_df = pd.DataFrame(audits_history[:8])
                hist_df["exec_date"] = hist_df.apply(lambda r: str(r.get("actual_date") or r.get("planned_date") or "—"), axis=1)
                hist_df["hist_status"] = hist_df.apply(
                    lambda r: t("✅ تم التنفيذ والإغلاق") if str(r.get("actual_date") or "").strip() else t("🗓 مجدول"),
                    axis=1,
                )
                render_enterprise_html_table(
                    hist_df,
                    [
                        {"key": "department", "label": t("الإدارة"), "kind": "strong"},
                        {"key": "audit_number", "label": t("رقم المراجعة"), "kind": "code", "align": "center"},
                        {"key": "exec_date", "label": t("التاريخ"), "kind": "date", "align": "center"},
                        {"key": "hist_status", "label": t("الحالة"), "kind": "status", "align": "center"},
                    ],
                    aria_label=t("سجل المراجعات المنفذة"),
                )
            else:
                st.caption(t("لا توجد مراجعات مسجلة باسم هذا المراجع حتى الآن."))

    # 2. سجل الشهادات والمعاينة الفورية + طباعة ملف التأهيل A4
    with col_certs:
        with st.container(border=True):
            render_enterprise_section_heading(t_fmt(
                f"الشهادات والمؤهلات المعتمدة ({len(certs)} شهادة)",
                f"Approved Certificates & Qualifications ({len(certs)})",
            ))

            if certs:
                certs_tbl_df = pd.DataFrame([
                    {
                        "id": c["id"],
                        "cert_title": c["cert_title"],
                        "issuer": c.get("issuer") or "—",
                        "issue_date": c.get("issue_date") or "—",
                        "validity": _cert_validity_badge(c.get("expiry_date", ""))[0],
                    }
                    for c in certs
                ])
                render_enterprise_html_table(
                    certs_tbl_df,
                    [
                        {"key": "id", "label": t("م"), "kind": "index", "align": "center"},
                        {"key": "cert_title", "label": t("اسم الشهادة"), "kind": "strong"},
                        {"key": "issuer", "label": t("الجهة المانحة"), "kind": "text"},
                        {"key": "issue_date", "label": t("تاريخ الإصدار"), "kind": "date", "align": "center"},
                        {"key": "validity", "label": t("الصلاحية"), "kind": "status", "align": "center"},
                    ],
                    aria_label=t("جدول الشهادات والمؤهلات المعتمدة"),
                )

                cert_labels = {}
                for c in certs:
                    val_txt, _ = _cert_validity_badge(c.get("expiry_date", ""))
                    lbl = f"[{c['id']}] {c['cert_title']} — {c.get('issuer') or t_fmt('جهة غير محددة', 'Unspecified Issuer')} ({val_txt})"
                    cert_labels[lbl] = c

                sel_cert_lbl = st.selectbox(
                    t("اختر شهادة لمعاينتها مباشرة:"),
                    list(cert_labels.keys()),
                    key=f"{key_prefix}_sel_cert_{aud_id}",
                )
                sel_cert = cert_labels[sel_cert_lbl]
                val_txt, val_color = _cert_validity_badge(sel_cert.get("expiry_date", ""))
                safe_ctitle = html.escape(str(sel_cert["cert_title"]), quote=True)
                safe_ciss = html.escape(str(sel_cert.get("issuer") or "-"), quote=True)
                safe_cidt = html.escape(str(format_date_ar(sel_cert.get("issue_date") or "") or "-"), quote=True)
                safe_cedt = html.escape(str(format_date_ar(sel_cert.get("expiry_date") or "") or t_fmt("سارية / غير محددة", "Valid / No Expiry")), quote=True)

                lbl_iss_by = t_fmt("الجهة المانحة:", "Issuer:")
                lbl_iss_dt = t_fmt("الإصدار:", "Issued:")
                lbl_exp_dt = t_fmt("الانتهاء:", "Expiry:")
                st.html(
                    f'<div style="background:{c_bg}; border:1px solid {c_bd}; border-radius:8px; padding:10px 14px; margin-bottom:10px;">'
                    f'  <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px;">'
                    f'    <strong style="color:{c_strong}; font-size:13.5px;">{safe_ctitle}</strong>'
                    f'    <span style="color:{val_color}; font-size:12px; font-weight:700;">{html.escape(val_txt, quote=True)}</span>'
                    f'  </div>'
                    f'  <div style="font-size:12px; color:{c_sub}; margin-top:4px;">{lbl_iss_by} <strong style="color:{c_txt};">{safe_ciss}</strong> | {lbl_iss_dt} <span class="chk-ltr" dir="ltr">{safe_cidt}</span> | {lbl_exp_dt} <span class="chk-ltr" dir="ltr">{safe_cedt}</span></div>'
                    f'</div>'
                )

                safe_cert_path = resolve_safe_auditor_doc_path(sel_cert.get("file_path", ""))
                _render_file_preview(safe_cert_path, sel_cert["cert_title"], f"{key_prefix}_cert_{sel_cert['id']}")

                if allow_manage and has_permission("manage_qualifications"):
                    if st.button(
                        t_fmt(f"حذف الشهادة المحددة ({sel_cert['cert_title']})", f"Delete Selected Certificate ({sel_cert['cert_title']})"),
                        icon=":material/delete:",
                        width="stretch",
                        key=f"{key_prefix}_del_cert_{sel_cert['id']}",
                    ):
                        if not has_permission("manage_qualifications"):
                            st.error(t("⛔ غير مصرح لك بحذف الشهادات."))
                            st.stop()
                        conn.execute("DELETE FROM auditor_certificates WHERE id = ?", (int(sel_cert["id"]),))
                        conn.commit()
                        if safe_cert_path and os.path.isfile(safe_cert_path):
                            try:
                                os.remove(safe_cert_path)
                            except Exception:
                                pass
                        clear_db_cache()
                        log_system_event(
                            conn, u_name, u_fname, u_role,
                            action="DELETE_AUDITOR_CERT",
                            target=f"auditor_certificates:{sel_cert['id']}",
                            details=f"حذف شهادة ({sel_cert['cert_title']}) للمراجع ({auditor['full_name']})"
                        )
                        sys_logger.info(f"DELETE_AUDITOR_CERT: cert_id={sel_cert['id']} aud_id={aud_id} by={u_name}")
                        st.success(t("✅ تم حذف الشهادة."))
                        st.rerun()
            else:
                st.info(t("ℹ️ لا توجد شهادات مرفوعة لهذا المراجع بعد. يمكنك رفع الشهادات (PDF أو صور) من القسم أدناه."))

            if allow_manage and has_permission("manage_qualifications"):
                with st.expander(t("رفع وإضافة شهادة جديدة للمراجع"), icon=":material/upload_file:", expanded=(not certs)):
                    with st.form(f"{key_prefix}_add_cert_form_{aud_id}", clear_on_submit=True, border=False):
                        c_title_in = st.text_input(t("اسم الشهادة / الدورة التدريبية:"), placeholder=t("مثال: ISO 19011 Internal Auditor"))
                        c_f1, c_f2, c_f3 = st.columns(3)
                        with c_f1:
                            c_issuer_in = st.text_input(t("الجهة المانحة:"), placeholder=t("مثال: TÜV / SGS / BSI"))
                        with c_f2:
                            c_issue_in = st.text_input(t("تاريخ الإصدار:"), placeholder="YYYY-MM-DD")
                        with c_f3:
                            c_exp_in = st.text_input(t("تاريخ الانتهاء (اختياري):"), placeholder="YYYY-MM-DD")
                        c_file_in = st.file_uploader(
                            t("ملف الشهادة (PDF أو صورة):"),
                            type=["pdf", "png", "jpg", "jpeg", "webp"],
                        )
                        if st.form_submit_button(t("حفظ وإرفاق الشهادة"), icon=":material/save:", type="primary", width="stretch"):
                            if not has_permission("manage_qualifications"):
                                st.error(t("⛔ غير مصرح لك بإضافة شهادات."))
                            elif not c_title_in.strip():
                                st.error(t("❌ يرجى إدخال اسم الشهادة."))
                            elif c_file_in is None:
                                st.error(t("❌ يرجى اختيار ملف الشهادة (PDF أو صورة)."))
                            else:
                                ok1, iss_norm = _parse_optional_date(c_issue_in)
                                ok2, exp_norm = _parse_optional_date(c_exp_in)
                                if not ok1 or not ok2:
                                    st.error(t("❌ صيغة التاريخ غير صحيحة. استخدم YYYY-MM-DD."))
                                else:
                                    try:
                                        rel_saved = save_auditor_document(aud_id, c_file_in, doc_prefix="cert")
                                        now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                                        conn.execute(
                                            """
                                            INSERT INTO auditor_certificates (
                                                auditor_id, cert_title, issuer, issue_date, expiry_date, file_path, uploaded_at, uploaded_by
                                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                                            """,
                                            (
                                                aud_id, c_title_in.strip(), c_issuer_in.strip(),
                                                iss_norm, exp_norm, rel_saved, now_ts, u_name,
                                            ),
                                        )
                                        conn.commit()
                                        clear_db_cache()
                                        log_system_event(
                                            conn, u_name, u_fname, u_role,
                                            action="ADD_AUDITOR_CERT",
                                            target=f"auditors_team:{aud_id}",
                                            details=f"إضافة شهادة ({c_title_in.strip()}) للمراجع ({auditor['full_name']})"
                                        )
                                        sys_logger.info(f"ADD_AUDITOR_CERT: aud_id={aud_id} title={c_title_in.strip()} by={u_name}")
                                        st.success(t_fmt(f"✅ تم حفظ شهادة ({c_title_in.strip()}) بنجاح.", f"✅ Certificate ({c_title_in.strip()}) saved."))
                                        st.rerun()
                                    except ValueError as ve:
                                        st.error(str(ve))

            render_enterprise_divider()
            dossier_html = render_auditor_dossier_html(auditor, certs, audits_history)
            if st.download_button(
                t("تحميل ملف تأهيل المراجع جاهز للطباعة (A4 HTML)"),
                icon=":material/print:",
                data=dossier_html.encode("utf-8"),
                file_name=f"Auditor_Qualification_{auditor.get('emp_code') or aud_id}.html",
                mime="text/html",
                width="stretch",
                key=f"{key_prefix}_dl_dossier_{aud_id}",
            ):
                log_system_event(
                    conn, u_name, u_fname, u_role,
                    action="EXPORT_AUDITOR_DOSSIER",
                    target=f"auditors_team:{aud_id}",
                    details=f"تصدير ملف تأهيل المراجع ({auditor['full_name']}) بصيغة A4"
                )


def render_tab_qualifications(conn):
    """تبويب ملفات تأهيل المراجعين الداخليين (Personal Card & Certificates Vault)."""
    if not has_permission("view_qualifications"):
        st.error(t("⛔ غير مصرح لك بعرض ملفات تأهيل المراجعين."))
        return

    can_manage = has_permission("manage_qualifications")
    curr_u = get_current_user() or {}
    u_name = curr_u.get("username", "unknown")
    u_fname = curr_u.get("full_name", "غير معروف")
    u_role = str(curr_u.get("role", "auditor")).lower().strip()

    render_page_header(
        t("ملفات تأهيل المراجعين الداخليين (Personal Card & Certificates)"),
        t("عرض فوري للبطاقات الشخصية والشهادات المعتمدة للمراجعين أمام المراجع الخارجي — محفوظة بالكامل داخل النظام"),
        badge_text="ISO 19011 Clause 7.2",
    )

    all_auds = [dict(r) for r in conn.execute("SELECT * FROM auditors_team ORDER BY id ASC").fetchall()]
    real_auds = [
        a for a in all_auds
        if clean_text(a.get("emp_code")) or clean_text(a.get("job_title")) or clean_text(a.get("auditor_dept"))
    ]
    aud_list = real_auds if real_auds else all_auds

    certs_all = [dict(r) for r in conn.execute("SELECT * FROM auditor_certificates").fetchall()]
    with_card = sum(1 for a in aud_list if resolve_safe_auditor_doc_path(a.get("personal_card_path", "")))
    expired_certs = sum(1 for c in certs_all if _cert_validity_badge(c.get("expiry_date", ""))[1] == "#EF4444")

    render_kpi_strip([
        {"label": t("إجمالي المراجعين المسجلين"), "value": len(aud_list), "sub": t("ضمن فريق المراجعة")},
        {"label": t("بطاقات شخصية مرفوعة"), "value": f"{with_card} / {len(aud_list)}", "value_color": "#183B63", "sub": t("مستندات البطاقة الشخصية")},
        {"label": t("إجمالي الشهادات المرفوعة"), "value": len(certs_all), "value_color": "#15803D", "sub": t("شهادات معتمدة")},
        {"label": t("شهادات منتهية الصلاحية"), "value": expired_certs, "value_color": "#B91C1C" if expired_certs > 0 else "#15803D", "sub": t("تحتاج تجديد") if expired_certs > 0 else t("لا توجد شهادات منتهية")},
    ])

    if can_manage:
        with st.expander(t("إضافة مراجع داخلي جديد إلى الفريق"), icon=":material/person_add:", expanded=False):
            with st.form("add_new_auditor_form", clear_on_submit=True, border=False):
                render_enterprise_section_heading(t("بيانات المراجع الجديد"))
                na1, na2, na3 = st.columns(3)
                with na1:
                    new_name = st.text_input(t("الاسم الكامل:"))
                    new_dept = st.text_input(t("الإدارة التابع لها:"), value="توكيد الجودة")
                with na2:
                    new_code = st.text_input(t("الكود الوظيفي:"))
                    new_role = st.selectbox(t("الدور في الفريق:"), ["عضو", "نائب رئيس الفريق", "رئيس الفريق"], format_func=fmt_tr())
                with na3:
                    new_job = st.text_input(t("المسمى الوظيفي:"))
                    new_deg = st.text_input(t("المؤهل الدراسي:"))
                new_fac_opts = ["الكل"] + get_active_factories(conn)
                new_aud_fac = st.selectbox(t("المصنع المخصص (أو الكل):"), new_fac_opts, format_func=fmt_tr(), key="add_aud_factory_sel")
                if st.form_submit_button(t("إضافة المراجع"), icon=":material/person_add:", type="primary", width="stretch"):
                    if not has_permission("manage_qualifications"):
                        st.error(t("⛔ غير مصرح لك بإضافة مراجعين."))
                    elif not clean_text(new_name):
                        st.error(t("❌ يرجى إدخال اسم المراجع."))
                    else:
                        conn.execute(
                            """
                            INSERT INTO auditors_team (
                                factory, full_name, emp_code, job_title, auditor_dept, team_role, qualification_degree, qualification_status
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'مؤهل')
                            """,
                            (
                                new_aud_fac.strip(), clean_text(new_name), new_code.strip(), new_job.strip(),
                                new_dept.strip(), new_role.strip(), new_deg.strip(),
                            ),
                        )
                        conn.commit()
                        clear_db_cache()
                        log_system_event(
                            conn, u_name, u_fname, u_role,
                            action="ADD_AUDITOR_PROFILE",
                            target="auditors_team",
                            details=f"إضافة مراجع جديد ({clean_text(new_name)})"
                        )
                        st.success(t_fmt(f"✅ تمت إضافة المراجع ({clean_text(new_name)}) بنجاح.", f"✅ Auditor ({clean_text(new_name)}) added successfully."))
                        st.rerun()

    if not aud_list:
        st.warning(t("⚠️ لا يوجد مراجعون مسجلون في جدول `auditors_team`."))
        return

    aud_options = {
        f"{a['full_name']} — {t_fmt('كود', 'Code')}: {a.get('emp_code') or '-'} ({a.get('auditor_dept') or '-'})": a
        for a in aud_list
    }
    sel_lbl = st.selectbox(t("اختر المراجع الداخلي لاستعراض بطاقته وشهاداته:"), list(aud_options.keys()), key="qual_sel_auditor")
    render_single_auditor_dossier(conn, aud_options[sel_lbl], allow_manage=can_manage, key_prefix="qual_tab")
