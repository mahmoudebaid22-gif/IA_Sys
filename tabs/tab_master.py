import io
import os
import re
import html
import sqlite3
import pandas as pd
import streamlit as st
from database import (
    clear_db_cache,
    create_point_in_time_snapshot,
    get_active_factories,
    list_db_snapshots,
    log_system_event,
    restore_db_snapshot,
    sync_capa_from_checklist,
    verify_pin_with_lockout,
)
from auth import get_current_user, has_permission
from i18n import fmt_tr, get_theme, t, t_fmt
from logger_setup import sys_logger
from ui_components import (
    render_enterprise_divider,
    render_enterprise_html_table,
    render_enterprise_section_heading,
    render_page_header,
    render_table_pagination,
)
from utils import clean_text, get_arabic_day_name, parse_date_safe, strip_arabic_titles

TABLES_CATALOG = [
    ("factories_master", "سجل المصانع والمواقع المفتوحة"),
    ("departments_master", "البيانات المرجعية للإدارات والمديرين"),
    ("dept_documents", "قائمة الوثائق والإجراءات المعتمدة"),
    ("dept_checklist", "بنود قوائم المراجعة القياسية"),
    ("checklist_master", "البنك المرجعي العام لبنود المراجعة"),
    ("auditors_team", "سجل فريق المراجعين الداخليين"),
    ("auditor_certificates", "شهادات وملفات تأهيل المراجعين"),
    ("audit_plans_master", "سجل الخطط الربعية وحالة الاعتماد"),
    ("audit_schedule", "خطة توزيع المراجعين التفصيلية"),
    ("audit_headers", "بيانات ترويسات وتقارير المراجعات"),
    ("audit_archive", "أرشيف نتائج المراجعات وبنود التحقق"),
    ("capa_actions", "سجل الإجراءات التصحيحية والوقائية (CAPA)"),
    ("audit_signatures", "سجل التوقيعات الإلكترونية المعتمدة"),
    ("users_sign", "المستخدمون المصرح لهم بالدخول والتوقيع"),
    ("roles_master", "قوالب الأدوار والصلاحيات"),
    ("app_config", "إعدادات النظام العامة"),
    ("system_audit_log", "سجل التدقيق المركزي للنظام"),
]

ALLOWED_TABLES = {tbl for tbl, _ in TABLES_CATALOG}
GOVERNANCE_PROTECTED_TABLES = {"audit_signatures", "system_audit_log"}
USERS_HIDDEN_SECRET_COLS = {"pin_hash", "pin_pbkdf2", "raw_pin_backup", "pin_code", "pin"}

BULK_IMPORT_SCHEMAS = {
    "departments_master": {
        "label": "الإدارات والمديرين (departments_master)",
        "cols": ["factory", "department", "manager_name", "email"],
        "required": ["department"],
        "sample": [
            {"factory": "مصنع جديد", "department": "الإنتاج", "manager_name": "م/ أحمد علي", "email": "prod@company.com"},
            {"factory": "مصنع جديد", "department": "مراقبة الجودة", "manager_name": "م/ سارة محمد", "email": "qc@company.com"},
        ],
    },
    "dept_documents": {
        "label": "الوثائق والإجراءات (dept_documents)",
        "cols": ["factory", "department", "doc_title", "doc_code", "issue_no", "rev_no"],
        "required": ["department", "doc_title"],
        "sample": [
            {"factory": "مصنع جديد", "department": "الإنتاج", "doc_title": "إجراء التشغيل القياسي", "doc_code": "SOP-PRD-01", "issue_no": "1", "rev_no": "0"},
        ],
    },
    "dept_checklist": {
        "label": "بنود قوائم المراجعة (dept_checklist)",
        "cols": ["factory", "department", "doc_code", "question_text", "default_evidence"],
        "required": ["department", "question_text"],
        "sample": [
            {"factory": "مصنع جديد", "department": "الإنتاج", "doc_code": "SOP-PRD-01", "question_text": "هل يتم تسجيل أوامر التشغيل يومياً؟", "default_evidence": "سجل أوامر التشغيل المعتمد"},
        ],
    },
    "auditors_team": {
        "label": "فريق المراجعين (auditors_team)",
        "cols": ["factory", "full_name", "emp_code", "job_title", "auditor_dept", "team_role", "qualification_degree", "qualification_status"],
        "required": ["full_name"],
        "sample": [
            {"factory": "الكل", "full_name": "م/ كريم حسن", "emp_code": "EMP-105", "job_title": "مهندس جودة", "auditor_dept": "توكيد الجودة", "team_role": "عضو", "qualification_degree": "Lead Auditor ISO 9001", "qualification_status": "مؤهل"},
        ],
    },
    "audit_schedule": {
        "label": "خطة توزيع المراجعين (audit_schedule)",
        "cols": ["factory", "department", "auditor_name", "auditor_dept", "audit_number", "planned_date", "plan_year", "plan_quarter"],
        "required": ["department", "planned_date"],
        "sample": [
            {"factory": "مصنع جديد", "department": "الإنتاج", "auditor_name": "م/ محمود عبيد", "auditor_dept": "توكيد الجودة", "audit_number": "1/2026", "planned_date": "2026-10-15", "plan_year": 2026, "plan_quarter": "الربع الرابع (Q4)"},
        ],
    },
}


def _collect_master_sync_diagnostics(conn) -> dict:
    """فحص حالة التزامن بين الجداول الأساسية وقوائم الفحص وجداول التخطيط والتنفيذ."""
    depts_master = {
        (clean_text(r["factory"]), clean_text(r["department"]))
        for r in conn.execute("SELECT factory, department FROM departments_master").fetchall()
        if clean_text(r["department"])
    }
    depts_checklist = {
        (clean_text(r["factory"]), clean_text(r["department"]))
        for r in conn.execute("SELECT DISTINCT factory, department FROM dept_checklist").fetchall()
        if clean_text(r["department"])
    }
    depts_docs = {
        (clean_text(r["factory"]), clean_text(r["department"]))
        for r in conn.execute("SELECT DISTINCT factory, department FROM dept_documents").fetchall()
        if clean_text(r["department"])
    }
    sched_rows = [
        dict(r)
        for r in conn.execute("SELECT * FROM audit_schedule ORDER BY id ASC").fetchall()
    ]
    sched_depts = {
        (clean_text(r.get("factory")), clean_text(r.get("department")))
        for r in sched_rows
        if clean_text(r.get("department"))
    }

    auditors_raw = [
        clean_text(r["full_name"])
        for r in conn.execute("SELECT full_name FROM auditors_team").fetchall()
        if clean_text(r["full_name"])
    ]
    auditors_stripped = {strip_arabic_titles(n) for n in auditors_raw if strip_arabic_titles(n)}
    auditors_exact = set(auditors_raw)

    unmatched_auditors = []
    for r in sched_rows:
        aud_n = clean_text(r.get("auditor_name"))
        if not aud_n:
            unmatched_auditors.append(f"[{r['id']}] {r.get('department', '')}: بدون اسم مراجع")
        elif aud_n not in auditors_exact and strip_arabic_titles(aud_n) not in auditors_stripped:
            unmatched_auditors.append(f"[{r['id']}] {r.get('department', '')}: {aud_n}")

    plan_keys_master = {
        clean_text(r["plan_key"])
        for r in conn.execute("SELECT plan_key FROM audit_plans_master").fetchall()
        if clean_text(r["plan_key"])
    }
    orphan_plan_keys = sorted({
        clean_text(r.get("plan_key"))
        for r in sched_rows
        if clean_text(r.get("plan_key")) and clean_text(r.get("plan_key")) not in plan_keys_master
    })

    closed_hdrs = [
        dict(r)
        for r in conn.execute(
            "SELECT unique_key, factory, department, audit_number, audit_date FROM audit_headers WHERE UPPER(TRIM(COALESCE(workflow_status, ''))) = 'CLOSE'"
        ).fetchall()
    ]
    unsynced_closed_sched = []
    for h in closed_hdrs:
        uk = str(h.get("unique_key") or "").strip()
        if uk.endswith("_FOLLOWUP"):
            continue
        matched_s = conn.execute(
            """
            SELECT id, actual_date, status FROM audit_schedule
            WHERE unique_key = ?
               OR (TRIM(COALESCE(factory, '')) = ? AND TRIM(COALESCE(department, '')) = ? AND TRIM(COALESCE(audit_number, '')) = ?)
            LIMIT 1
            """,
            (uk, clean_text(h.get("factory")), clean_text(h.get("department")), clean_text(h.get("audit_number"))),
        ).fetchone()
        if matched_s and (not str(matched_s["actual_date"] or "").strip() or clean_text(matched_s["status"]) != "منفذ"):
            unsynced_closed_sched.append((matched_s["id"], h))

    nc_arch_uks = [
        r["unique_key"]
        for r in conn.execute(
            "SELECT DISTINCT unique_key FROM audit_archive WHERE TRIM(COALESCE(verification, '')) = 'غير مطابق' AND TRIM(COALESCE(unique_key, '')) != ''"
        ).fetchall()
    ]
    unsynced_nc_uks = []
    for uk in nc_arch_uks:
        arch_cnt = conn.execute(
            "SELECT COUNT(*) FROM audit_archive WHERE unique_key = ? AND TRIM(COALESCE(verification, '')) = 'غير مطابق'",
            (uk,),
        ).fetchone()[0]
        capa_cnt = conn.execute(
            "SELECT COUNT(*) FROM capa_actions WHERE unique_key = ?",
            (uk,),
        ).fetchone()[0]
        if arch_cnt != capa_cnt:
            unsynced_nc_uks.append((uk, arch_cnt, capa_cnt))

    return {
        "missing_sched_depts_in_master": sorted(sched_depts - depts_master),
        "missing_checklist_depts": sorted((depts_master | sched_depts) - depts_checklist),
        "missing_docs_depts": sorted((depts_master | sched_depts) - depts_docs),
        "unmatched_auditors": unmatched_auditors,
        "orphan_plan_keys": orphan_plan_keys,
        "unsynced_closed_sched": unsynced_closed_sched,
        "unsynced_nc_uks": unsynced_nc_uks,
    }


def _render_sync_diagnostics_panel(conn, u_name: str, u_fname: str, u_role: str):
    """عرض نتائج فحص المزامنة مع إجراءات مزامنة آمنة غير إتلافية."""
    diag = _collect_master_sync_diagnostics(conn)
    issues_count = (
        len(diag["missing_sched_depts_in_master"])
        + len(diag["missing_checklist_depts"])
        + len(diag["missing_docs_depts"])
        + len(diag["unmatched_auditors"])
        + len(diag["orphan_plan_keys"])
        + len(diag["unsynced_closed_sched"])
        + len(diag["unsynced_nc_uks"])
    )

    panel_title = (
        t_fmt(
            f"🔄 فحص ومزامنة الجداول الأساسية وقوائم الفحص مع التخطيط والتنفيذ (رُصدت {issues_count} ملاحظات)",
            f"🔄 Core Tables & Checklist Sync Check (Found {issues_count} observations)",
        )
        if issues_count > 0
        else t("✅ فحص مزامنة الجداول الأساسية وقوائم الفحص مع التخطيط والتنفيذ (متزامنة بالكامل)")
    )

    with st.expander(panel_title, expanded=False):
        c1, c2, c3, c4 = st.columns(4)
        c1.metric(t("إدارات بلا قائمة فحص"), len(diag["missing_checklist_depts"]))
        c2.metric(t("إدارات مجدولة خارج المرجع"), len(diag["missing_sched_depts_in_master"]))
        c3.metric(t("خطط/مراجعات غير متزامنة"), len(diag["orphan_plan_keys"]) + len(diag["unsynced_closed_sched"]))
        c4.metric(t("مراجعات CAPA غير متزامنة"), len(diag["unsynced_nc_uks"]))

        if diag["missing_checklist_depts"]:
            st.warning(
                t_fmt(
                    "⚠️ إدارات تفتقر إلى بنود في `dept_checklist` (لن تفتح في شاشة التنفيذ حتى إضافة بنودها): ",
                    "⚠️ Departments missing items in `dept_checklist` (cannot open in Execution until populated): ",
                )
                + "، ".join(f"{f} — {d}" for f, d in diag["missing_checklist_depts"])
            )
        if diag["missing_docs_depts"]:
            st.info(
                t_fmt(
                    "ℹ️ إدارات بدون وثائق في `dept_documents`: ",
                    "ℹ️ Departments without documents in `dept_documents`: ",
                )
                + "، ".join(f"{f} — {d}" for f, d in diag["missing_docs_depts"])
            )
        if diag["unmatched_auditors"]:
            st.warning(
                t_fmt(
                    "⚠️ مراجعون في `audit_schedule` غير مطابقين تماماً في `auditors_team`: ",
                    "⚠️ Auditors in `audit_schedule` not strictly matched in `auditors_team`: ",
                )
                + " | ".join(diag["unmatched_auditors"])
            )
        if diag["missing_sched_depts_in_master"]:
            st.error(
                t_fmt(
                    "❌ إدارات مجدولة في `audit_schedule` غير موجودة في `departments_master`: ",
                    "❌ Scheduled departments in `audit_schedule` missing from `departments_master`: ",
                )
                + "، ".join(f"{f} — {d}" for f, d in diag["missing_sched_depts_in_master"])
            )
        if diag["orphan_plan_keys"] or diag["unsynced_closed_sched"]:
            st.warning(
                t_fmt(
                    f"⚠️ يوجد ({len(diag['orphan_plan_keys'])}) خطة يتيمة في `audit_schedule` و({len(diag['unsynced_closed_sched'])}) مراجعة مغلقة (`CLOSE`) لم تتحدث حالتها في الخطة.",
                    f"⚠️ Found ({len(diag['orphan_plan_keys'])}) orphan plan(s) in `audit_schedule` and ({len(diag['unsynced_closed_sched'])}) closed (`CLOSE`) audit(s) not updated in plan.",
                )
            )
        if diag["unsynced_nc_uks"]:
            st.warning(
                t_fmt(
                    f"⚠️ يوجد ({len(diag['unsynced_nc_uks'])}) مراجعة تحتوي بنود (غير مطابق) في الأرشيف وتحتاج لمزامنة `capa_actions`.",
                    f"⚠️ Found ({len(diag['unsynced_nc_uks'])}) audit(s) with non-compliant items in archive requiring `capa_actions` sync.",
                )
            )

        b1, b2, b3 = st.columns(3)
        with b1:
            if st.button(t("🔄 مزامنة الخطة مع التنفيذ (Plans & Close Status)"), width="stretch", key="sync_plan_exec_btn"):
                if not (has_permission("view_master") or has_permission("edit_master_db")):
                    st.error(t("⛔ غير مصرح لك بتنفيذ المزامنة."))
                    st.stop()
                cur = conn.cursor()
                fixed_plans = 0
                for pk in diag["orphan_plan_keys"]:
                    row_sample = cur.execute(
                        "SELECT factory, plan_year, plan_quarter FROM audit_schedule WHERE plan_key = ? LIMIT 1",
                        (pk,),
                    ).fetchone()
                    if row_sample:
                        cur.execute(
                            """
                            INSERT OR IGNORE INTO audit_plans_master (
                                plan_key, factory, plan_year, plan_quarter, plan_status, created_at
                            ) VALUES (?, ?, ?, ?, 'OPEN', datetime('now', 'localtime'))
                            """,
                            (pk, row_sample["factory"], row_sample["plan_year"], row_sample["plan_quarter"]),
                        )
                        fixed_plans += 1
                fixed_sched = 0
                for sid, hdr in diag["unsynced_closed_sched"]:
                    ad_str = str(hdr.get("audit_date") or "").strip()
                    ad_day = get_arabic_day_name(parse_date_safe(ad_str)) if ad_str else ""
                    cur.execute(
                        """
                        UPDATE audit_schedule
                        SET actual_date = ?, actual_day = ?, status = 'منفذ', unique_key = ?
                        WHERE id = ?
                        """,
                        (ad_str, ad_day, hdr["unique_key"], int(sid)),
                    )
                    fixed_sched += 1
                conn.commit()
                clear_db_cache()
                log_system_event(
                    conn, u_name, u_fname, u_role,
                    action="SYNC_PLAN_EXEC_STATUS",
                    target="audit_plans_master & audit_schedule",
                    details=f"مزامنة رؤوس الخطط ({fixed_plans}) وحالة إغلاق الخطة من التنفيذ ({fixed_sched})",
                )
                st.success(f"✅ تمت المزامنة: {fixed_plans} خطة و{fixed_sched} صف تنفيذ.")
                st.rerun()

        with b2:
            if st.button(t("🔄 مزامنة بنود CAPA من الأرشيف (بدون مسح بيانات)"), width="stretch", key="sync_capa_arch_btn"):
                if not (has_permission("view_master") or has_permission("edit_master_db")):
                    st.error(t("⛔ غير مصرح لك بتنفيذ المزامنة."))
                    st.stop()
                synced_uks = 0
                for uk, _, _ in diag["unsynced_nc_uks"]:
                    hdr = conn.execute(
                        "SELECT factory, department, auditee_name, capa_alt_date FROM audit_headers WHERE unique_key = ?",
                        (uk,),
                    ).fetchone()
                    arch_ncs = conn.execute(
                        "SELECT factory_name, department, clause_ref, question_text, notes, action_number FROM audit_archive WHERE unique_key = ? AND TRIM(COALESCE(verification, '')) = 'غير مطابق'",
                        (uk,),
                    ).fetchall()
                    if not arch_ncs:
                        continue
                    fac = (hdr["factory"] if hdr else arch_ncs[0]["factory_name"]) or ""
                    dept = (hdr["department"] if hdr else arch_ncs[0]["department"]) or ""
                    resp_def = (hdr["auditee_name"] if hdr else "") or ""
                    due_def = (hdr["capa_alt_date"] if hdr else "") or ""
                    nc_items = []
                    for ar in arch_ncs:
                        c_ref = str(ar["clause_ref"] or "").strip()
                        q_txt = str(ar["question_text"] or "").strip()
                        ev_txt = str(ar["notes"] or "").strip()
                        desc = f"{q_txt} — الدلائل: {ev_txt}" if ev_txt else q_txt
                        nc_items.append({
                            "action_number": str(ar["action_number"] or "").strip(),
                            "clause_ref": c_ref,
                            "nc_description": desc,
                            "item_key": f"{clean_text(c_ref)}|{clean_text(q_txt)}",
                        })
                    sync_capa_from_checklist(conn, uk, fac, dept, nc_items, responsible_default=resp_def, due_date_default=due_def)
                    synced_uks += 1
                conn.commit()
                clear_db_cache()
                log_system_event(
                    conn, u_name, u_fname, u_role,
                    action="SYNC_CAPA_FROM_ARCHIVE",
                    target="capa_actions",
                    details=f"مزامنة بنود عدم المطابقة مع capa_actions لعدد ({synced_uks}) مراجعة",
                )
                st.success(f"✅ تمت مزامنة بنود CAPA لعدد ({synced_uks}) مراجعة بأمان.")
                st.rerun()

        with b3:
            if st.button(t("➕ إدراج الإدارات المجدولة الناقصة في المرجع"), width="stretch", key="sync_depts_master_btn", disabled=(not diag["missing_sched_depts_in_master"])):
                if not (has_permission("view_master") or has_permission("edit_master_db")):
                    st.error(t("⛔ غير مصرح لك بتنفيذ المزامنة."))
                    st.stop()
                added_d = 0
                for fac_d, dept_d in diag["missing_sched_depts_in_master"]:
                    conn.execute(
                        "INSERT OR IGNORE INTO departments_master (factory, department, manager_name) VALUES (?, ?, '')",
                        (fac_d, dept_d),
                    )
                    if fac_d:
                        conn.execute("INSERT OR IGNORE INTO factories_master (factory_name, is_active) VALUES (?, 1)", (fac_d,))
                    added_d += 1
                conn.commit()
                clear_db_cache()
                log_system_event(
                    conn, u_name, u_fname, u_role,
                    action="SYNC_MASTER_DEPTS",
                    target="departments_master",
                    details=f"إدراج ({added_d}) إدارة مجدولة ناقصة في الجدول المرجعي للإدارات",
                )
                st.success(f"✅ تم إدراج ({added_d}) إدارة في `departments_master`.")
                st.rerun()


def _get_table_schema(conn, tbl_name: str) -> list[dict]:
    """قراءة أعمدة الجدول ومفاتيحه من SQLite."""
    rows = conn.execute(f'PRAGMA table_info("{tbl_name}")').fetchall()
    return [
        {
            "cid": r[0],
            "name": r[1],
            "type": str(r[2] or "TEXT").upper(),
            "notnull": bool(r[3]),
            "dflt_value": r[4],
            "pk": int(r[5] or 0),
        }
        for r in rows
    ]


def _render_table_crud_studio(conn, u_name: str, u_fname: str, u_role: str, can_edit_db: bool):
    """استوديو استعراض وتعديل وإضافة وحذف سجلات أي جدول في قاعدة البيانات."""
    options_labels = [f"{tbl} — {t(desc)}" for tbl, desc in TABLES_CATALOG]
    with st.container(border=True):
        c_tbl, c_search, c_lim, c_exp = st.columns([2.0, 1.4, 0.9, 1.0], vertical_alignment="bottom")
        with c_tbl:
            table_choice = st.selectbox(t("اختر الجدول:"), options_labels, key="master_tbl_choice")
        tbl_name = table_choice.split(" — ")[0].strip()

        if tbl_name not in ALLOWED_TABLES:
            st.error(t("❌ الجدول المختار غير مسموح بعرضه."))
            return

        with c_lim:
            row_cap_opt = st.selectbox(t("حد العرض:"), ["أحدث 500 سجل", "الكل"], format_func=fmt_tr(), key="master_row_cap")

        schema_cols = _get_table_schema(conn, tbl_name)
        visible_cols = [
            c["name"] for c in schema_cols
            if not (tbl_name == "users_sign" and c["name"] in USERS_HIDDEN_SECRET_COLS)
        ]
        if not visible_cols:
            st.warning(t("لا توجد أعمدة قابلة للعرض."))
            return

        cols_sql = ", ".join(f'"{c}"' for c in visible_cols)
        limit_sql = " LIMIT 500" if row_cap_opt == "أحدث 500 سجل" else ""
        df_view = pd.read_sql_query(f'SELECT rowid AS "_rowid_", {cols_sql} FROM "{tbl_name}" ORDER BY rowid DESC{limit_sql}', conn)

        with c_search:
            search_q = st.text_input(t("بحث سريع داخل الجدول:"), placeholder=t("اكتب كلمة للبحث..."), key="master_search_q")

        df_filtered = df_view.copy()
        if search_q.strip() and not df_filtered.empty:
            q_lower = search_q.strip().lower()
            mask = df_filtered[visible_cols].apply(
                lambda row: row.astype(str).str.lower().str.contains(q_lower, regex=False).any(),
                axis=1,
            )
            df_filtered = df_filtered[mask]

        with c_exp:
            export_df = df_filtered[visible_cols].copy()
            csv_bytes = export_df.to_csv(index=False).encode("utf-8-sig")
            if st.download_button(
                label=t("تصدير CSV"),
                icon=":material/download:",
                data=csv_bytes,
                file_name=f"{tbl_name}_export.csv",
                mime="text/csv",
                width="stretch",
            ):
                log_system_event(
                    conn, u_name, u_fname, u_role,
                    action="EXPORT_MASTER_CSV",
                    target=tbl_name,
                    details=f"تصدير {len(export_df)} سجل من جدول {tbl_name} بصيغة CSV",
                )

    safe_tbl_html = html.escape(tbl_name, quote=True)
    is_dark = get_theme() == "dark"
    bar_bg = "#111827" if is_dark else "#FFFFFF"
    bar_bd = "#334155" if is_dark else "#DCE2EA"
    bar_txt = "#E2E8F0" if is_dark else "#1E293B"
    bar_sub = "#94A3B8" if is_dark else "#64748B"
    bar_hi = "#93C5FD" if is_dark else "#183B63"
    lbl_tbl = t_fmt("الجدول المعروض:", "Displayed Table:")
    lbl_cnt = t_fmt("عدد السجلات المطابقة:", "Matching Records:")
    unit_rec = t_fmt("سجل", "records")
    st.markdown(
        f'<div style="display: flex; justify-content: space-between; align-items: center; background: {bar_bg}; border: 1px solid {bar_bd}; border-radius: 8px; padding: 10px 16px; margin-bottom: 12px;">\n'
        f'<span style="font-size: 13.5px; font-weight: 600; color: {bar_txt};">{lbl_tbl} <code>{safe_tbl_html}</code></span>\n'
        f'<span style="font-size: 13px; font-weight: 600; color: {bar_sub};">{lbl_cnt} <strong style="color:{bar_hi};">{len(df_filtered)}</strong> {unit_rec}</span>\n'
        "</div>",
        unsafe_allow_html=True,
    )

    is_protected_tbl = tbl_name in GOVERNANCE_PROTECTED_TABLES
    edit_unlocked = False
    if can_edit_db:
        with st.container(border=True):
            mode_c1, mode_c2 = st.columns([1.4, 1.8], vertical_alignment="center")
            with mode_c1:
                edit_mode_on = st.toggle(
                    t("تفعيل وضع التعديل والحذف المباشر على الجدول"),
                    value=False,
                    key=f"master_edit_toggle_{tbl_name}",
                )
            with mode_c2:
                if is_protected_tbl and edit_mode_on:
                    edit_unlocked = st.checkbox(
                        t("⚠️ جدول رقابي محمي: أؤكد رغبتي في تعديل/حذف سجلاته (مع لقطة أمان تلقائية)"),
                        value=False,
                        key=f"master_unlock_prot_{tbl_name}",
                    )
                else:
                    edit_unlocked = edit_mode_on

        # --- إضافة سجل جديد في أي جدول ---
        if not is_protected_tbl or edit_unlocked:
            with st.expander(t_fmt(f"➕ إضافة سجل جديد إلى ({tbl_name})", f"➕ Add new record to ({tbl_name})"), icon=":material/add_circle:", expanded=False):
                if tbl_name == "users_sign":
                    st.info(t("ℹ️ لإضافة مستخدم جديد بكلمة مرور وصلاحيات مخصصة، استخدم تبويب (الصلاحيات وسجل التدقيق)."))
                else:
                    factories_opts = get_active_factories(conn, include_inactive=True)
                    with st.form(f"master_add_row_form_{tbl_name}", clear_on_submit=True, border=False):
                        add_vals: dict[str, object] = {}
                        editable_schema = [
                            c for c in schema_cols
                            if not (c["name"] == "id" and c["pk"] == 1 and "INTEGER" in c["type"])
                        ]
                        form_cols = st.columns(2)
                        for idx_c, col_meta in enumerate(editable_schema):
                            cname = col_meta["name"]
                            ctype = col_meta["type"]
                            with form_cols[idx_c % 2]:
                                if cname in ("factory", "factory_name") and factories_opts:
                                    add_vals[cname] = st.selectbox(
                                        cname,
                                        options=[""] + factories_opts + ["الكل"],
                                        index=1 if factories_opts else 0,
                                        key=f"m_add_{tbl_name}_{cname}",
                                    )
                                elif "INT" in ctype:
                                    def_int = 1 if cname == "is_active" else 0
                                    add_vals[cname] = st.number_input(cname, value=def_int, step=1, key=f"m_add_{tbl_name}_{cname}")
                                else:
                                    add_vals[cname] = st.text_input(cname, value="", key=f"m_add_{tbl_name}_{cname}")

                        if st.form_submit_button(t("💾 حفظ السجل الجديد"), type="primary", width="stretch"):
                            if not has_permission("edit_master_db"):
                                st.error(t("⛔ غير مصرح لك بتعديل قاعدة البيانات."))
                            else:
                                try:
                                    col_names_ins = []
                                    col_vals_ins = []
                                    for c_k, c_v in add_vals.items():
                                        if isinstance(c_v, str) and not c_v.strip():
                                            c_meta = next((x for x in editable_schema if x["name"] == c_k), None)
                                            if c_meta and c_meta["dflt_value"] is not None and not c_meta["notnull"]:
                                                continue
                                        col_names_ins.append(f'"{c_k}"')
                                        col_vals_ins.append(c_v.strip() if isinstance(c_v, str) else c_v)

                                    placeholders = ", ".join(["?"] * len(col_names_ins))
                                    cols_joined = ", ".join(col_names_ins)
                                    conn.execute(f'INSERT INTO "{tbl_name}" ({cols_joined}) VALUES ({placeholders})', tuple(col_vals_ins))
                                    conn.commit()
                                    clear_db_cache()
                                    log_system_event(
                                        conn, u_name, u_fname, u_role,
                                        action="MASTER_DB_INSERT",
                                        target=tbl_name,
                                        details=f"إضافة سجل جديد في {tbl_name}: {dict(zip([x.strip('\"') for x in col_names_ins], col_vals_ins))}",
                                    )
                                    st.success(t("✅ تم إدراج السجل الجديد بنجاح."))
                                    st.rerun()
                                except Exception as ins_ex:
                                    st.error(f"❌ تعذر إضافة السجل: {ins_ex}")
    else:
        edit_mode_on = False

    # --- عرض أو تعديل الجدول ---
    with st.container(border=True):
        page_df, page_num, _, _, _ = render_table_pagination(df_filtered, f"master_tbl_{tbl_name}", default_page_size=25)

        if can_edit_db and edit_mode_on and edit_unlocked and not page_df.empty:
            st.caption(t("✏️ عدّل الخلايا مباشرة ثم اضغط (حفظ التعديلات). لتحديد صفوف للحذف علّم خانة `حذف` في بداية الصف."))
            editor_df = page_df.copy()
            editor_df.insert(0, "_delete_", False)

            col_cfg: dict = {
                "_rowid_": None,
                "_delete_": st.column_config.CheckboxColumn(t("حذف"), default=False),
            }
            if "id" in editor_df.columns:
                col_cfg["id"] = st.column_config.NumberColumn("id", disabled=True)
            if tbl_name == "users_sign":
                for ro_col in ("username", "role", "scope_mode", "allowed_factories_json", "allowed_departments_json"):
                    if ro_col in editor_df.columns:
                        col_cfg[ro_col] = st.column_config.TextColumn(ro_col, disabled=True)

            factories_opts_ed = get_active_factories(conn, include_inactive=True)
            for fc in ("factory", "factory_name"):
                if fc in editor_df.columns and factories_opts_ed:
                    existing_vals_fc = [str(v).strip() for v in editor_df[fc].dropna().unique() if str(v).strip()]
                    opts_fc = sorted(set(factories_opts_ed) | set(existing_vals_fc) | {"الكل", ""})
                    col_cfg[fc] = st.column_config.SelectboxColumn(fc, options=opts_fc)

            edited_df = st.data_editor(
                editor_df,
                column_config=col_cfg,
                hide_index=True,
                width="stretch",
                alt=f"محرر جدول {tbl_name}",
                key=f"master_data_editor_{tbl_name}_{page_num}",
            )

            # حساب التغييرات والحذوفات
            changed_rows = []
            delete_rowids = []
            orig_by_rowid = editor_df.set_index("_rowid_").to_dict("index")
            for _, erow in edited_df.iterrows():
                rid = int(erow["_rowid_"])
                if bool(erow.get("_delete_", False)):
                    delete_rowids.append(rid)
                    continue
                orig = orig_by_rowid.get(rid, {})
                row_diffs = {}
                for col_c in visible_cols:
                    if col_c == "id":
                        continue
                    v_new = erow.get(col_c)
                    v_old = orig.get(col_c)
                    s_new = "" if pd.isna(v_new) else str(v_new)
                    s_old = "" if pd.isna(v_old) else str(v_old)
                    if s_new != s_old:
                        row_diffs[col_c] = (None if pd.isna(v_new) else v_new)
                if row_diffs:
                    changed_rows.append((rid, row_diffs))

            sc_1, sc_2, sc_3 = st.columns([1.4, 1.4, 1.2], vertical_alignment="center")
            with sc_1:
                st.info(t_fmt(
                    f"صفوف معدّلة: {len(changed_rows)} | صفوف محددة للحذف: {len(delete_rowids)}",
                    f"Modified: {len(changed_rows)} | Marked for deletion: {len(delete_rowids)}",
                ))
            with sc_2:
                confirm_del_chk = True
                if delete_rowids:
                    confirm_del_chk = st.checkbox(
                        t_fmt(f"أؤكد حذف ({len(delete_rowids)}) صف نهائياً", f"Confirm deleting ({len(delete_rowids)}) row(s)"),
                        value=False,
                        key=f"master_conf_del_{tbl_name}_{page_num}",
                    )
            with sc_3:
                save_disabled = (not changed_rows and not delete_rowids) or (bool(delete_rowids) and not confirm_del_chk)
                if st.button(
                    t("💾 حفظ التعديلات في قاعدة البيانات"),
                    type="primary",
                    width="stretch",
                    disabled=save_disabled,
                    key=f"master_save_edits_{tbl_name}_{page_num}",
                ):
                    if not has_permission("edit_master_db"):
                        st.error(t("⛔ غير مصرح لك بتعديل قاعدة البيانات."))
                    else:
                        snap_path = create_point_in_time_snapshot(label=f"edit_{tbl_name}")
                        try:
                            for rid, diffs in changed_rows:
                                set_clause = ", ".join(f'"{k}" = ?' for k in diffs.keys())
                                vals = [v.item() if hasattr(v, "item") else v for v in diffs.values()]
                                vals.append(rid)
                                conn.execute(f'UPDATE "{tbl_name}" SET {set_clause} WHERE rowid = ?', tuple(vals))
                            for rid in delete_rowids:
                                conn.execute(f'DELETE FROM "{tbl_name}" WHERE rowid = ?', (rid,))
                            conn.commit()
                            clear_db_cache()
                            log_system_event(
                                conn, u_name, u_fname, u_role,
                                action="MASTER_DB_EDIT",
                                target=tbl_name,
                                details=f"تعديل ({len(changed_rows)}) صف وحذف ({len(delete_rowids)}) صف في {tbl_name} | Snapshot={os.path.basename(snap_path or '')}",
                            )
                            sys_logger.info(f"MASTER_DB_EDIT: table={tbl_name} updated={len(changed_rows)} deleted={len(delete_rowids)} by={u_name}")
                            st.success(t("✅ تم حفظ التعديلات بنجاح مع إنشاء لقطة احتياطية قبل الحفظ."))
                            st.rerun()
                        except Exception as ed_ex:
                            conn.rollback()
                            st.error(f"❌ تعذر حفظ التعديلات: {ed_ex}")
        else:
            df_clean = page_df[visible_cols].copy().fillna("—")
            for col in df_clean.columns:
                df_clean[col] = df_clean[col].apply(lambda v: "—" if str(v).strip() in ("", "None", "nan", "NaT") else v)

            code_cols = {
                "username", "plan_key", "unique_key", "clause_ref", "doc_code", "audit_number",
                "action_number", "form_code", "role_key", "role", "payload_hash", "signature_image_path",
                "phone", "email", "factory_code",
            }
            date_cols = {
                "planned_date", "actual_date", "audit_date", "signed_date", "signed_at",
                "created_at", "approved_at", "locked_until", "due_date", "closed_at", "event_time", "updated_at",
            }
            status_cols = {"verification", "status", "plan_status", "workflow_status", "is_active"}
            wide_cols = {"question_text", "audit_notes", "details", "description", "root_cause", "corrective_action", "doc_title", "default_evidence"}

            master_cols = []
            for col_name in df_clean.columns:
                cl = str(col_name).lower().strip()
                if cl == "id":
                    spec = {"key": col_name, "label": col_name, "kind": "index", "align": "center"}
                elif cl in status_cols:
                    spec = {"key": col_name, "label": col_name, "kind": "status", "align": "center", "translate": True}
                elif cl in code_cols:
                    spec = {"key": col_name, "label": col_name, "kind": "code"}
                elif cl in date_cols:
                    spec = {"key": col_name, "label": col_name, "kind": "date", "align": "center"}
                elif cl in wide_cols:
                    spec = {"key": col_name, "label": col_name, "kind": "text", "min_width": "220px"}
                else:
                    spec = {"key": col_name, "label": col_name, "kind": "text"}
                master_cols.append(spec)

            render_enterprise_html_table(
                df_clean,
                master_cols,
                aria_label=tbl_name,
                empty_message=t("لا توجد سجلات مطابقة في هذا الجدول."),
            )


def _render_factories_hub(conn, u_name: str, u_fname: str, u_role: str, can_edit_db: bool, can_import: bool):
    """إدارة المصانع المفتوحة (إضافة أي عدد من المصانع، إعادة التسمية المتزامنة، والاستنساخ)."""
    fac_df = pd.read_sql_query(
        "SELECT id, factory_code, factory_name, factory_name_en, is_active, notes, created_at FROM factories_master ORDER BY id ASC",
        conn,
    )

    with st.container(border=True):
        render_enterprise_section_heading(t("المصانع والمواقع المسجلة حالياً (مفتوحة بلا حد أقصى)"))
        if not fac_df.empty:
            disp_f = fac_df.copy()
            disp_f["status_lbl"] = disp_f["is_active"].apply(lambda x: t("✅ نشط") if int(x or 0) == 1 else t("⛔ معطل"))
            # حساب إحصاءات كل مصنع
            dept_cnt_map = dict(conn.execute("SELECT factory, COUNT(*) FROM departments_master GROUP BY factory").fetchall())
            chk_cnt_map = dict(conn.execute("SELECT factory, COUNT(*) FROM dept_checklist GROUP BY factory").fetchall())
            doc_cnt_map = dict(conn.execute("SELECT factory, COUNT(*) FROM dept_documents GROUP BY factory").fetchall())
            sched_cnt_map = dict(conn.execute("SELECT factory, COUNT(*) FROM audit_schedule GROUP BY factory").fetchall())
            disp_f["depts_cnt"] = disp_f["factory_name"].map(lambda n: dept_cnt_map.get(n, 0))
            disp_f["docs_cnt"] = disp_f["factory_name"].map(lambda n: doc_cnt_map.get(n, 0))
            disp_f["chk_cnt"] = disp_f["factory_name"].map(lambda n: chk_cnt_map.get(n, 0))
            disp_f["sched_cnt"] = disp_f["factory_name"].map(lambda n: sched_cnt_map.get(n, 0))

            render_enterprise_html_table(
                disp_f,
                [
                    {"key": "id", "label": "id", "kind": "index", "align": "center"},
                    {"key": "factory_code", "label": t("الكود"), "kind": "code", "align": "center"},
                    {"key": "factory_name", "label": t("اسم المصنع"), "kind": "strong", "min_width": "140px"},
                    {"key": "factory_name_en", "label": t("الاسم بالإنجليزية"), "kind": "text"},
                    {"key": "depts_cnt", "label": t("الإدارات"), "kind": "index", "align": "center"},
                    {"key": "docs_cnt", "label": t("الوثائق"), "kind": "index", "align": "center"},
                    {"key": "chk_cnt", "label": t("بنود الفحص"), "kind": "index", "align": "center"},
                    {"key": "sched_cnt", "label": t("المراجعات"), "kind": "index", "align": "center"},
                    {"key": "status_lbl", "label": t("الحالة"), "kind": "status", "align": "center"},
                ],
                aria_label=t("جدول المصانع المسجلة"),
            )
        else:
            st.info(t("لا توجد مصانع مسجلة بعد."))

    if can_edit_db:
        fc_add, fc_ed = st.columns(2, gap="medium")
        with fc_add:
            with st.container(border=True):
                render_enterprise_section_heading(t("إضافة مصنع جديد (أو مصنع تحت الإنشاء)"))
                with st.form("add_factory_form", clear_on_submit=True, border=False):
                    fa1, fa2 = st.columns([0.8, 1.4])
                    with fa1:
                        new_f_code = st.text_input(t("كود المصنع:"), placeholder="FAC-02")
                    with fa2:
                        new_f_name = st.text_input(t("اسم المصنع بالعربية (*):"), placeholder="مثال: باك لاين / مصنع الكرتون")
                    new_f_en = st.text_input(t("اسم المصنع بالإنجليزية (اختياري):"), placeholder="Pack Line")
                    new_f_notes = st.text_input(t("ملاحظات (مثلاً: تحت الإنشاء / الافتتاح Q1):"))
                    if st.form_submit_button(t("➕ تسجيل المصنع الجديد"), type="primary", width="stretch"):
                        fn_c = clean_text(new_f_name)
                        if not fn_c or fn_c.lower() in ("الكل", "all"):
                            st.error(t("❌ يرجى إدخال اسم مصنع صحيح."))
                        else:
                            exists = conn.execute(
                                "SELECT id FROM factories_master WHERE LOWER(TRIM(factory_name)) = LOWER(?) LIMIT 1",
                                (fn_c,),
                            ).fetchone()
                            if exists:
                                st.error(t("❌ هذا المصنع مسجل بالفعل."))
                            else:
                                conn.execute(
                                    """
                                    INSERT INTO factories_master (factory_code, factory_name, factory_name_en, is_active, notes)
                                    VALUES (?, ?, ?, 1, ?)
                                    """,
                                    (new_f_code.strip(), fn_c, new_f_en.strip(), new_f_notes.strip()),
                                )
                                conn.commit()
                                clear_db_cache()
                                log_system_event(
                                    conn, u_name, u_fname, u_role,
                                    action="CREATE_FACTORY", target="factories_master",
                                    details=f"إضافة مصنع جديد: {fn_c} ({new_f_code.strip()})",
                                )
                                st.success(t_fmt(f"✅ تم تسجيل المصنع ({fn_c}) وأصبح متاحاً في كل شاشات النظام.", f"✅ Plant ({fn_c}) created."))
                                st.rerun()

        with fc_ed:
            with st.container(border=True):
                render_enterprise_section_heading(t("تعديل مصنع قائم أو إعادة تسميته بأمان"))
                if not fac_df.empty:
                    f_opts = {f"[{r['id']}] {r['factory_name']}": dict(r) for _, r in fac_df.iterrows()}
                    sel_f_lbl = st.selectbox(t("اختر المصنع:"), list(f_opts.keys()), key="fac_ed_sel")
                    f_row = f_opts[sel_f_lbl]
                    fid = int(f_row["id"])
                    old_fname = str(f_row["factory_name"] or "").strip()

                    fe1, fe2 = st.columns([0.8, 1.4])
                    with fe1:
                        ed_f_code = st.text_input(t("كود المصنع:"), value=str(f_row.get("factory_code") or ""), key=f"fac_ed_code_{fid}")
                    with fe2:
                        ed_f_name = st.text_input(t("اسم المصنع:"), value=old_fname, key=f"fac_ed_name_{fid}")
                    ed_f_en = st.text_input(t("الاسم بالإنجليزية:"), value=str(f_row.get("factory_name_en") or ""), key=f"fac_ed_en_{fid}")
                    ed_f_notes = st.text_input(t("ملاحظات:"), value=str(f_row.get("notes") or ""), key=f"fac_ed_notes_{fid}")
                    ed_f_act = st.checkbox(t("المصنع نشط (يظهر في شاشات التخطيط والتنفيذ)"), value=bool(int(f_row.get("is_active") or 0) == 1), key=f"fac_ed_act_{fid}")

                    if st.button(t("💾 حفظ تعديلات المصنع"), type="primary", width="stretch", key=f"fac_ed_save_{fid}"):
                        new_fn = clean_text(ed_f_name)
                        if not new_fn:
                            st.error(t("❌ اسم المصنع لا يمكن أن يكون فارغاً."))
                        else:
                            create_point_in_time_snapshot(label="edit_factory")
                            conn.execute(
                                """
                                UPDATE factories_master
                                SET factory_code = ?, factory_name = ?, factory_name_en = ?, is_active = ?, notes = ?
                                WHERE id = ?
                                """,
                                (ed_f_code.strip(), new_fn, ed_f_en.strip(), 1 if ed_f_act else 0, ed_f_notes.strip(), fid),
                            )
                            if new_fn != old_fname:
                                for tbl_ref, col_ref in (
                                    ("departments_master", "factory"),
                                    ("dept_documents", "factory"),
                                    ("dept_checklist", "factory"),
                                    ("auditors_team", "factory"),
                                    ("audit_schedule", "factory"),
                                    ("audit_plans_master", "factory"),
                                    ("audit_headers", "factory"),
                                    ("capa_actions", "factory"),
                                    ("audit_archive", "factory_name"),
                                ):
                                    conn.execute(f'UPDATE "{tbl_ref}" SET "{col_ref}" = ? WHERE TRIM(COALESCE("{col_ref}", "")) = ?', (new_fn, old_fname))
                            conn.commit()
                            clear_db_cache()
                            log_system_event(
                                conn, u_name, u_fname, u_role,
                                action="UPDATE_FACTORY", target=f"factories_master:{fid}",
                                details=f"تحديث المصنع ({old_fname} -> {new_fn}) | نشط={ed_f_act}",
                            )
                            st.success(t("✅ تم تحديث بيانات المصنع ومزامنة اسمه في جميع الجداول."))
                            st.rerun()

    # --- معالج الاستنساخ الاختياري من مصنع قائم ---
    if can_import and len(fac_df) >= 2:
        with st.expander(t("🧬 استنساخ بيانات هيكلية اختيارية من مصنع قائم إلى مصنع جديد"), icon=":material/content_copy:", expanded=False):
            fac_names_all = fac_df["factory_name"].tolist()
            cl1, cl2 = st.columns(2)
            with cl1:
                src_fac = st.selectbox(t("المصنع المصدر (نسخ منه):"), fac_names_all, key="clone_src_fac")
            with cl2:
                tgt_candidates = [f for f in fac_names_all if f != src_fac]
                tgt_fac = st.selectbox(t("المصنع الهدف (نسخ إليه):"), tgt_candidates, key="clone_tgt_fac")

            cl_o1, cl_o2, cl_o3 = st.columns(3)
            with cl_o1:
                cp_depts = st.checkbox(t("نسخ الإدارات (departments_master)"), value=True, key="clone_depts")
            with cl_o2:
                cp_docs = st.checkbox(t("نسخ الوثائق (dept_documents)"), value=False, key="clone_docs")
            with cl_o3:
                cp_chk = st.checkbox(t("نسخ قوائم الفحص (dept_checklist)"), value=False, key="clone_chk")

            rp1, rp2 = st.columns(2)
            with rp1:
                old_prefix = st.text_input(t("استبدال بادئة كود الوثائق من (اختياري):"), placeholder="IMP-", key="clone_old_pref")
            with rp2:
                new_prefix = st.text_input(t("إلى البادئة الجديدة (اختياري):"), placeholder="PKL-", key="clone_new_pref")

            if st.button(t("🚀 تنفيذ الاستنساخ للمصنع الهدف"), type="primary", key="clone_exec_btn"):
                create_point_in_time_snapshot(label="clone_factory")
                copied_counts = {"depts": 0, "docs": 0, "chk": 0}
                op_c = old_prefix.strip()
                np_c = new_prefix.strip()

                def _swap_prefix(code_val: str) -> str:
                    s = str(code_val or "").strip()
                    if op_c and np_c and s.startswith(op_c):
                        return np_c + s[len(op_c):]
                    return s

                if cp_depts:
                    rows_d = conn.execute("SELECT department, manager_name, email FROM departments_master WHERE factory = ?", (src_fac,)).fetchall()
                    for r in rows_d:
                        cur_i = conn.execute(
                            "INSERT OR IGNORE INTO departments_master (factory, department, manager_name, email) VALUES (?, ?, ?, ?)",
                            (tgt_fac, r["department"], r["manager_name"] or "", r["email"] or ""),
                        )
                        if cur_i.rowcount:
                            copied_counts["depts"] += 1
                if cp_docs:
                    rows_doc = conn.execute("SELECT department, doc_title, doc_code, issue_no, rev_no FROM dept_documents WHERE factory = ?", (src_fac,)).fetchall()
                    for r in rows_doc:
                        conn.execute(
                            "INSERT INTO dept_documents (factory, department, doc_title, doc_code, issue_no, rev_no) VALUES (?, ?, ?, ?, ?, ?)",
                            (tgt_fac, r["department"], r["doc_title"], _swap_prefix(r["doc_code"]), r["issue_no"] or "1", r["rev_no"] or "0"),
                        )
                        copied_counts["docs"] += 1
                if cp_chk:
                    rows_chk = conn.execute("SELECT department, doc_code, question_text, default_evidence FROM dept_checklist WHERE factory = ?", (src_fac,)).fetchall()
                    for r in rows_chk:
                        conn.execute(
                            "INSERT INTO dept_checklist (factory, department, doc_code, question_text, default_evidence) VALUES (?, ?, ?, ?, ?)",
                            (tgt_fac, r["department"], _swap_prefix(r["doc_code"]), r["question_text"], r["default_evidence"] or ""),
                        )
                        copied_counts["chk"] += 1
                conn.commit()
                clear_db_cache()
                log_system_event(
                    conn, u_name, u_fname, u_role,
                    action="CLONE_FACTORY_DATA", target=tgt_fac,
                    details=f"استنساخ من ({src_fac}) إلى ({tgt_fac}): إدارات={copied_counts['depts']}, وثائق={copied_counts['docs']}, بنود={copied_counts['chk']}",
                )
                st.success(t_fmt(
                    f"✅ تم الاستنساخ بنجاح: إدارات ({copied_counts['depts']})، وثائق ({copied_counts['docs']})، بنود فحص ({copied_counts['chk']}).",
                    f"✅ Cloned: depts={copied_counts['depts']}, docs={copied_counts['docs']}, checklist={copied_counts['chk']}.",
                ))
                st.rerun()


def _build_excel_template_bytes(schema_key: str) -> bytes:
    meta = BULK_IMPORT_SCHEMAS[schema_key]
    df_tpl = pd.DataFrame(meta["sample"], columns=meta["cols"])
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df_tpl.to_excel(writer, index=False, sheet_name=schema_key[:31])
    return buf.getvalue()


def _render_bulk_import_wizard(conn, u_name: str, u_fname: str, u_role: str):
    """معالج استيراد بيانات المصانع الجديدة من ملفات Excel أو CSV مع التحقق والمعاينة قبل الحفظ."""
    with st.container(border=True):
        render_enterprise_section_heading(t("معالج استيراد بيانات المصانع من Excel / CSV"))
        st.caption(t("اختر نوع البيانات، حمّل قالب Excel الجاهز، عبّئه ببيانات المصنع الجديد، ثم ارفعه للمعاينة والاعتماد."))

        schema_keys = list(BULK_IMPORT_SCHEMAS.keys())
        sel_schema = st.selectbox(
            t("الجدول المستهدف للاستيراد:"),
            options=schema_keys,
            format_func=lambda k: t(BULK_IMPORT_SCHEMAS[k]["label"]),
            key="imp_target_table",
        )
        meta = BULK_IMPORT_SCHEMAS[sel_schema]
        factories_list = get_active_factories(conn, include_inactive=True)

        ic1, ic2, ic3 = st.columns([1.2, 1.2, 1.0], vertical_alignment="bottom")
        with ic1:
            override_fac = st.selectbox(
                t("تعيين المصنع تلقائياً (لو غير مكتوب في الملف أو لتوحيده):"),
                options=[t("استخدام عمود factory الموجود بالملف")] + factories_list,
                key="imp_override_factory",
            )
        with ic2:
            dup_mode = st.selectbox(
                t("عند وجود تكرار أو صفوف موجودة:"),
                options=["append_skip_dups", "append_all"],
                format_func=lambda m: t("تجاهل السجلات المكررة (آمن)") if m == "append_skip_dups" else t("إدراج جميع الصفوف كما هي"),
                key="imp_dup_mode",
            )
        with ic3:
            st.download_button(
                t("📥 تحميل قالب Excel جاهز"),
                data=_build_excel_template_bytes(sel_schema),
                file_name=f"template_{sel_schema}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                width="stretch",
            )

        up_file = st.file_uploader(
            t("ارفع ملف البيانات (.xlsx / .xlsm / .csv):"),
            type=["xlsx", "xlsm", "csv"],
            key=f"imp_uploader_{sel_schema}",
        )

        if up_file is not None:
            try:
                fname_l = up_file.name.lower()
                if fname_l.endswith(".csv"):
                    df_in = pd.read_csv(up_file, dtype=str).fillna("")
                else:
                    xl = pd.ExcelFile(up_file, engine="openpyxl")
                    sel_sheet = xl.sheet_names[0]
                    if len(xl.sheet_names) > 1:
                        sel_sheet = st.selectbox(t("اختر الورقة (Sheet) داخل ملف الإكسيل:"), xl.sheet_names, key="imp_sheet_sel")
                    df_in = pd.read_excel(xl, sheet_name=sel_sheet, dtype=str).fillna("")
            except Exception as rd_ex:
                st.error(f"❌ تعذر قراءة الملف: {rd_ex}")
                return

            df_in.columns = [str(c).strip() for c in df_in.columns]
            missing_req = [c for c in meta["required"] if c not in df_in.columns]
            if missing_req:
                st.error(t_fmt(
                    f"❌ الأعمدة الإلزامية التالية غير موجودة في الملف: {', '.join(missing_req)}. المطلوب: {', '.join(meta['cols'])}",
                    f"❌ Missing required columns: {', '.join(missing_req)}",
                ))
                return

            # تهيئة الأعمدة المسموحة وتطبيق المصنع المختار إن وجد
            clean_df = pd.DataFrame()
            for col in meta["cols"]:
                if col in df_in.columns:
                    clean_df[col] = df_in[col].astype(str).apply(lambda x: x.strip())
                else:
                    clean_df[col] = ""

            if override_fac != t("استخدام عمود factory الموجود بالملف"):
                clean_df["factory"] = override_fac

            # حذف الصفوف الفارغة تماماً في الحقول الإلزامية
            for req_c in meta["required"]:
                clean_df = clean_df[clean_df[req_c].astype(str).str.strip() != ""]

            st.markdown(f"**{t('معاينة البيانات الجاهزة للاستيراد')} ({len(clean_df)} {t('سجل')}):**")
            st.dataframe(clean_df.head(50), hide_index=True, width="stretch", alt=f"معاينة استيراد {sel_schema}")

            if not clean_df.empty and st.button(t("🚀 اعتماد واستيراد البيانات إلى قاعدة البيانات"), type="primary", width="stretch", key="imp_commit_btn"):
                if not has_permission("import_bulk_data"):
                    st.error(t("⛔ غير مصرح لك باستيراد البيانات."))
                    return
                create_point_in_time_snapshot(label=f"import_{sel_schema}")
                inserted = 0
                skipped = 0
                try:
                    # التأكد من تسجيل أي مصنع جديد وارد في factories_master تلقائياً
                    if "factory" in clean_df.columns:
                        for f_val in clean_df["factory"].unique():
                            fv_c = clean_text(f_val)
                            if fv_c and fv_c.lower() not in ("الكل", "all"):
                                conn.execute("INSERT OR IGNORE INTO factories_master (factory_name, is_active) VALUES (?, 1)", (fv_c,))

                    for _, row in clean_df.iterrows():
                        rdict = {c: row[c] for c in meta["cols"]}
                        if sel_schema == "departments_master":
                            cur_i = conn.execute(
                                "INSERT OR IGNORE INTO departments_master (factory, department, manager_name, email) VALUES (?, ?, ?, ?)",
                                (rdict["factory"], rdict["department"], rdict["manager_name"], rdict["email"]),
                            )
                            if cur_i.rowcount:
                                inserted += 1
                            else:
                                skipped += 1
                        elif sel_schema == "dept_documents":
                            if dup_mode == "append_skip_dups":
                                dup = conn.execute(
                                    "SELECT id FROM dept_documents WHERE factory = ? AND department = ? AND doc_title = ? AND COALESCE(doc_code, '') = ? LIMIT 1",
                                    (rdict["factory"], rdict["department"], rdict["doc_title"], rdict["doc_code"]),
                                ).fetchone()
                                if dup:
                                    skipped += 1
                                    continue
                            conn.execute(
                                "INSERT INTO dept_documents (factory, department, doc_title, doc_code, issue_no, rev_no) VALUES (?, ?, ?, ?, ?, ?)",
                                (rdict["factory"], rdict["department"], rdict["doc_title"], rdict["doc_code"], rdict["issue_no"] or "1", rdict["rev_no"] or "0"),
                            )
                            inserted += 1
                        elif sel_schema == "dept_checklist":
                            if dup_mode == "append_skip_dups":
                                dup = conn.execute(
                                    "SELECT id FROM dept_checklist WHERE factory = ? AND department = ? AND question_text = ? LIMIT 1",
                                    (rdict["factory"], rdict["department"], rdict["question_text"]),
                                ).fetchone()
                                if dup:
                                    skipped += 1
                                    continue
                            conn.execute(
                                "INSERT INTO dept_checklist (factory, department, doc_code, question_text, default_evidence) VALUES (?, ?, ?, ?, ?)",
                                (rdict["factory"], rdict["department"], rdict["doc_code"], rdict["question_text"], rdict["default_evidence"]),
                            )
                            inserted += 1
                        elif sel_schema == "auditors_team":
                            if dup_mode == "append_skip_dups":
                                dup = conn.execute(
                                    "SELECT id FROM auditors_team WHERE LOWER(TRIM(full_name)) = LOWER(?) LIMIT 1",
                                    (rdict["full_name"],),
                                ).fetchone()
                                if dup:
                                    skipped += 1
                                    continue
                            conn.execute(
                                """
                                INSERT INTO auditors_team (
                                    factory, full_name, emp_code, job_title, auditor_dept, team_role, qualification_degree, qualification_status
                                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                                """,
                                (
                                    rdict["factory"], rdict["full_name"], rdict["emp_code"], rdict["job_title"],
                                    rdict["auditor_dept"], rdict["team_role"] or "عضو", rdict["qualification_degree"], rdict["qualification_status"] or "مؤهل",
                                ),
                            )
                            inserted += 1
                        elif sel_schema == "audit_schedule":
                            p_dt_str = str(rdict["planned_date"] or "")[:10]
                            p_parsed = parse_date_safe(p_dt_str)
                            p_day = get_arabic_day_name(p_parsed) if p_parsed else ""
                            yr_v = int(rdict["plan_year"]) if str(rdict["plan_year"]).isdigit() else (p_parsed.year if p_parsed else 2026)
                            qt_v = rdict["plan_quarter"] or "الربع الثالث (Q3)"
                            q_code_m = re.search(r"Q[1-4]", qt_v.upper())
                            q_tag = q_code_m.group(0) if q_code_m else "Q1"
                            pk_v = f"{rdict['factory']}_{yr_v}_{q_tag}"
                            conn.execute(
                                """
                                INSERT OR IGNORE INTO audit_plans_master (plan_key, factory, plan_year, plan_quarter, plan_status, created_at)
                                VALUES (?, ?, ?, ?, 'OPEN', datetime('now', 'localtime'))
                                """,
                                (pk_v, rdict["factory"], yr_v, qt_v),
                            )
                            conn.execute(
                                """
                                INSERT INTO audit_schedule (
                                    factory, department, auditor_name, auditor_dept, audit_number,
                                    planned_day, planned_date, status, plan_year, plan_quarter, plan_key
                                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'مخطط', ?, ?, ?)
                                """,
                                (rdict["factory"], rdict["department"], rdict["auditor_name"], rdict["auditor_dept"], rdict["audit_number"], p_day, p_dt_str, yr_v, qt_v, pk_v),
                            )
                            inserted += 1

                    conn.commit()
                    clear_db_cache()
                    log_system_event(
                        conn, u_name, u_fname, u_role,
                        action="BULK_IMPORT_EXCEL", target=sel_schema,
                        details=f"استيراد مجمع إلى {sel_schema}: أضيف ({inserted})، تم تخطي المكرر ({skipped})",
                    )
                    st.success(t_fmt(
                        f"✅ تم الاستيراد بنجاح: أُضيف ({inserted}) سجل، وتُخطي ({skipped}) سجل مكرر.",
                        f"✅ Import complete: {inserted} inserted, {skipped} skipped.",
                    ))
                    st.rerun()
                except Exception as imp_ex:
                    conn.rollback()
                    st.error(f"❌ فشل الاستيراد وتم التراجع: {imp_ex}")


def _is_readonly_sql(sql_txt: str) -> bool:
    stripped = re.sub(r"/\*.*?\*/", " ", sql_txt, flags=re.S)
    stripped = re.sub(r"--[^\n]*", " ", stripped).strip().upper()
    first_word = stripped.split()[0] if stripped.split() else ""
    return first_word in ("SELECT", "PRAGMA", "EXPLAIN", "WITH")


def _render_sql_console(conn, curr_u: dict, u_name: str, u_fname: str, u_role: str):
    """وحدة تنفيذ SQL المتقدمة لمدير النظام مع تأكيد PIN ولقطة أمان تلقائية عند أي تعديل."""
    with st.container(border=True):
        render_enterprise_section_heading(t("SQL Console المتقدم — تنفيذ استعلامات مباشرة على قاعدة البيانات"))
        st.warning(t("⚠️ تنبيه أمان: الاستعلامات التعديلية (INSERT / UPDATE / DELETE / ALTER) تتطلب إدخال رمز PIN الخاص بك وتُنشئ لقطة احتياطية تلقائية قبل التنفيذ."))

        quick_queries = {
            "— اختر استعلاماً جاهزاً (اختياري) —": "",
            "عرض جميع الجداول وعدد صفوفها": "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name;",
            "إحصاءات الإدارات والبنود حسب المصنع": "SELECT f.factory_name, COUNT(DISTINCT d.id) AS depts, COUNT(DISTINCT c.id) AS checklist_items FROM factories_master f LEFT JOIN departments_master d ON d.factory = f.factory_name LEFT JOIN dept_checklist c ON c.factory = f.factory_name GROUP BY f.factory_name;",
            "المراجعات المفتوحة والمغلقة": "SELECT factory, workflow_status, COUNT(*) AS cnt FROM audit_headers GROUP BY factory, workflow_status;",
        }
        sel_q_tpl = st.selectbox(t("قوالب استعلام سريعة:"), list(quick_queries.keys()), key="sql_tpl_sel")
        if sel_q_tpl and quick_queries[sel_q_tpl]:
            st.session_state["sql_console_input"] = quick_queries[sel_q_tpl]

        sql_input = st.text_area(
            t("أدخل أمر SQL:"),
            height=150,
            placeholder="SELECT * FROM factories_master;",
            key="sql_console_input",
        )

        is_ro = _is_readonly_sql(sql_input)
        pin_in = ""
        if sql_input.strip() and not is_ro:
            pin_in = st.text_input(
                t("أدخل الرمز السري (PIN) لتأكيد تنفيذ أمر التعديل:"),
                type="password",
                key="sql_console_pin",
            )

        if st.button(t("▶️ تنفيذ أمر SQL"), type="primary", key="sql_console_run_btn"):
            q_clean = sql_input.strip()
            if not q_clean:
                st.error(t("❌ يرجى كتابة أمر SQL أولاً."))
            elif is_ro:
                try:
                    cur = conn.execute(q_clean)
                    rows = cur.fetchall()
                    cols = [d[0] for d in cur.description] if cur.description else []
                    res_df = pd.DataFrame([dict(r) for r in rows], columns=cols) if cols else pd.DataFrame()
                    st.success(t_fmt(f"✅ تم التنفيذ بنجاح — عدد النتائج: {len(res_df)}", f"✅ Query executed — {len(res_df)} rows"))
                    if not res_df.empty:
                        st.dataframe(res_df, hide_index=True, width="stretch", alt="نتائج استعلام SQL")
                        st.download_button(
                            t("تصدير النتيجة CSV"),
                            data=res_df.to_csv(index=False).encode("utf-8-sig"),
                            file_name="sql_result.csv",
                            mime="text/csv",
                        )
                    log_system_event(conn, u_name, u_fname, u_role, action="SQL_CONSOLE_READ", target="sqlite", details=q_clean[:300])
                except Exception as sql_ex:
                    st.error(f"❌ خطأ في الاستعلام: {sql_ex}")
            else:
                if not has_permission("run_sql_console"):
                    st.error(t("⛔ غير مصرح لك بتشغيل SQL Console."))
                    return
                uid_now = curr_u.get("id")
                ok_pin, _, pin_err = verify_pin_with_lockout(int(uid_now), pin_in, conn=conn) if uid_now else (False, None, "❌ جلسة غير صالحة.")
                if not ok_pin:
                    st.error(pin_err or t("❌ رمز PIN غير صحيح."))
                    return
                snap_p = create_point_in_time_snapshot(label="sql_console")
                try:
                    if ";" in q_clean.rstrip(";"):
                        conn.executescript(q_clean)
                        affected = -1
                    else:
                        cur = conn.execute(q_clean)
                        affected = cur.rowcount
                        conn.commit()
                    clear_db_cache()
                    log_system_event(
                        conn, u_name, u_fname, u_role,
                        action="SQL_CONSOLE_WRITE",
                        target="sqlite",
                        details=f"SQL: {q_clean[:300]} | affected={affected} | snap={os.path.basename(snap_p or '')}",
                    )
                    sys_logger.warning(f"SQL_CONSOLE_WRITE by {u_name}: {q_clean[:200]}")
                    st.success(t_fmt(
                        f"✅ تم تنفيذ الأمر بنجاح (الصفوف المتأثرة: {affected if affected >= 0 else 'متعدد'}). تم حفظ لقطة أمان قبل التنفيذ.",
                        f"✅ Executed successfully (rows affected: {affected}). Pre-execution snapshot saved.",
                    ))
                except Exception as w_ex:
                    conn.rollback()
                    st.error(f"❌ فشل التنفيذ وتم التراجع: {w_ex}")

    # --- استعادة لقطات الأمان الفورية ---
    snaps = list_db_snapshots()
    if snaps:
        with st.expander(t_fmt(f"⏪ استعادة لقطة أمان فورية ({len(snaps)} متاحة)", f"⏪ Restore Point-in-Time Snapshot ({len(snaps)})"), icon=":material/history:", expanded=False):
            st.dataframe(pd.DataFrame(snaps), hide_index=True, width="stretch", alt="قائمة اللقطات الاحتياطية الفورية")
            sel_snap = st.selectbox(t("اختر اللقطة للاسترجاع:"), [s["filename"] for s in snaps], key="sql_snap_sel")
            snap_pin = st.text_input(t("أدخل PIN الخاص بك لتأكيد الاستعادة:"), type="password", key="sql_snap_pin")
            if st.button(t("⏪ استعادة قاعدة البيانات إلى هذه اللقطة"), key="sql_snap_restore_btn"):
                uid_now = curr_u.get("id")
                ok_pin, _, pin_err = verify_pin_with_lockout(int(uid_now), snap_pin, conn=conn) if uid_now else (False, None, "❌ جلسة غير صالحة.")
                if not ok_pin:
                    st.error(pin_err or t("❌ رمز PIN غير صحيح."))
                else:
                    ok_r, msg_r = restore_db_snapshot(sel_snap)
                    if ok_r:
                        log_system_event(conn, u_name, u_fname, u_role, action="RESTORE_DB_SNAPSHOT", target=sel_snap, details=msg_r)
                        st.success(msg_r)
                        st.rerun()
                    else:
                        st.error(msg_r)


def render_tab_master(conn):
    can_view = has_permission("view_master")
    can_edit_db = has_permission("edit_master_db")
    can_import = has_permission("import_bulk_data")
    can_sql = has_permission("run_sql_console")

    if not (can_view or can_edit_db or can_import or can_sql):
        st.error(t("⛔ غير مصرح لك بعرض البيانات المرجعية وقاعدة البيانات. يرجى مراجعة مدير النظام."))
        return

    curr_u = get_current_user() or {}
    u_name = curr_u.get("username", "unknown")
    u_fname = curr_u.get("full_name", "غير معروف")
    u_role = str(curr_u.get("role", "unknown")).lower().strip()

    render_page_header(
        t("استوديو قاعدة البيانات وإدارة المصانع المفتوحة"),
        t("تعديل وإضافة وحذف سجلات قاعدة البيانات، إدارة المصانع الجديدة دون حد أقصى، الاستيراد المجمّع، وSQL Console"),
        badge_text="Database Studio & Factories Hub",
    )

    _render_sync_diagnostics_panel(conn, u_name, u_fname, u_role)

    studio_tabs_specs: list[tuple[str, str]] = []
    if can_view or can_edit_db:
        studio_tabs_specs.append(("crud", t("استعراض وتعديل الجداول (CRUD)")))
        studio_tabs_specs.append(("factories", t("إدارة المصانع والتوسع المفتوح")))
    if can_import:
        studio_tabs_specs.append(("import", t("استيراد Excel / CSV للمصانع")))
    if can_sql:
        studio_tabs_specs.append(("sql", t("SQL Console واللقطات الفورية")))

    tabs_ui = st.tabs([lbl for _, lbl in studio_tabs_specs])
    tmap = {k: tb for (k, _), tb in zip(studio_tabs_specs, tabs_ui)}

    if "crud" in tmap:
        with tmap["crud"]:
            _render_table_crud_studio(conn, u_name, u_fname, u_role, can_edit_db)

    if "factories" in tmap:
        with tmap["factories"]:
            _render_factories_hub(conn, u_name, u_fname, u_role, can_edit_db, can_import)

    if "import" in tmap:
        with tmap["import"]:
            _render_bulk_import_wizard(conn, u_name, u_fname, u_role)

    if "sql" in tmap:
        with tmap["sql"]:
            _render_sql_console(conn, curr_u, u_name, u_fname, u_role)
