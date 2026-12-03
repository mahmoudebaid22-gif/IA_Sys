import os
import html
from pathlib import Path
from datetime import datetime, date
import pandas as pd
import streamlit as st
from database import (
    AUDITOR_DOCS_DIR,
    clear_db_cache,
    log_system_event,
    save_auditor_document,
    resolve_safe_auditor_doc_path,
)
from auth import get_current_user, has_permission
from logger_setup import sys_logger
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
        return "✅ معتمدة (سارية)", "#10B981"
    ok, iso_s = _parse_optional_date(s)
    if not ok:
        return "📌 معتمدة", "#3B82F6"
    try:
        exp_dt = datetime.strptime(iso_s, "%Y-%m-%d").date()
        days_left = (exp_dt - date.today()).days
        if days_left < 0:
            return "❌ منتهية الصلاحية", "#EF4444"
        if days_left <= 45:
            return f"⚠️ تنتهي خلال {days_left} يوم", "#F59E0B"
        return "✅ سارية", "#10B981"
    except Exception:
        return "✅ معتمدة", "#10B981"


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
        st.warning("⚠️ الملف غير مرفوع أو غير موجود على القرص.")
        return

    ext = os.path.splitext(safe_path)[1].lower()
    fname = os.path.basename(safe_path)

    with open(safe_path, "rb") as f:
        file_bytes = f.read()

    c_info, c_dl = st.columns([2.2, 1])
    with c_info:
        st.caption(f"📄 المستند: **{doc_label}** (`{fname}`)")
    with c_dl:
        mime_t = "application/pdf" if ext == ".pdf" else "application/octet-stream"
        st.download_button(
            "📥 تحميل الملف",
            data=file_bytes,
            file_name=fname,
            mime=mime_t,
            width="stretch",
            key=f"dl_{key_suffix}",
        )

    if ext == ".pdf":
        st.iframe(Path(safe_path), height=520, alt=f"معاينة {doc_label}")
    else:
        st.image(safe_path, caption=doc_label, width="stretch")


def render_single_auditor_dossier(conn, auditor: dict, allow_manage: bool = False, key_prefix: str = "qual"):
    """عرض البطاقة الشخصية والشهادات المرفقة لمرجع واحد (قابل لإعادة الاستخدام في التبويبات)."""
    if not auditor or auditor.get("id") is None:
        st.info("ℹ️ لم يتم العثور على سجل لهذا المراجع في جدول `auditors_team`.")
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

    # 1. البطاقة الشخصية (Personal Card)
    with col_card:
        with st.container(border=True):
            safe_name = html.escape(str(auditor.get("full_name") or ""), quote=True)
            safe_job = html.escape(str(auditor.get("job_title") or "مراجع داخلي"), quote=True)
            safe_code = html.escape(str(auditor.get("emp_code") or "-"), quote=True)
            safe_dept = html.escape(str(auditor.get("auditor_dept") or "-"), quote=True)
            safe_role = html.escape(str(auditor.get("team_role") or "عضو"), quote=True)
            safe_deg = html.escape(str(auditor.get("qualification_degree") or "غير محدد"), quote=True)
            safe_app = html.escape(str(format_date_ar(auditor.get("approval_date") or "") or "غير محدد"), quote=True)
            safe_stat = html.escape(str(auditor.get("qualification_status") or "مؤهل"), quote=True)
            safe_scopes = html.escape(str(auditor.get("audit_scopes") or "ISO 9001:2015 / ISO 19011"), quote=True)

            st.markdown(f"""<div style="background: rgba(15, 23, 42, 0.9); border: 1px solid #334155; border-top: 4px solid #10B981; border-radius: 12px; padding: 16px; margin-bottom: 12px;">
<div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
<span style="font-size:12px; font-weight:800; color:#34D399;">🪪 PERSONAL CARD • بطاقة المراجع</span>
<span style="background:rgba(16,185,129,0.16); color:#6EE7B7; border:1px solid rgba(16,185,129,0.4); font-size:11.5px; font-weight:800; padding:2px 10px; border-radius:99px;">{safe_stat}</span>
</div>
<div style="font-size:18px; font-weight:900; color:#FFFFFF;">{safe_name}</div>
<div style="font-size:12.5px; color:#94A3B8; margin-top:2px;">{safe_job}</div>
<div style="display:grid; grid-template-columns:1fr 1fr; gap:8px; margin-top:12px; padding-top:10px; border-top:1px solid #1E293B; font-size:12.5px;">
<div><span style="color:#94A3B8;">الكود الوظيفي:</span> <strong style="color:#F8FAFC;">{safe_code}</strong></div>
<div><span style="color:#94A3B8;">الدور بالفريق:</span> <strong style="color:#60A5FA;">{safe_role}</strong></div>
<div><span style="color:#94A3B8;">الإدارة:</span> <strong style="color:#F8FAFC;">{safe_dept}</strong></div>
<div><span style="color:#94A3B8;">تاريخ الاعتماد:</span> <strong style="color:#F8FAFC;">{safe_app}</strong></div>
<div><span style="color:#94A3B8;">المؤهل الدراسي:</span> <strong style="color:#F8FAFC;">{safe_deg}</strong></div>
<div><span style="color:#94A3B8;">المراجعات المنفذة:</span> <strong style="color:#34D399;">{len(audits_history)} مراجعة</strong></div>
</div>
<div style="margin-top:10px; padding-top:8px; border-top:1px solid #1E293B; font-size:12px;">
<span style="color:#94A3B8;">نطاق المواصفات:</span> <strong style="color:#E2E8F0;">{safe_scopes}</strong>
</div>
</div>""", unsafe_allow_html=True)

            safe_card_path = resolve_safe_auditor_doc_path(auditor.get("personal_card_path", ""))
            if safe_card_path:
                with st.expander("👁️ معاينة البطاقة الشخصية المرفقة (Personal Card Scan)", expanded=False, on_change="rerun") as card_exp:
                    if card_exp.open:
                        _render_file_preview(safe_card_path, f"البطاقة الشخصية — {auditor['full_name']}", f"{key_prefix}_card_{aud_id}")
            else:
                st.info("ℹ️ لم يتم إرفاق صورة أو ملف PDF للبطاقة الشخصية لهذا المراجع بعد.")

            if allow_manage and has_permission("manage_qualifications"):
                with st.expander("✏️ تعديل بيانات البطاقة الشخصية ورفع ملف البطاقة", expanded=False):
                    ed_code = st.text_input("الكود الوظيفي:", value=str(auditor.get("emp_code") or ""), key=f"{key_prefix}_ed_code_{aud_id}")
                    ed_job = st.text_input("المسمى الوظيفي:", value=str(auditor.get("job_title") or ""), key=f"{key_prefix}_ed_job_{aud_id}")
                    ed_dept = st.text_input("الإدارة التابع لها:", value=str(auditor.get("auditor_dept") or ""), key=f"{key_prefix}_ed_dept_{aud_id}")
                    role_opts = ["رئيس الفريق", "نائب رئيس الفريق", "عضو"]
                    cur_r = str(auditor.get("team_role") or "عضو").strip()
                    if cur_r not in role_opts:
                        role_opts.append(cur_r)
                    ed_role = st.selectbox("الدور في فريق المراجعة:", role_opts, index=role_opts.index(cur_r), key=f"{key_prefix}_ed_role_{aud_id}")
                    ed_deg = st.text_input("المؤهل الدراسي:", value=str(auditor.get("qualification_degree") or ""), placeholder="مثال: بكالوريوس هندسة", key=f"{key_prefix}_ed_deg_{aud_id}")
                    ed_app = st.text_input("تاريخ الاعتماد (YYYY-MM-DD):", value=str(auditor.get("approval_date") or ""), placeholder="2024-01-15", key=f"{key_prefix}_ed_app_{aud_id}")
                    ed_scopes = st.text_input("المواصفات المصرح بالمراجعة عليها:", value=str(auditor.get("audit_scopes") or "ISO 9001:2015 / ISO 19011"), key=f"{key_prefix}_ed_scopes_{aud_id}")
                    stat_opts = ["مؤهل", "تحت التدريب", "موقوف مؤقتاً"]
                    cur_st = str(auditor.get("qualification_status") or "مؤهل").strip()
                    if cur_st not in stat_opts:
                        stat_opts.append(cur_st)
                    ed_stat = st.selectbox("حالة التأهيل:", stat_opts, index=stat_opts.index(cur_st), key=f"{key_prefix}_ed_stat_{aud_id}")
                    up_card = st.file_uploader(
                        "🪪 رفع/تحديث ملف البطاقة الشخصية (PDF أو صورة):",
                        type=["pdf", "png", "jpg", "jpeg", "webp"],
                        key=f"{key_prefix}_up_card_{aud_id}",
                    )
                    if st.button("💾 حفظ بيانات البطاقة الشخصية", type="primary", width="stretch", key=f"{key_prefix}_save_card_{aud_id}"):
                        if not has_permission("manage_qualifications"):
                            st.error("⛔ غير مصرح لك بتعديل ملفات تأهيل المراجعين.")
                            st.stop()
                        ok_dt, app_norm = _parse_optional_date(ed_app)
                        if not ok_dt:
                            st.error("❌ صيغة تاريخ الاعتماد غير صحيحة. استخدم YYYY-MM-DD.")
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
                            SET emp_code = ?, job_title = ?, auditor_dept = ?, team_role = ?,
                                qualification_degree = ?, approval_date = ?, audit_scopes = ?,
                                qualification_status = ?, personal_card_path = ?
                            WHERE id = ?
                            """,
                            (
                                ed_code.strip(), ed_job.strip(), ed_dept.strip(), ed_role.strip(),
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
                        st.success("✅ تم حفظ بيانات وبطاقة المراجع بنجاح.")
                        st.rerun()

    # 2. سجل الشهادات والمعاينة الفورية + طباعة ملف التأهيل A4
    with col_certs:
        with st.container(border=True):
            st.markdown(f'<div style="font-size:15px; font-weight:800; color:#FFFFFF; margin-bottom:10px;">📜 الشهادات والمؤهلات المعتمدة ({len(certs)} شهادة)</div>', unsafe_allow_html=True)

            if certs:
                cert_labels = {}
                for c in certs:
                    val_txt, _ = _cert_validity_badge(c.get("expiry_date", ""))
                    lbl = f"[{c['id']}] {c['cert_title']} — {c.get('issuer') or 'جهة غير محددة'} ({val_txt})"
                    cert_labels[lbl] = c

                sel_cert_lbl = st.selectbox(
                    "اختر شهادة لمعاينتها مباشرة:",
                    list(cert_labels.keys()),
                    key=f"{key_prefix}_sel_cert_{aud_id}",
                )
                sel_cert = cert_labels[sel_cert_lbl]
                val_txt, val_color = _cert_validity_badge(sel_cert.get("expiry_date", ""))
                safe_ctitle = html.escape(str(sel_cert["cert_title"]), quote=True)
                safe_ciss = html.escape(str(sel_cert.get("issuer") or "-"), quote=True)
                safe_cidt = html.escape(str(format_date_ar(sel_cert.get("issue_date") or "") or "-"), quote=True)
                safe_cedt = html.escape(str(format_date_ar(sel_cert.get("expiry_date") or "") or "سارية / غير محددة"), quote=True)

                st.markdown(f"""<div style="background:#0F172A; border:1px solid #334155; border-radius:10px; padding:10px 14px; margin-bottom:10px;">
<div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px;">
<strong style="color:#FFFFFF; font-size:13.5px;">{safe_ctitle}</strong>
<span style="color:{val_color}; font-size:12px; font-weight:800;">{html.escape(val_txt, quote=True)}</span>
</div>
<div style="font-size:12px; color:#94A3B8; margin-top:4px;">الجهة المانحة: <strong style="color:#E2E8F0;">{safe_ciss}</strong> | الإصدار: {safe_cidt} | الانتهاء: {safe_cedt}</div>
</div>""", unsafe_allow_html=True)

                safe_cert_path = resolve_safe_auditor_doc_path(sel_cert.get("file_path", ""))
                _render_file_preview(safe_cert_path, sel_cert["cert_title"], f"{key_prefix}_cert_{sel_cert['id']}")

                if allow_manage and has_permission("manage_qualifications"):
                    if st.button(f"🗑️ حذف الشهادة المحددة ({sel_cert['cert_title']})", width="stretch", key=f"{key_prefix}_del_cert_{sel_cert['id']}"):
                        if not has_permission("manage_qualifications"):
                            st.error("⛔ غير مصرح لك بحذف الشهادات.")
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
                        st.success("✅ تم حذف الشهادة.")
                        st.rerun()
            else:
                st.info("ℹ️ لا توجد شهادات مرفوعة لهذا المراجع بعد. يمكنك رفع الشهادات (PDF أو صور) من القسم أدناه.")

            if allow_manage and has_permission("manage_qualifications"):
                with st.expander("➕ رفع وإضافة شهادة جديدة للمراجع", expanded=(not certs)):
                    with st.form(f"{key_prefix}_add_cert_form_{aud_id}", clear_on_submit=True):
                        c_title_in = st.text_input("اسم الشهادة / الدورة التدريبية:", placeholder="مثال: ISO 19011 Internal Auditor")
                        c_f1, c_f2, c_f3 = st.columns(3)
                        with c_f1:
                            c_issuer_in = st.text_input("الجهة المانحة:", placeholder="مثال: TÜV / SGS / BSI")
                        with c_f2:
                            c_issue_in = st.text_input("تاريخ الإصدار:", placeholder="YYYY-MM-DD")
                        with c_f3:
                            c_exp_in = st.text_input("تاريخ الانتهاء (اختياري):", placeholder="YYYY-MM-DD")
                        c_file_in = st.file_uploader(
                            "📎 ملف الشهادة (PDF أو صورة):",
                            type=["pdf", "png", "jpg", "jpeg", "webp"],
                        )
                        if st.form_submit_button("💾 حفظ وإرفاق الشهادة", type="primary", width="stretch"):
                            if not has_permission("manage_qualifications"):
                                st.error("⛔ غير مصرح لك بإضافة شهادات.")
                            elif not c_title_in.strip():
                                st.error("❌ يرجى إدخال اسم الشهادة.")
                            elif c_file_in is None:
                                st.error("❌ يرجى اختيار ملف الشهادة (PDF أو صورة).")
                            else:
                                ok1, iss_norm = _parse_optional_date(c_issue_in)
                                ok2, exp_norm = _parse_optional_date(c_exp_in)
                                if not ok1 or not ok2:
                                    st.error("❌ صيغة التاريخ غير صحيحة. استخدم YYYY-MM-DD.")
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
                                        st.success(f"✅ تم حفظ شهادة ({c_title_in.strip()}) بنجاح.")
                                        st.rerun()
                                    except ValueError as ve:
                                        st.error(str(ve))

            st.divider()
            dossier_html = render_auditor_dossier_html(auditor, certs, audits_history)
            if st.download_button(
                "🖨️ تحميل ملف تأهيل المراجع جاهز للطباعة (A4 HTML)",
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
        st.error("⛔ غير مصرح لك بعرض ملفات تأهيل المراجعين.")
        return

    can_manage = has_permission("manage_qualifications")
    curr_u = get_current_user() or {}
    u_name = curr_u.get("username", "unknown")
    u_fname = curr_u.get("full_name", "غير معروف")
    u_role = str(curr_u.get("role", "auditor")).lower().strip()

    st.markdown("""<div style="background: rgba(15, 23, 42, 0.85); border: 1px solid #334155; border-right: 4px solid #10B981; border-radius: 12px; padding: 14px 20px; margin-bottom: 16px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px;">
<div>
<div style="font-size: 18px; font-weight: 800; color: #FFFFFF;">🪪 ملفات تأهيل المراجعين الداخليين (Personal Card &amp; Certificates)</div>
<div style="font-size: 13px; color: #94A3B8; margin-top: 2px;">عرض فوري للبطاقات الشخصية والشهادات المعتمدة للمراجعين أمام المراجع الخارجي — محفوظة بالكامل داخل النظام</div>
</div>
<div style="background: rgba(16, 185, 129, 0.14); border: 1px solid rgba(16, 185, 129, 0.4); color: #34D399; padding: 6px 14px; border-radius: 8px; font-size: 12.5px; font-weight: 700;">ISO 19011 Clause 7.2</div>
</div>""", unsafe_allow_html=True)

    all_auds = [dict(r) for r in conn.execute("SELECT * FROM auditors_team ORDER BY id ASC").fetchall()]
    real_auds = [
        a for a in all_auds
        if clean_text(a.get("emp_code")) or clean_text(a.get("job_title")) or clean_text(a.get("auditor_dept"))
    ]
    aud_list = real_auds if real_auds else all_auds

    certs_all = [dict(r) for r in conn.execute("SELECT * FROM auditor_certificates").fetchall()]
    with_card = sum(1 for a in aud_list if resolve_safe_auditor_doc_path(a.get("personal_card_path", "")))
    expired_certs = sum(1 for c in certs_all if "منتهية" in _cert_validity_badge(c.get("expiry_date", ""))[0])

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("إجمالي المراجعين المسجلين", len(aud_list))
    k2.metric("بطاقات شخصية مرفوعة", f"{with_card} / {len(aud_list)}")
    k3.metric("إجمالي الشهادات المرفوعة", len(certs_all))
    k4.metric("شهادات منتهية الصلاحية", expired_certs)

    if can_manage:
        with st.expander("➕ إضافة مراجع داخلي جديد إلى الفريق", expanded=False):
            with st.form("add_new_auditor_form", clear_on_submit=True):
                na1, na2, na3 = st.columns(3)
                with na1:
                    new_name = st.text_input("الاسم الكامل:")
                    new_dept = st.text_input("الإدارة التابع لها:", value="توكيد الجودة")
                with na2:
                    new_code = st.text_input("الكود الوظيفي:")
                    new_role = st.selectbox("الدور في الفريق:", ["عضو", "نائب رئيس الفريق", "رئيس الفريق"])
                with na3:
                    new_job = st.text_input("المسمى الوظيفي:")
                    new_deg = st.text_input("المؤهل الدراسي:")
                if st.form_submit_button("➕ إضافة المراجع", type="primary", width="stretch"):
                    if not has_permission("manage_qualifications"):
                        st.error("⛔ غير مصرح لك بإضافة مراجعين.")
                    elif not clean_text(new_name):
                        st.error("❌ يرجى إدخال اسم المراجع.")
                    else:
                        conn.execute(
                            """
                            INSERT INTO auditors_team (
                                factory, full_name, emp_code, job_title, auditor_dept, team_role, qualification_degree, qualification_status
                            ) VALUES ('فيرست ورق', ?, ?, ?, ?, ?, ?, 'مؤهل')
                            """,
                            (
                                clean_text(new_name), new_code.strip(), new_job.strip(),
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
                        st.success(f"✅ تمت إضافة المراجع ({clean_text(new_name)}) بنجاح.")
                        st.rerun()

    if not aud_list:
        st.warning("⚠️ لا يوجد مراجعون مسجلون في جدول `auditors_team`.")
        return

    aud_options = {
        f"{a['full_name']} — كود: {a.get('emp_code') or '-'} ({a.get('auditor_dept') or '-'})": a
        for a in aud_list
    }
    sel_lbl = st.selectbox("اختر المراجع الداخلي لاستعراض بطاقته وشهاداته:", list(aud_options.keys()), key="qual_sel_auditor")
    render_single_auditor_dossier(conn, aud_options[sel_lbl], allow_manage=can_manage, key_prefix="qual_tab")
