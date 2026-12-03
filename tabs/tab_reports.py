import streamlit as st
import pandas as pd
from datetime import datetime
from auth import get_current_user, get_user_scope, has_permission
from database import log_system_event
from logger_setup import sys_logger
from utils import clean_text, get_network_path
from management_review_pack import (
    build_management_review_data,
    generate_mrm_excel_bytes,
    generate_mrm_html_report,
)
from print_templates import (
    render_schedule_matrix_html,
    render_form_f02_html,
    render_form_f03_html,
    render_form_f04_html,
    render_auditor_dossier_html,
)
from tabs.tab_qualifications import fetch_auditor_history


def _fetch_docs_for_header(conn, header: dict) -> list:
    fac = str(header.get("factory") or "").strip()
    dept = str(header.get("department") or "").strip()
    if not dept:
        return []
    rows = conn.execute(
        """
        SELECT doc_code, doc_title, issue_no, rev_no
        FROM dept_documents
        WHERE LOWER(TRIM(COALESCE(department, ''))) = LOWER(TRIM(?))
          AND (
              TRIM(COALESCE(factory, '')) = ''
              OR LOWER(TRIM(COALESCE(factory, ''))) = 'الكل'
              OR LOWER(TRIM(COALESCE(factory, ''))) = LOWER(TRIM(?))
          )
        ORDER BY id
        """,
        (dept, fac),
    ).fetchall()
    return [dict(r) for r in rows]


def _fetch_archive_for_header(conn, header: dict) -> list:
    uk = str(header.get("unique_key") or "").strip()
    anum = str(header.get("audit_number") or "").strip()
    dept = str(header.get("department") or "").strip()
    fac = str(header.get("factory") or "").strip()

    rows = []
    if uk:
        rows = conn.execute(
            "SELECT * FROM audit_archive WHERE TRIM(COALESCE(unique_key, '')) = ? ORDER BY id",
            (uk,),
        ).fetchall()

    if not rows and anum and dept:
        rows = conn.execute(
            """
            SELECT * FROM audit_archive
            WHERE TRIM(COALESCE(audit_number, '')) = ?
              AND LOWER(TRIM(COALESCE(department, ''))) = LOWER(TRIM(?))
              AND (
                  TRIM(COALESCE(factory_name, '')) = ''
                  OR LOWER(TRIM(COALESCE(factory_name, ''))) = LOWER(TRIM(?))
              )
            ORDER BY id
            """,
            (anum, dept, fac),
        ).fetchall()

    return [dict(r) for r in rows]


def _matches_report_scope(row_fac: str, row_dept: str, scope: dict) -> bool:
    if not scope.get("is_restricted"):
        return True
    s_fac = clean_text(scope.get("factory") or "").lower()
    s_dept = clean_text(scope.get("department") or "").lower()
    if not s_dept:
        return False
    r_fac = clean_text(row_fac or "").lower()
    r_dept = clean_text(row_dept or "").lower()
    fac_ok = (not s_fac) or (s_fac in ("الكل", "all")) or (r_fac == s_fac)
    return fac_ok and (r_dept == s_dept)


def render_tab_reports(conn):
    """تبويب النماذج الرسمية والتقارير القابلة للطباعة (IMP-IA-F01 / F02 / F03 / F04)"""
    if not has_permission("view_dashboard"):
        st.error("⛔ غير مصرح لك بعرض النماذج والتقارير الرسمية.")
        return

    curr_u = get_current_user() or {}
    u_name = curr_u.get("username", "unknown")
    u_fname = curr_u.get("full_name", "غير معروف")
    u_role = str(curr_u.get("role", "unknown")).lower().strip()

    st.markdown(
        '<div class="section-header">🖨️ النماذج الرسمية المعتمدة والتقارير القابلة للطباعة (A4 Print Center)</div>',
        unsafe_allow_html=True,
    )

    user_scope = get_user_scope()
    is_restricted = bool(user_scope.get("is_restricted"))
    scope_fac = clean_text(user_scope.get("factory") or "")
    scope_dept = clean_text(user_scope.get("department") or "")

    if is_restricted:
        if not scope_dept:
            st.warning("⚠️ حسابك مقيد كجهة مراجع عليها بدون إدارة محددة، لذا لا يمكن عرض التقارير.")
            return
        st.info(
            f"🔒 وضع العزل المؤسسي (Department Isolation): تُعرض نماذج وتقارير مصنع "
            f"**{scope_fac or 'المخصص'}** وإدارة **{scope_dept}** فقط."
        )

    report_options = [
        "📅 IMS-IA-PLAN / F01 — خطة توزيع المراجعين السنوية",
        "📨 IMP-IA-F02 — إخطار تنفيذ مراجعة داخلية",
        "📋 IMP-IA-F03 — قائمة أسئلة المراجعة الميدانية (Checklist)",
        "📑 IMP-IA-F04 — تقرير المراجعة الداخلية والـ CAPA",
    ]
    if not is_restricted:
        report_options.append("📊 MRM 9.3 — حزمة مدخلات مراجعة الإدارة (Management Review)")
    if has_permission("view_qualifications"):
        report_options.append("🪪 ملف تأهيل مراجع داخلي (Personal Card & Certificates A4)")

    form_choice = st.radio(
        "اختر النموذج الرسمي المراد استعراضه وطباعته:",
        report_options,
        horizontal=True,
        key="rep_form_radio",
    )

    # ملف تأهيل مراجع داخلي A4
    if "ملف تأهيل مراجع" in form_choice and has_permission("view_qualifications"):
        aud_rows = [
            dict(r)
            for r in conn.execute("SELECT * FROM auditors_team ORDER BY id ASC").fetchall()
            if clean_text(r["emp_code"]) or clean_text(r["job_title"]) or clean_text(r["auditor_dept"])
        ]
        if not aud_rows:
            st.info("ℹ️ لا يوجد مراجعون مسجلون في جدول `auditors_team`.")
            return
        aud_map = {f"{a['full_name']} — كود: {a.get('emp_code') or '-'}": a for a in aud_rows}
        sel_aud_lbl = st.selectbox("اختر المراجع الداخلي:", list(aud_map.keys()), key="rep_aud_qual_sel")
        aud_obj = aud_map[sel_aud_lbl]
        certs = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM auditor_certificates WHERE auditor_id = ? ORDER BY issue_date DESC, id DESC",
                (int(aud_obj["id"]),),
            ).fetchall()
        ]
        hist = fetch_auditor_history(conn, aud_obj["full_name"])
        dossier_html = render_auditor_dossier_html(aud_obj, certs, hist)
        if st.download_button(
            f"📥 تحميل ملف تأهيل المراجع ({aud_obj['full_name']}.html)",
            data=dossier_html.encode("utf-8"),
            file_name=f"Auditor_Dossier_{aud_obj.get('emp_code') or aud_obj['id']}.html",
            mime="text/html",
            type="primary",
        ):
            log_system_event(
                conn, u_name, u_fname, u_role,
                action="EXPORT_AUDITOR_DOSSIER",
                target=f"auditors_team:{aud_obj['id']}",
                details=f"تصدير ملف تأهيل المراجع ({aud_obj['full_name']}) من مركز النماذج A4"
            )
        st.iframe(dossier_html, height=760, alt=f"معاينة ملف تأهيل المراجع {aud_obj['full_name']}")
        return

    # 0. حزمة مدخلات مراجعة الإدارة العليا ISO 9001 Clause 9.3
    if "MRM 9.3" in form_choice and not is_restricted:
        with st.container(border=True):
            m_c1, m_c2 = st.columns(2)
            years_df = pd.read_sql_query("SELECT DISTINCT plan_year FROM audit_schedule ORDER BY plan_year DESC", conn)
            y_opts = [int(y) for y in years_df["plan_year"].tolist()] if not years_df.empty else [datetime.now().year]
            with m_c1:
                mrm_yr = st.selectbox("السنة المستهدفة:", y_opts, key="mrm_yr")
            facs_df = pd.read_sql_query("SELECT DISTINCT factory FROM audit_schedule WHERE TRIM(COALESCE(factory,'')) != ''", conn)
            f_opts = ["الكل (جميع المصانع)"] + (facs_df["factory"].tolist() if not facs_df.empty else ["فيرست ورق"])
            with m_c2:
                mrm_fac_sel = st.selectbox("نطاق المصنع:", f_opts, key="mrm_fac")

        mrm_fac_param = "ALL" if mrm_fac_sel.startswith("الكل") else mrm_fac_sel
        pack = build_management_review_data(conn, factory_filter=mrm_fac_param, year_filter=mrm_yr)
        k = pack["kpis"]

        mk1, mk2, mk3, mk4 = st.columns(4)
        mk1.metric("إنجاز خطة المراجعة", f"{k['total_closed']} / {k['total_planned']}")
        mk2.metric("إجمالي الـ CAPA", k["tot_capa"], delta=f"مغلق: {k['closed_capa']}")
        mk3.metric("معدل إغلاق CAPA", f"{k['capa_closure_rate']}%")
        mk4.metric("فعالية الإجراءات (VoE)", f"{k['voe_pass_rate']}%", delta=f"OFI: {k['ofi_count']}")

        mrm_html = generate_mrm_html_report(conn, factory_filter=mrm_fac_param, year_filter=mrm_yr)
        mrm_xlsx = generate_mrm_excel_bytes(conn, factory_filter=mrm_fac_param, year_filter=mrm_yr)

        dl_c1, dl_c2 = st.columns(2)
        with dl_c1:
            if st.download_button(
                "📥 تحميل حزمة مراجعة الإدارة (Excel .xlsx)",
                data=mrm_xlsx,
                file_name=f"Management_Review_Pack_{mrm_fac_param}_{mrm_yr}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                type="primary",
                width="stretch",
            ):
                log_system_event(
                    conn, u_name, u_fname, u_role,
                    action="EXPORT_MRM_PACK",
                    target=f"MRM:{mrm_fac_param}:{mrm_yr}:XLSX",
                    details=f"تصدير حزمة مراجعة الإدارة Excel لنطاق ({mrm_fac_param}) عام {mrm_yr}"
                )
                sys_logger.info(f"EXPORT_MRM_PACK: format=xlsx fac={mrm_fac_param} yr={mrm_yr} by={u_name}")
        with dl_c2:
            if st.download_button(
                "📥 تحميل تقرير مراجعة الإدارة (HTML / PDF)",
                data=mrm_html.encode("utf-8"),
                file_name=f"Management_Review_Report_{mrm_fac_param}_{mrm_yr}.html",
                mime="text/html",
                width="stretch",
            ):
                log_system_event(
                    conn, u_name, u_fname, u_role,
                    action="EXPORT_MRM_PACK",
                    target=f"MRM:{mrm_fac_param}:{mrm_yr}:HTML",
                    details=f"تصدير تقرير مراجعة الإدارة HTML لنطاق ({mrm_fac_param}) عام {mrm_yr}"
                )
                sys_logger.info(f"EXPORT_MRM_PACK: format=html fac={mrm_fac_param} yr={mrm_yr} by={u_name}")

        st.iframe(mrm_html, height=740, alt="معاينة تقرير مدخلات مراجعة الإدارة العليا ISO 9001 Clause 9.3")
        return

    # 1. نموذج الخطة السنوية / توزيع المراجعين
    if "IMS-IA-PLAN" in form_choice or "IMP-IA-F01" in form_choice:
        with st.container(border=True):
            c1, c2, c3 = st.columns(3)
            years_df = pd.read_sql_query("SELECT DISTINCT plan_year FROM audit_schedule ORDER BY plan_year DESC", conn)
            y_opts = [int(y) for y in years_df["plan_year"].tolist()] if not years_df.empty else [datetime.now().year]
            with c1:
                sel_yr = st.selectbox("سنة الخطة:", y_opts, key="f01_yr")

            facs_df = pd.read_sql_query("SELECT DISTINCT factory FROM audit_schedule WHERE TRIM(COALESCE(factory,'')) != ''", conn)
            f_opts = facs_df["factory"].tolist() if not facs_df.empty else ["فيرست ورق"]
            if is_restricted and scope_fac and scope_fac not in ("الكل", "all"):
                f_opts = [scope_fac]
            with c2:
                fac_list = f_opts if (is_restricted and scope_fac and scope_fac not in ("الكل", "all")) else (["الكل"] + f_opts)
                sel_fc = st.selectbox("المصنع:", fac_list, key="f01_fc")

            q_df = pd.read_sql_query(
                "SELECT DISTINCT plan_quarter FROM audit_schedule WHERE plan_year = ? AND TRIM(COALESCE(plan_quarter,'')) != '' ORDER BY plan_quarter",
                conn,
                params=(sel_yr,),
            )
            q_opts = ["الكل"] + (q_df["plan_quarter"].tolist() if not q_df.empty else [])
            with c3:
                sel_qt = st.selectbox("الربع السنوي:", q_opts, key="f01_qt")

        df_p = pd.read_sql_query(
            "SELECT * FROM audit_schedule WHERE plan_year = ? ORDER BY factory, planned_date, department",
            conn,
            params=(sel_yr,),
        )
        if sel_fc != "الكل" and not df_p.empty:
            df_p = df_p[df_p["factory"].fillna("").apply(clean_text) == clean_text(sel_fc)]
        if sel_qt != "الكل" and not df_p.empty:
            df_p = df_p[df_p["plan_quarter"].fillna("").apply(clean_text) == clean_text(sel_qt)]
        if is_restricted and not df_p.empty:
            scope_mask = df_p.apply(lambda r: _matches_report_scope(r.get("factory"), r.get("department"), user_scope), axis=1)
            df_p = df_p[scope_mask]

        plan_status = "OPEN"
        if not df_p.empty and "plan_key" in df_p.columns:
            pkeys = [str(k).strip() for k in df_p["plan_key"].dropna().unique().tolist() if str(k).strip()]
            if pkeys:
                placeholders = ",".join("?" for _ in pkeys)
                st_rows = conn.execute(
                    f"SELECT plan_status FROM audit_plans_master WHERE plan_key IN ({placeholders})",
                    pkeys,
                ).fetchall()
                statuses = {str(r["plan_status"] or "").strip().upper() for r in st_rows}
                if statuses and statuses.issubset({"APPROVED", "CLOSE", "CLOSED"}):
                    plan_status = "APPROVED"

        cycle_lbl = f"{sel_yr}" if sel_qt == "الكل" else f"{sel_yr} — {sel_qt}"
        full_html = render_schedule_matrix_html(
            schedule_rows=df_p.to_dict(orient="records"),
            network_path="",
            factory_label=sel_fc,
            cycle_label=cycle_lbl,
            plan_status=plan_status,
        )

        if st.download_button(
            "📥 تحميل وطباعة نموذج الخطة (IMS-IA-PLAN.html)",
            data=full_html.encode("utf-8"),
            file_name=f"IMS-IA-PLAN_{sel_fc}_{sel_yr}.html",
            mime="text/html",
            type="primary",
        ):
            log_system_event(
                conn, u_name, u_fname, u_role,
                action="EXPORT_OFFICIAL_FORM",
                target=f"IMS-IA-PLAN:{sel_fc}:{sel_yr}",
                details=f"تصدير خطة توزيع المراجعين ({cycle_lbl}) — عدد الصفوف: {len(df_p)}"
            )
            sys_logger.info(f"EXPORT_OFFICIAL_FORM: form=IMS-IA-PLAN factory={sel_fc} year={sel_yr} by={u_name}")

        st.iframe(full_html, height=740, alt="معاينة خطة توزيع المراجعين السنوية IMS-IA-PLAN")
        return

    # 2. نماذج المراجعة الفردية (IMP-IA-F02 / F03 / F04)
    hdrs_rows = conn.execute("SELECT * FROM audit_headers ORDER BY audit_date DESC").fetchall()
    merged_items = {dict(r)["unique_key"]: dict(r) for r in hdrs_rows if dict(r).get("unique_key")}

    if is_restricted:
        merged_items = {
            k: v
            for k, v in merged_items.items()
            if _matches_report_scope(v.get("factory"), v.get("department"), user_scope)
        }

    if not merged_items:
        st.info("ℹ️ لا توجد سجلات مراجعة محفوظة بعد. يرجى حفظ مسودة أو اعتماد مراجعة من تبويب (✍️ التنفيذ والتوقيع والـ CAPA).")
        return

    item_labels = {
        f"{v.get('audit_number') or k} | {v.get('factory', '')} - {v.get('department', '')} ({v.get('audit_date', '')}) [{v.get('workflow_status', 'OPEN')}]": k
        for k, v in merged_items.items()
    }
    sel_label = st.selectbox("اختر المراجعة المطلوب طباعة نموذجها:", list(item_labels.keys()), key="rep_sel_audit")
    sel_uk = item_labels[sel_label]
    rec = merged_items[sel_uk]

    docs_list = _fetch_docs_for_header(conn, rec)
    archive_rows = _fetch_archive_for_header(conn, rec)
    anum = rec.get("audit_number") or sel_uk

    if "IMP-IA-F02" in form_choice:
        form_code = "IMP-IA-F02"
        html_out = render_form_f02_html(rec, docs_list)
        fname_out = f"IMP-IA-F02_{anum}.html"
    elif "IMP-IA-F03" in form_choice:
        form_code = "IMP-IA-F03"
        html_out = render_form_f03_html(rec, docs_list, archive_rows)
        fname_out = f"IMP-IA-F03_{anum}.html"
    else:
        form_code = "IMP-IA-F04"
        html_out = render_form_f04_html(rec, docs_list, archive_rows)
        fname_out = f"IMP-IA-F04_{anum}.html"

    if st.download_button(
        f"📥 تحميل وطباعة النموذج ({fname_out})",
        data=html_out.encode("utf-8"),
        file_name=fname_out,
        mime="text/html",
        type="primary",
    ):
        log_system_event(
            conn, u_name, u_fname, u_role,
            action="EXPORT_OFFICIAL_FORM",
            target=f"{form_code}:{sel_uk}",
            details=f"تصدير النموذج الرسمي {form_code} للمراجعة ({rec.get('department', '')})"
        )
        sys_logger.info(f"EXPORT_OFFICIAL_FORM: form={form_code} uk={sel_uk} by={u_name}")

    st.iframe(html_out, height=780, alt=f"معاينة النموذج الرسمي {form_code}")
