import html
import pandas as pd
import streamlit as st
from database import log_system_event, clear_db_cache, sync_capa_from_checklist
from auth import get_current_user, has_permission
from logger_setup import sys_logger
from utils import clean_text, strip_arabic_titles, get_arabic_day_name, parse_date_safe

TABLES_CATALOG = [
    ('audit_plans_master', 'سجل الخطط الربعية وحالة الاعتماد'),
    ('audit_schedule', 'خطة توزيع المراجعين التفصيلية'),
    ('audit_archive', 'أرشيف نتائج المراجعات وبنود التحقق'),
    ('audit_headers', 'بيانات ترويسات وتقارير المراجعات'),
    ('audit_signatures', 'سجل التوقيعات الإلكترونية المعتمدة'),
    ('capa_actions', 'سجل الإجراءات التصحيحية والوقائية (CAPA)'),
    ('departments_master', 'البيانات المرجعية للإدارات والمديرين'),
    ('auditors_team', 'سجل فريق المراجعين الداخليين'),
    ('dept_documents', 'قائمة الوثائق والإجراءات المعتمدة'),
    ('dept_checklist', 'بنود قوائم المراجعة القياسية'),
    ('users_sign', 'المستخدمون المصرح لهم بالتوقيع الإلكتروني')
]

ALLOWED_TABLES = {tbl for tbl, _ in TABLES_CATALOG}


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
        f"🔄 فحص ومزامنة الجداول الأساسية وقوائم الفحص مع التخطيط والتنفيذ (رُصدت {issues_count} ملاحظات)"
        if issues_count > 0
        else "✅ فحص مزامنة الجداول الأساسية وقوائم الفحص مع التخطيط والتنفيذ (متزامنة بالكامل)"
    )

    with st.expander(panel_title, expanded=(issues_count > 0)):
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("إدارات بلا قائمة فحص", len(diag["missing_checklist_depts"]))
        c2.metric("إدارات مجدولة خارج المرجع", len(diag["missing_sched_depts_in_master"]))
        c3.metric("خطط/مراجعات غير متزامنة", len(diag["orphan_plan_keys"]) + len(diag["unsynced_closed_sched"]))
        c4.metric("مراجعات CAPA غير متزامنة", len(diag["unsynced_nc_uks"]))

        if diag["missing_checklist_depts"]:
            st.warning(
                "⚠️ إدارات تفتقر إلى بنود في `dept_checklist` (لن تفتح في شاشة التنفيذ حتى إضافة بنودها): "
                + "، ".join(f"{f} — {d}" for f, d in diag["missing_checklist_depts"])
            )
        if diag["missing_docs_depts"]:
            st.info(
                "ℹ️ إدارات بدون وثائق في `dept_documents`: "
                + "، ".join(f"{f} — {d}" for f, d in diag["missing_docs_depts"])
            )
        if diag["unmatched_auditors"]:
            st.warning(
                "⚠️ مراجعون في `audit_schedule` غير مطابقين تماماً في `auditors_team`: "
                + " | ".join(diag["unmatched_auditors"])
            )
        if diag["missing_sched_depts_in_master"]:
            st.error(
                "❌ إدارات مجدولة في `audit_schedule` غير موجودة في `departments_master`: "
                + "، ".join(f"{f} — {d}" for f, d in diag["missing_sched_depts_in_master"])
            )
        if diag["orphan_plan_keys"] or diag["unsynced_closed_sched"]:
            st.warning(
                f"⚠️ يوجد ({len(diag['orphan_plan_keys'])}) خطة يتيمة في `audit_schedule` و({len(diag['unsynced_closed_sched'])}) مراجعة مغلقة (`CLOSE`) لم تتحدث حالتها في الخطة."
            )
        if diag["unsynced_nc_uks"]:
            st.warning(
                f"⚠️ يوجد ({len(diag['unsynced_nc_uks'])}) مراجعة تحتوي بنود (غير مطابق) في الأرشيف وتحتاج لمزامنة `capa_actions`."
            )

        b1, b2, b3 = st.columns(3)
        with b1:
            if st.button("🔄 مزامنة الخطة مع التنفيذ (Plans & Close Status)", width="stretch", key="sync_plan_exec_btn"):
                if not has_permission("view_master"):
                    st.error("⛔ غير مصرح لك بتنفيذ المزامنة.")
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
                    details=f"مزامنة رؤوس الخطط ({fixed_plans}) وحالة إغلاق الخطة من التنفيذ ({fixed_sched})"
                )
                sys_logger.info(f"SYNC_PLAN_EXEC_STATUS: plans={fixed_plans} sched={fixed_sched} by={u_name}")
                st.success(f"✅ تمت المزامنة: {fixed_plans} خطة و{fixed_sched} صف تنفيذ.")
                st.rerun()

        with b2:
            if st.button("🔄 مزامنة بنود CAPA من الأرشيف (بدون مسح بيانات)", width="stretch", key="sync_capa_arch_btn"):
                if not has_permission("view_master"):
                    st.error("⛔ غير مصرح لك بتنفيذ المزامنة.")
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
                    details=f"مزامنة بنود عدم المطابقة مع capa_actions لعدد ({synced_uks}) مراجعة"
                )
                sys_logger.info(f"SYNC_CAPA_FROM_ARCHIVE: audits={synced_uks} by={u_name}")
                st.success(f"✅ تمت مزامنة بنود CAPA لعدد ({synced_uks}) مراجعة بأمان.")
                st.rerun()

        with b3:
            if st.button("➕ إدراج الإدارات المجدولة الناقصة في المرجع", width="stretch", key="sync_depts_master_btn", disabled=(not diag["missing_sched_depts_in_master"])):
                if not has_permission("view_master"):
                    st.error("⛔ غير مصرح لك بتنفيذ المزامنة.")
                    st.stop()
                added_d = 0
                for fac_d, dept_d in diag["missing_sched_depts_in_master"]:
                    conn.execute(
                        "INSERT OR IGNORE INTO departments_master (factory, department, manager_name) VALUES (?, ?, '')",
                        (fac_d, dept_d),
                    )
                    added_d += 1
                conn.commit()
                clear_db_cache()
                log_system_event(
                    conn, u_name, u_fname, u_role,
                    action="SYNC_MASTER_DEPTS",
                    target="departments_master",
                    details=f"إدراج ({added_d}) إدارة مجدولة ناقصة في الجدول المرجعي للإدارات"
                )
                sys_logger.info(f"SYNC_MASTER_DEPTS: added={added_d} by={u_name}")
                st.success(f"✅ تم إدراج ({added_d}) إدارة في `departments_master`.")
                st.rerun()


def render_tab_master(conn):
    if not has_permission("view_master"):
        st.error("⛔ غير مصرح لك بعرض البيانات المرجعية والأرشيف المركزي. هذه الصلاحية متاحة لمدير الجودة ومدير النظام فقط.")
        return

    curr_u = get_current_user() or {}
    u_name = curr_u.get("username", "unknown")
    u_fname = curr_u.get("full_name", "غير معروف")
    u_role = str(curr_u.get("role", "unknown")).lower().strip()

    st.markdown(
        '<div style="background: rgba(15, 23, 42, 0.85); border: 1px solid #334155; border-right: 4px solid #10B981; border-radius: 12px; padding: 14px 20px; margin-bottom: 16px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px;">\n'
        '<div>\n'
        '<div style="font-size: 18px; font-weight: 800; color: #FFFFFF;">🗂️ مستكشف البيانات المرجعية والأرشيف المركزي</div>\n'
        '<div style="font-size: 13px; color: #94A3B8; margin-top: 2px;">استعراض وتدقيق جميع جداول قاعدة البيانات (<code style="color:#6EE7B7;">factory_audit.db</code>) والتحقق من مزامنتها مع التخطيط والتنفيذ</div>\n'
        '</div>\n'
        '<div style="background: rgba(59, 130, 246, 0.14); border: 1px solid rgba(59, 130, 246, 0.4); color: #60A5FA; padding: 6px 14px; border-radius: 8px; font-size: 12.5px; font-weight: 700;">SQLite Master Archive</div>\n'
        '</div>',
        unsafe_allow_html=True
    )

    _render_sync_diagnostics_panel(conn, u_name, u_fname, u_role)

    options_labels = [f"{tbl} — {desc}" for tbl, desc in TABLES_CATALOG]

    with st.container(border=True):
        c_tbl, c_search, c_lim, c_exp = st.columns([2.0, 1.4, 0.9, 1.0])
        with c_tbl:
            table_choice = st.selectbox('اختر الجدول المرجعي:', options_labels, key='master_tbl_choice')
        tbl_name = table_choice.split(' — ')[0].strip()

        if tbl_name not in ALLOWED_TABLES:
            st.error("❌ الجدول المختار غير مسموح بعرضه.")
            return

        with c_lim:
            row_cap_opt = st.selectbox('حد العرض:', ['الكل', 'أحدث 500 سجل'], key='master_row_cap')

        limit_sql = " LIMIT 500" if row_cap_opt == 'أحدث 500 سجل' else ""
        if tbl_name == 'users_sign':
            df_view = pd.read_sql_query(
                f'SELECT id, full_name, username, role, department, factory, signature_image_path, is_active FROM users_sign ORDER BY id DESC{limit_sql}',
                conn
            )
        else:
            order_col = "id DESC" if tbl_name in ("audit_archive", "audit_schedule", "capa_actions", "dept_checklist", "dept_documents") else "rowid DESC"
            df_view = pd.read_sql_query(f'SELECT * FROM "{tbl_name}" ORDER BY {order_col}{limit_sql}', conn)

        with c_search:
            search_q = st.text_input('بحث سريع داخل الجدول:', placeholder='اكتب كلمة للبحث...', key='master_search_q')

        df_clean = df_view.copy()
        df_clean = df_clean.fillna('—')
        for col in df_clean.columns:
            df_clean[col] = df_clean[col].apply(lambda v: '—' if str(v).strip() in ('', 'None', 'nan', 'NaT') else v)

        if search_q.strip():
            q_lower = search_q.strip().lower()
            mask = df_clean.apply(
                lambda row: row.astype(str).str.lower().str.contains(q_lower, regex=False).any(),
                axis=1
            )
            df_clean = df_clean[mask]

        with c_exp:
            st.markdown('<div style="height: 26px;"></div>', unsafe_allow_html=True)
            csv_bytes = df_clean.to_csv(index=False).encode('utf-8-sig')
            if st.download_button(
                label='📥 تصدير CSV',
                data=csv_bytes,
                file_name=f'{tbl_name}_export.csv',
                mime='text/csv',
                width="stretch"
            ):
                log_system_event(
                    conn, u_name, u_fname, u_role,
                    action="EXPORT_MASTER_CSV",
                    target=tbl_name,
                    details=f"تصدير {len(df_clean)} سجل من جدول {tbl_name} بصيغة CSV"
                )
                sys_logger.info(f"EXPORT_MASTER_CSV: table={tbl_name} rows={len(df_clean)} by={u_name}")

    safe_tbl_html = html.escape(tbl_name, quote=True)
    st.markdown(
        '<div style="display: flex; justify-content: space-between; align-items: center; background: #0F172A; border: 1px solid #334155; border-radius: 10px; padding: 10px 16px; margin-bottom: 12px;">\n'
        f'<span style="font-size: 13.5px; font-weight: 700; color: #E2E8F0;">📊 الجدول المعروض: <code style="color:#34D399;">{safe_tbl_html}</code></span>\n'
        f'<span style="font-size: 13px; font-weight: 700; color: #94A3B8;">عدد السجلات المطابقة: <strong style="color:#FFFFFF;">{len(df_clean)}</strong> سجل</span>\n'
        '</div>',
        unsafe_allow_html=True
    )

    with st.container(border=True):
        dynamic_h = min(560, max(200, (len(df_clean) + 1) * 36 + 30))
        st.dataframe(
            df_clean,
            width="stretch",
            hide_index=True,
            height=dynamic_h
        )
