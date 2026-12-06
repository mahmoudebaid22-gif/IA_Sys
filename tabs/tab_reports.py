import streamlit as st
import pandas as pd
from datetime import datetime
from auth import get_current_user, get_user_scope, has_permission, matches_user_scope
from database import get_active_factories, log_system_event
from i18n import fmt_tr, t, t_fmt
from logger_setup import sys_logger
from ui_components import render_page_header
from utils import QUARTERS_LIST, clean_text, get_network_path
from management_review_pack import (
    _date_to_quarter,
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
    return matches_user_scope(row_fac, row_dept, scope=scope)


def render_tab_reports(conn):
    """تبويب النماذج الرسمية والتقارير القابلة للطباعة (IMP-IA-F01 / F02 / F03 / F04)"""
    if not (has_permission("view_reports") or has_permission("export_mrm") or has_permission("view_dashboard")):
        st.error(t("⛔ غير مصرح لك بعرض النماذج والتقارير الرسمية."))
        return

    curr_u = get_current_user() or {}
    u_name = curr_u.get("username", "unknown")
    u_fname = curr_u.get("full_name", "غير معروف")
    u_role = str(curr_u.get("role", "unknown")).lower().strip()

    render_page_header(
        t("النماذج الرسمية المعتمدة والتقارير القابلة للطباعة"),
        t("إصدار ومعاينة خطة التوزيع السنوية ونماذج المراجعة الرسمية (F01 / F02 / F03 / F04) وحزمة مراجعة الإدارة A4"),
        badge_text="A4 Print Center",
    )

    user_scope = get_user_scope()
    is_restricted = bool(user_scope.get("is_restricted"))
    is_dept_restricted = bool(user_scope.get("is_dept_restricted"))
    scope_fac = clean_text(user_scope.get("factory") or "")
    scope_dept = clean_text(user_scope.get("department") or "")

    if is_dept_restricted:
        if not (user_scope.get("departments") or []):
            st.warning(t("⚠️ حسابك مقيد كجهة مراجع عليها بدون إدارة محددة، لذا لا يمكن عرض التقارير."))
            return
        st.info(
            t_fmt(
                f"🔒 وضع العزل المؤسسي (Department Isolation): تُعرض نماذج وتقارير مصنع **{scope_fac or 'المخصص'}** وإدارة **{scope_dept}** فقط.",
                f"🔒 Department Isolation Mode: Showing forms and reports only for plant **{t(scope_fac or 'المخصص')}** and department **{scope_dept}**.",
            )
        )

    report_options = []
    if has_permission("view_reports") or has_permission("view_dashboard"):
        report_options.extend([
            "IMS-IA-PLAN / F01 — خطة توزيع المراجعين السنوية",
            "IMP-IA-F02 — إخطار تنفيذ مراجعة داخلية",
            "IMP-IA-F03 — قائمة أسئلة المراجعة (Checklist)",
            "IMP-IA-F04 — تقرير المراجعة الداخلية والـ CAPA",
        ])
    if has_permission("export_mrm") and not is_dept_restricted:
        report_options.append("MRM 9.3 — حزمة مدخلات مراجعة الإدارة")
    if has_permission("view_qualifications"):
        report_options.append("A4 — ملف تأهيل مراجع داخلي")

    form_choice = st.radio(
        t("اختر النموذج الرسمي المراد استعراضه وطباعته:"),
        report_options,
        format_func=fmt_tr(),
        horizontal=True,
        key="rep_form_radio",
    )

    # شريط الفلاتر الأربعة الموحّد لجميع النماذج والتقارير (السنة • المصنع • الإدارة • الربع السنوي)
    sched_meta_rows = conn.execute(
        "SELECT DISTINCT plan_year, factory, department, plan_quarter, unique_key FROM audit_schedule"
    ).fetchall()
    hdr_meta_rows = conn.execute(
        "SELECT DISTINCT factory, department, audit_date, unique_key FROM audit_headers"
    ).fetchall()
    aud_dept_rows = conn.execute(
        "SELECT DISTINCT factory, auditor_dept FROM auditors_team WHERE TRIM(COALESCE(auditor_dept,'')) != ''"
    ).fetchall()

    years_set = sorted(
        {int(r["plan_year"]) for r in sched_meta_rows if r["plan_year"]}
        | {
            int(str(r["audit_date"])[:4])
            for r in hdr_meta_rows
            if str(r["audit_date"] or "")[:4].isdigit()
        },
        reverse=True,
    )
    if not years_set:
        years_set = [datetime.now().year]
    yr_opts = ["الكل"] + [str(y) for y in years_set]

    facs_set = sorted(
        set(get_active_factories(conn))
        | {str(r["factory"] or "").strip() for r in sched_meta_rows if str(r["factory"] or "").strip()}
        | {str(r["factory"] or "").strip() for r in hdr_meta_rows if str(r["factory"] or "").strip()}
    )
    if not facs_set:
        facs_set = ["فيرست ورق"]
    if is_restricted and user_scope.get("factories"):
        allowed_f = {clean_text(x).lower() for x in user_scope["factories"] if clean_text(x)}
        fac_opts = [f for f in facs_set if clean_text(f).lower() in allowed_f] or user_scope["factories"]
        if len(fac_opts) > 1:
            fac_opts = ["الكل"] + fac_opts
    else:
        fac_opts = ["الكل"] + facs_set

    with st.container(border=True):
        f_c1, f_c2, f_c3, f_c4 = st.columns([0.85, 1.05, 1.35, 1.05])
        with f_c1:
            if "rep_flt_yr" not in st.session_state or st.session_state["rep_flt_yr"] not in yr_opts:
                st.session_state["rep_flt_yr"] = str(years_set[0])
            sel_yr = st.selectbox(t("سنة الخطة:"), yr_opts, format_func=fmt_tr(), key="rep_flt_yr")
        with f_c2:
            if st.session_state.get("rep_flt_fc") not in fac_opts:
                st.session_state["rep_flt_fc"] = fac_opts[0]
            sel_fc = st.selectbox(t("المصنع:"), fac_opts, format_func=fmt_tr(), key="rep_flt_fc")

        if is_dept_restricted and user_scope.get("departments"):
            dept_opts = user_scope["departments"]
        else:
            depts_pool = set()
            for r in sched_meta_rows:
                if sel_fc == "الكل" or clean_text(r["factory"]) == clean_text(sel_fc):
                    if str(r["department"] or "").strip():
                        depts_pool.add(str(r["department"]).strip())
            for r in hdr_meta_rows:
                if sel_fc == "الكل" or clean_text(r["factory"]) == clean_text(sel_fc):
                    if str(r["department"] or "").strip():
                        depts_pool.add(str(r["department"]).strip())
            for r in aud_dept_rows:
                if sel_fc == "الكل" or clean_text(r["factory"]) == clean_text(sel_fc):
                    if str(r["auditor_dept"] or "").strip():
                        depts_pool.add(str(r["auditor_dept"]).strip())
            dept_opts = ["الكل"] + sorted(depts_pool)
        with f_c3:
            if st.session_state.get("rep_flt_dp") not in dept_opts:
                st.session_state["rep_flt_dp"] = dept_opts[0]
            sel_dp = st.selectbox(t("الإدارة:"), dept_opts, format_func=fmt_tr(), key="rep_flt_dp")

        q_pool = {str(r["plan_quarter"]).strip() for r in sched_meta_rows if str(r["plan_quarter"] or "").strip()} | set(QUARTERS_LIST)
        q_ordered = [q for q in QUARTERS_LIST if q in q_pool] + sorted(q_pool - set(QUARTERS_LIST))
        q_opts = ["الكل"] + q_ordered
        with f_c4:
            if st.session_state.get("rep_flt_qt") not in q_opts:
                st.session_state["rep_flt_qt"] = q_opts[0]
            sel_qt = st.selectbox(t("الربع السنوي:"), q_opts, format_func=fmt_tr(), key="rep_flt_qt")

    yr_int = None if sel_yr == "الكل" else int(sel_yr)
    fac_param = "ALL" if sel_fc == "الكل" else sel_fc
    dept_param = "ALL" if sel_dp == "الكل" else sel_dp
    qtr_param = "ALL" if sel_qt == "الكل" else sel_qt

    # ملف تأهيل مراجع داخلي A4
    if "ملف تأهيل مراجع" in form_choice and has_permission("view_qualifications"):
        aud_rows = [
            dict(r)
            for r in conn.execute("SELECT * FROM auditors_team ORDER BY id ASC").fetchall()
            if clean_text(r["emp_code"]) or clean_text(r["job_title"]) or clean_text(r["auditor_dept"])
        ]
        if sel_fc != "الكل":
            aud_rows = [a for a in aud_rows if clean_text(a.get("factory")) == clean_text(sel_fc)]
        if sel_dp != "الكل":
            aud_rows = [a for a in aud_rows if clean_text(a.get("auditor_dept")) == clean_text(sel_dp)]
        if not aud_rows:
            st.info(t("ℹ️ لا يوجد مراجعون مطابقون للمصنع والإدارة المحددين."))
            return
        aud_map = {f"{a['full_name']} — {t_fmt('كود', 'Code')}: {a.get('emp_code') or '-'}": a for a in aud_rows}
        sel_aud_lbl = st.selectbox(t("اختر المراجع الداخلي:"), list(aud_map.keys()), key="rep_aud_qual_sel")
        aud_obj = aud_map[sel_aud_lbl]
        certs = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM auditor_certificates WHERE auditor_id = ? ORDER BY issue_date DESC, id DESC",
                (int(aud_obj["id"]),),
            ).fetchall()
        ]
        hist_raw = fetch_auditor_history(conn, aud_obj["full_name"])
        hist = []
        for h_item in hist_raw:
            h_dt = str(h_item.get("actual_date") or h_item.get("planned_date") or "").strip()
            if sel_yr != "الكل" and not h_dt.startswith(sel_yr):
                continue
            if sel_qt != "الكل" and clean_text(_date_to_quarter(h_dt)) != clean_text(sel_qt):
                continue
            hist.append(h_item)

        dossier_html = render_auditor_dossier_html(aud_obj, certs, hist)
        if st.download_button(
            t_fmt(
                f"تحميل ملف تأهيل المراجع ({aud_obj['full_name']}.html)",
                f"Download Auditor Qualification File ({aud_obj['full_name']}.html)",
            ),
            icon=":material/download:",
            data=dossier_html.encode("utf-8"),
            file_name=f"Auditor_Dossier_{aud_obj.get('emp_code') or aud_obj['id']}.html",
            mime="text/html",
            type="primary",
            width="stretch",
        ):
            log_system_event(
                conn, u_name, u_fname, u_role,
                action="EXPORT_AUDITOR_DOSSIER",
                target=f"auditors_team:{aud_obj['id']}",
                details=f"تصدير ملف تأهيل المراجع ({aud_obj['full_name']}) من مركز النماذج A4"
            )
        st.iframe(dossier_html, height=760, alt=f"{t('معاينة ملف تأهيل المراجع')} {aud_obj['full_name']}")
        return

    # 0. حزمة مدخلات مراجعة الإدارة العليا ISO 9001 Clause 9.3
    if "MRM 9.3" in form_choice and not is_restricted:
        pack = build_management_review_data(
            conn,
            factory_filter=fac_param,
            year_filter=yr_int,
            dept_filter=dept_param,
            quarter_filter=qtr_param,
        )
        k = pack["kpis"]

        mk1, mk2, mk3, mk4 = st.columns(4)
        mk1.metric(t("إنجاز خطة المراجعة"), f"{k['total_closed']} / {k['total_planned']}")
        mk2.metric(t("إجمالي الـ CAPA"), k["tot_capa"], delta=f"{t_fmt('مغلق', 'Closed')}: {k['closed_capa']}")
        mk3.metric(t("معدل إغلاق CAPA"), f"{k['capa_closure_rate']}%")
        mk4.metric(t("فعالية الإجراءات (VoE)"), f"{k['voe_pass_rate']}%", delta=f"OFI: {k['ofi_count']}")

        mrm_html = generate_mrm_html_report(
            conn,
            factory_filter=fac_param,
            year_filter=yr_int,
            dept_filter=dept_param,
            quarter_filter=qtr_param,
        )
        mrm_xlsx = generate_mrm_excel_bytes(
            conn,
            factory_filter=fac_param,
            year_filter=yr_int,
            dept_filter=dept_param,
            quarter_filter=qtr_param,
        )

        dl_c1, dl_c2 = st.columns(2)
        with dl_c1:
            if st.download_button(
                t("تحميل حزمة مراجعة الإدارة (Excel .xlsx)"),
                icon=":material/table_view:",
                data=mrm_xlsx,
                file_name=f"Management_Review_Pack_{fac_param}_{sel_yr}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                type="primary",
                width="stretch",
            ):
                log_system_event(
                    conn, u_name, u_fname, u_role,
                    action="EXPORT_MRM_PACK",
                    target=f"MRM:{fac_param}:{sel_yr}:{dept_param}:{qtr_param}:XLSX",
                    details=f"تصدير حزمة مراجعة الإدارة Excel ({fac_param} | {dept_param} | {sel_yr} | {qtr_param})"
                )
                sys_logger.info(f"EXPORT_MRM_PACK: format=xlsx fac={fac_param} dept={dept_param} yr={sel_yr} qtr={qtr_param} by={u_name}")
        with dl_c2:
            if st.download_button(
                t("تحميل تقرير مراجعة الإدارة (HTML / PDF)"),
                icon=":material/download:",
                data=mrm_html.encode("utf-8"),
                file_name=f"Management_Review_Report_{fac_param}_{sel_yr}.html",
                mime="text/html",
                width="stretch",
            ):
                log_system_event(
                    conn, u_name, u_fname, u_role,
                    action="EXPORT_MRM_PACK",
                    target=f"MRM:{fac_param}:{sel_yr}:{dept_param}:{qtr_param}:HTML",
                    details=f"تصدير تقرير مراجعة الإدارة HTML ({fac_param} | {dept_param} | {sel_yr} | {qtr_param})"
                )
                sys_logger.info(f"EXPORT_MRM_PACK: format=html fac={fac_param} dept={dept_param} yr={sel_yr} qtr={qtr_param} by={u_name}")

        st.iframe(mrm_html, height=740, alt=t("معاينة تقرير مدخلات مراجعة الإدارة العليا ISO 9001 Clause 9.3"))
        return

    # 1. نموذج الخطة السنوية / توزيع المراجعين
    if "IMS-IA-PLAN" in form_choice or "IMP-IA-F01" in form_choice:
        if yr_int is not None:
            df_p = pd.read_sql_query(
                "SELECT * FROM audit_schedule WHERE plan_year = ? ORDER BY factory, planned_date, department",
                conn,
                params=(yr_int,),
            )
        else:
            df_p = pd.read_sql_query(
                "SELECT * FROM audit_schedule ORDER BY plan_year DESC, factory, planned_date, department",
                conn,
            )
        if sel_fc != "الكل" and not df_p.empty:
            df_p = df_p[df_p["factory"].fillna("").apply(clean_text) == clean_text(sel_fc)]
        if sel_dp != "الكل" and not df_p.empty:
            df_p = df_p[df_p["department"].fillna("").apply(clean_text) == clean_text(sel_dp)]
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

        cycle_parts = [t("كافة السنوات") if sel_yr == "الكل" else str(sel_yr)]
        if sel_qt != "الكل":
            cycle_parts.append(sel_qt)
        if sel_dp != "الكل":
            cycle_parts.append(f"{t('الإدارة')}: {sel_dp}")
        cycle_lbl = " — ".join(cycle_parts)
        full_html = render_schedule_matrix_html(
            schedule_rows=df_p.to_dict(orient="records"),
            network_path="",
            factory_label=sel_fc,
            cycle_label=cycle_lbl,
            plan_status=plan_status,
        )

        act_c1, act_c2 = st.columns([1.8, 1.2], vertical_alignment="center")
        with act_c1:
            cnt_msg = t_fmt(
                f"السجلات المطابقة في النموذج: <strong>{len(df_p)}</strong> مراجعة — جاهز للمعاينة والطباعة",
                f"Matching Records in Form: <strong>{len(df_p)}</strong> audits — Ready for Preview & Print",
            )
            st.html(f'<div class="ent-pager-bar" style="margin:0;"><span>{cnt_msg}</span></div>')
        with act_c2:
            if st.download_button(
                t("تحميل وطباعة نموذج الخطة (IMS-IA-PLAN.html)"),
                icon=":material/download:",
                data=full_html.encode("utf-8"),
                file_name=f"IMS-IA-PLAN_{sel_fc}_{sel_yr}.html",
                mime="text/html",
                type="primary",
                width="stretch",
            ):
                log_system_event(
                    conn, u_name, u_fname, u_role,
                    action="EXPORT_OFFICIAL_FORM",
                    target=f"IMS-IA-PLAN:{sel_fc}:{sel_yr}:{sel_dp}:{sel_qt}",
                    details=f"تصدير خطة توزيع المراجعين ({cycle_lbl}) — عدد الصفوف: {len(df_p)}"
                )
                sys_logger.info(f"EXPORT_OFFICIAL_FORM: form=IMS-IA-PLAN factory={sel_fc} dept={sel_dp} year={sel_yr} qtr={sel_qt} by={u_name}")

        st.iframe(full_html, height=740, alt=t("معاينة خطة توزيع المراجعين السنوية IMS-IA-PLAN"))
        return

    # 2. نماذج المراجعة الفردية (IMP-IA-F02 / F03 / F04)
    uk_meta_map = {
        str(r["unique_key"] or "").strip(): (
            str(r["plan_year"] or "").strip(),
            str(r["plan_quarter"] or "").strip(),
        )
        for r in sched_meta_rows
        if str(r["unique_key"] or "").strip()
    }
    hdrs_rows = conn.execute("SELECT * FROM audit_headers ORDER BY audit_date DESC").fetchall()
    merged_items = {dict(r)["unique_key"]: dict(r) for r in hdrs_rows if dict(r).get("unique_key")}

    if is_restricted:
        merged_items = {
            k: v
            for k, v in merged_items.items()
            if _matches_report_scope(v.get("factory"), v.get("department"), user_scope)
        }

    if not merged_items:
        st.info(t("ℹ️ لا توجد سجلات مراجعة محفوظة بعد. يرجى حفظ مسودة أو اعتماد مراجعة من تبويب (✍️ التنفيذ والتوقيع والـ CAPA)."))
        return

    filtered_items = {}
    for k, v in merged_items.items():
        if sel_fc != "الكل" and clean_text(v.get("factory")) != clean_text(sel_fc):
            continue
        if sel_dp != "الكل" and clean_text(v.get("department")) != clean_text(sel_dp):
            continue
        sched_yr, sched_qtr = uk_meta_map.get(k, ("", ""))
        adt = str(v.get("audit_date") or "").strip()
        row_yr = sched_yr or (adt[:4] if len(adt) >= 4 else "")
        row_qtr = sched_qtr or _date_to_quarter(adt)
        if sel_yr != "الكل" and str(row_yr).strip() != str(sel_yr).strip():
            continue
        if sel_qt != "الكل" and clean_text(row_qtr) != clean_text(sel_qt):
            continue
        filtered_items[k] = v

    if not filtered_items:
        st.info(t("لا توجد سجلات مراجعة مطابقة للفلاتر المحددة (السنة / المصنع / الإدارة / الربع)."))
        return

    item_labels = {
        f"{v.get('audit_number') or k} | {v.get('factory', '')} - {v.get('department', '')} ({v.get('audit_date', '')}) [{v.get('workflow_status', 'OPEN')}]": k
        for k, v in filtered_items.items()
    }
    sel_label = st.selectbox(t("اختر المراجعة المطلوب طباعة نموذجها:"), list(item_labels.keys()), key="rep_sel_audit")
    sel_uk = item_labels[sel_label]
    rec = filtered_items[sel_uk]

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
        t_fmt(
            f"تحميل وطباعة النموذج ({fname_out})",
            f"Download & Print Form ({fname_out})",
        ),
        icon=":material/download:",
        data=html_out.encode("utf-8"),
        file_name=fname_out,
        mime="text/html",
        type="primary",
        width="stretch",
    ):
        log_system_event(
            conn, u_name, u_fname, u_role,
            action="EXPORT_OFFICIAL_FORM",
            target=f"{form_code}:{sel_uk}",
            details=f"تصدير النموذج الرسمي {form_code} للمراجعة ({rec.get('department', '')})"
        )
        sys_logger.info(f"EXPORT_OFFICIAL_FORM: form={form_code} uk={sel_uk} by={u_name}")

    st.iframe(html_out, height=780, alt=f"{t('معاينة النموذج الرسمي')} {form_code}")
