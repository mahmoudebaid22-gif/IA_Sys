import html
from datetime import datetime
import pandas as pd
import streamlit as st
from database import log_system_event, sync_capa_from_checklist
from auth import get_current_user, has_permission
from logger_setup import sys_logger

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


def _safe_query_df(conn, sql, params=()):
    try:
        return pd.read_sql_query(sql, conn, params=params)
    except Exception as e:
        sys_logger.warning(f"Master query warning: {e}")
        return pd.DataFrame()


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
        '<div style="font-size: 13px; color: #94A3B8; margin-top: 2px;">استعراض وتدقيق جميع جداول قاعدة البيانات (<code style="color:#6EE7B7;">factory_audit.db</code>) مع فحص المزامنة والتصدير الفوري</div>\n'
        '</div>\n'
        '<div style="background: rgba(59, 130, 246, 0.14); border: 1px solid rgba(59, 130, 246, 0.4); color: #60A5FA; padding: 6px 14px; border-radius: 8px; font-size: 12.5px; font-weight: 700;">SQLite Master Archive</div>\n'
        '</div>',
        unsafe_allow_html=True
    )

    options_labels = [f"{tbl} — {desc}" for tbl, desc in TABLES_CATALOG]

    with st.container(border=True):
        c_tbl, c_search, c_limit, c_exp = st.columns([2.1, 1.5, 1.0, 1.0])
        with c_tbl:
            table_choice = st.selectbox('اختر الجدول المرجعي:', options_labels, key='master_tbl_choice')

        tbl_name = table_choice.split(' — ')[0].strip()
        if tbl_name not in ALLOWED_TABLES:
            st.error("⛔ اسم الجدول غير مدرج في القائمة المرجعية المعتمدة.")
            return

        if tbl_name == 'users_sign':
            df_full = _safe_query_df(
                conn,
                'SELECT id, full_name, username, role, department, factory, signature_image_path, is_active FROM users_sign ORDER BY id'
            )
        else:
            df_full = _safe_query_df(conn, f'SELECT * FROM "{tbl_name}"')

        total_db_rows = len(df_full)

        with c_search:
            search_q = st.text_input('بحث سريع داخل الجدول:', placeholder='ابحث في كافة السجلات...', key='master_search_q')

        with c_limit:
            display_limit = st.selectbox(
                'حد العرض:',
                options=['الكل', 500, 1000, 2500],
                index=0,
                key='master_display_limit'
            )

        df_clean = df_full.copy()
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

        matched_rows = len(df_clean)
        df_display = df_clean if display_limit == 'الكل' else df_clean.head(int(display_limit))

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
                    details=f"تصدير {matched_rows} سجل من جدول {tbl_name} بصيغة CSV"
                )
                sys_logger.info(f"EXPORT_MASTER_CSV: table={tbl_name} rows={matched_rows} by={u_name}")

    safe_tbl_name = html.escape(tbl_name, quote=True)
    st.markdown(
        '<div style="display: flex; justify-content: space-between; align-items: center; background: #0F172A; border: 1px solid #334155; border-radius: 10px; padding: 10px 16px; margin-bottom: 12px; flex-wrap: wrap; gap: 8px;">\n'
        f'<span style="font-size: 13.5px; font-weight: 700; color: #E2E8F0;">📊 الجدول المعروض: <code style="color:#34D399;">{safe_tbl_name}</code></span>\n'
        f'<span style="font-size: 13px; font-weight: 700; color: #94A3B8;">المطابق للبحث: <strong style="color:#FFFFFF;">{matched_rows}</strong> من إجمالي <strong style="color:#38BDF8;">{total_db_rows}</strong> سجل (المعروض حالياً: <strong style="color:#10B981;">{len(df_display)}</strong>)</span>\n'
        '</div>',
        unsafe_allow_html=True
    )

    with st.container(border=True):
        dynamic_h = min(560, max(200, (len(df_display) + 1) * 36 + 30))
        st.dataframe(
            df_display,
            width="stretch",
            hide_index=True,
            height=dynamic_h
        )

    st.markdown("<hr style='border-color: #334155; margin: 22px 0 16px 0;'>", unsafe_allow_html=True)
    _render_master_sync_section(conn, u_name, u_fname, u_role)


def _render_master_sync_section(conn, u_name, u_fname, u_role):
    st.markdown(
        '<div style="background: rgba(15, 23, 42, 0.85); border: 1px solid #334155; border-right: 4px solid #F59E0B; border-radius: 12px; padding: 14px 20px; margin-bottom: 14px;">\n'
        '<div style="font-size: 16px; font-weight: 800; color: #FFFFFF;">🔄 فحص ومزامنة الجداول الأساسية وقوائم الفحص مع التخطيط والتنفيذ</div>\n'
        '<div style="font-size: 12.5px; color: #94A3B8; margin-top: 3px;">رصد الفجوات بين الجداول المرجعية وسجلات التخطيط والتنفيذ وإجراء مزامنة آمنة غير إتلافية</div>\n'
        '</div>',
        unsafe_allow_html=True
    )

    # 1. إدارات مجدولة غير موجودة في departments_master
    missing_depts_df = _safe_query_df(
        conn,
        """
        SELECT DISTINCT TRIM(s.factory) AS factory, TRIM(s.department) AS department
        FROM audit_schedule s
        WHERE TRIM(COALESCE(s.department, '')) != ''
          AND NOT EXISTS (
              SELECT 1 FROM departments_master d
              WHERE LOWER(TRIM(COALESCE(d.department, ''))) = LOWER(TRIM(s.department))
                AND (
                    TRIM(COALESCE(d.factory, '')) = ''
                    OR LOWER(TRIM(COALESCE(d.factory, ''))) = 'الكل'
                    OR LOWER(TRIM(COALESCE(d.factory, ''))) = LOWER(TRIM(COALESCE(s.factory, '')))
                )
          )
        """
    )

    # 2. إدارات في departments_master تفتقر إلى بنود فحص أو وثائق
    depts_no_chk_df = _safe_query_df(
        conn,
        """
        SELECT DISTINCT TRIM(COALESCE(d.factory, '—')) AS factory, TRIM(d.department) AS department
        FROM departments_master d
        WHERE TRIM(COALESCE(d.department, '')) != ''
          AND NOT EXISTS (
              SELECT 1 FROM dept_checklist c
              WHERE LOWER(TRIM(COALESCE(c.department, ''))) = LOWER(TRIM(d.department))
          )
        """
    )
    depts_no_docs_df = _safe_query_df(
        conn,
        """
        SELECT DISTINCT TRIM(COALESCE(d.factory, '—')) AS factory, TRIM(d.department) AS department
        FROM departments_master d
        WHERE TRIM(COALESCE(d.department, '')) != ''
          AND NOT EXISTS (
              SELECT 1 FROM dept_documents doc
              WHERE LOWER(TRIM(COALESCE(doc.department, ''))) = LOWER(TRIM(d.department))
          )
        """
    )

    # 3. أسماء مراجعين في audit_schedule غير موجودين في auditors_team (العمود: full_name)
    missing_auditors_df = _safe_query_df(
        conn,
        """
        SELECT DISTINCT
            TRIM(s.auditor_name) AS full_name,
            MAX(TRIM(COALESCE(s.factory, ''))) AS factory,
            MAX(TRIM(COALESCE(s.auditor_dept, ''))) AS auditor_dept
        FROM audit_schedule s
        WHERE TRIM(COALESCE(s.auditor_name, '')) != ''
          AND NOT EXISTS (
              SELECT 1 FROM auditors_team a
              WHERE LOWER(TRIM(COALESCE(a.full_name, ''))) = LOWER(TRIM(s.auditor_name))
          )
        GROUP BY TRIM(s.auditor_name)
        """
    )

    # 4. خطط ربعية في audit_schedule بدون سجل في audit_plans_master (العمود: plan_status)
    orphan_plans_df = _safe_query_df(
        conn,
        """
        SELECT DISTINCT
            TRIM(s.plan_key) AS plan_key,
            TRIM(COALESCE(s.factory, '')) AS factory,
            s.plan_year,
            TRIM(COALESCE(s.plan_quarter, '')) AS plan_quarter
        FROM audit_schedule s
        WHERE TRIM(COALESCE(s.plan_key, '')) != ''
          AND NOT EXISTS (
              SELECT 1 FROM audit_plans_master p
              WHERE TRIM(COALESCE(p.plan_key, '')) = TRIM(s.plan_key)
          )
        """
    )

    # 5. مراجعات مغلقة CLOSE في audit_headers (العمود: workflow_status) غير محدثة في audit_schedule
    unsynced_closed_df = _safe_query_df(
        conn,
        """
        SELECT DISTINCT
            TRIM(h.unique_key) AS unique_key,
            TRIM(h.audit_number) AS audit_number,
            TRIM(COALESCE(h.factory, '')) AS factory,
            TRIM(COALESCE(h.department, '')) AS department,
            TRIM(COALESCE(s.status, '')) AS schedule_status
        FROM audit_headers h
        JOIN audit_schedule s
          ON (
              (TRIM(COALESCE(s.unique_key, '')) != '' AND TRIM(s.unique_key) = TRIM(h.unique_key))
              OR (
                  TRIM(COALESCE(s.audit_number, '')) = TRIM(COALESCE(h.audit_number, ''))
                  AND LOWER(TRIM(COALESCE(s.department, ''))) = LOWER(TRIM(COALESCE(h.department, '')))
              )
          )
        WHERE UPPER(TRIM(COALESCE(h.workflow_status, ''))) = 'CLOSE'
          AND UPPER(TRIM(COALESCE(s.status, ''))) NOT IN ('COMPLETED', 'DONE', 'مكتمل', 'مغلق', 'CLOSE')
        """
    )

    # 6. بنود غير مطابق في audit_archive (الأعمدة: factory_name, verification) غير متزامنة مع capa_actions
    unsynced_nc_df = _safe_query_df(
        conn,
        """
        SELECT
            COALESCE(NULLIF(TRIM(ar.unique_key), ''), TRIM(ar.factory_name) || '_' || TRIM(ar.department) || '_' || TRIM(ar.audit_number)) AS unique_key,
            TRIM(ar.audit_number) AS audit_number,
            COALESCE(NULLIF(TRIM(ar.factory_name), ''), TRIM(h.factory), '') AS factory,
            TRIM(ar.department) AS department,
            COUNT(*) AS nc_count
        FROM audit_archive ar
        LEFT JOIN audit_headers h
          ON TRIM(COALESCE(h.unique_key, '')) = TRIM(COALESCE(ar.unique_key, ''))
        WHERE TRIM(COALESCE(ar.verification, '')) = 'غير مطابق'
          AND NOT EXISTS (
              SELECT 1 FROM capa_actions ca
              WHERE (
                  (TRIM(COALESCE(ca.unique_key, '')) != '' AND TRIM(ca.unique_key) = TRIM(COALESCE(ar.unique_key, '')))
                  OR LOWER(TRIM(COALESCE(ca.department, ''))) = LOWER(TRIM(ar.department))
              )
              AND TRIM(COALESCE(ca.clause_ref, '')) = TRIM(COALESCE(ar.clause_ref, ''))
              AND TRIM(COALESCE(ca.nc_description, '')) = TRIM(COALESCE(ar.question_text, ''))
          )
        GROUP BY
            COALESCE(NULLIF(TRIM(ar.unique_key), ''), TRIM(ar.factory_name) || '_' || TRIM(ar.department) || '_' || TRIM(ar.audit_number)),
            TRIM(ar.audit_number),
            COALESCE(NULLIF(TRIM(ar.factory_name), ''), TRIM(h.factory), ''),
            TRIM(ar.department)
        """
    )

    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("إدارات غير مسجلة بالمرجع", len(missing_depts_df))
    m2.metric("مراجعون غير مسجلين", len(missing_auditors_df))
    m3.metric("خطط ربعية بلا رأس", len(orphan_plans_df))
    m4.metric("مراجعات مغلقة غير محدثة", len(unsynced_closed_df))
    m5.metric("مراجعات بها NC غير مزامن", len(unsynced_nc_df))

    with st.container(border=True):
        c_act1, c_act2, c_act3 = st.columns(3)

        with c_act1:
            if st.button(
                "🧩 مزامنة الإدارات والمراجعين المرجعية",
                key="sync_master_refs_btn",
                width="stretch",
                disabled=(len(missing_depts_df) == 0 and len(missing_auditors_df) == 0)
            ):
                cur = conn.cursor()
                added_depts = 0
                added_auds = 0
                for _, r in missing_depts_df.iterrows():
                    cur.execute(
                        "INSERT OR IGNORE INTO departments_master (factory, department) VALUES (?, ?)",
                        (str(r["factory"]), str(r["department"]))
                    )
                    added_depts += cur.rowcount
                for _, r in missing_auditors_df.iterrows():
                    cur.execute(
                        "INSERT INTO auditors_team (factory, full_name, auditor_dept) VALUES (?, ?, ?)",
                        (str(r["factory"]), str(r["full_name"]), str(r["auditor_dept"]))
                    )
                    added_auds += 1
                conn.commit()
                details_msg = f"مزامنة البيانات المرجعية: إضافة {added_depts} إدارة و {added_auds} مراجع"
                log_system_event(conn, u_name, u_fname, u_role, action="SYNC_MASTER_REFS", target="departments_master/auditors_team", details=details_msg)
                sys_logger.info(f"SYNC_MASTER_REFS: {details_msg} by={u_name}")
                st.success(f"✅ {details_msg}")
                st.rerun()

        with c_act2:
            if st.button(
                "📅 مزامنة الخطط وحالات الإغلاق",
                key="sync_plans_status_btn",
                width="stretch",
                disabled=(len(orphan_plans_df) == 0 and len(unsynced_closed_df) == 0)
            ):
                cur = conn.cursor()
                now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                added_plans = 0
                updated_sched = 0
                for _, r in orphan_plans_df.iterrows():
                    cur.execute(
                        """
                        INSERT OR IGNORE INTO audit_plans_master
                        (plan_key, factory, plan_year, plan_quarter, plan_status, created_at, last_edit_note)
                        VALUES (?, ?, ?, ?, 'OPEN', ?, ?)
                        """,
                        (str(r["plan_key"]), str(r["factory"]), r["plan_year"], str(r["plan_quarter"]), now_str, f"مزامنة تلقائية بواسطة {u_fname}")
                    )
                    added_plans += cur.rowcount

                for _, r in unsynced_closed_df.iterrows():
                    uk_val = str(r["unique_key"]).strip()
                    if uk_val:
                        cur.execute(
                            "UPDATE audit_schedule SET status = 'مكتمل' WHERE TRIM(COALESCE(unique_key, '')) = ?",
                            (uk_val,)
                        )
                    else:
                        cur.execute(
                            """
                            UPDATE audit_schedule
                            SET status = 'مكتمل'
                            WHERE TRIM(COALESCE(audit_number, '')) = ?
                              AND LOWER(TRIM(COALESCE(department, ''))) = LOWER(TRIM(?))
                            """,
                            (str(r["audit_number"]), str(r["department"]))
                        )
                    updated_sched += cur.rowcount

                conn.commit()
                details_msg = f"مزامنة التخطيط والإغلاق: إنشاء {added_plans} رأس خطة وتحديث {updated_sched} جدول مراجعة مغلق"
                log_system_event(conn, u_name, u_fname, u_role, action="SYNC_PLANS_AND_CLOSURES", target="audit_plans_master/audit_schedule", details=details_msg)
                sys_logger.info(f"SYNC_PLANS_AND_CLOSURES: {details_msg} by={u_name}")
                st.success(f"✅ {details_msg}")
                st.rerun()

        with c_act3:
            if st.button(
                "🛠️ مزامنة بنود NC مع سجل CAPA",
                key="sync_nc_capa_btn",
                width="stretch",
                disabled=(len(unsynced_nc_df) == 0)
            ):
                synced_audits = 0
                for _, r in unsynced_nc_df.iterrows():
                    uk_val = str(r["unique_key"]).strip()
                    aud_num = str(r["audit_number"]).strip()
                    dept_val = str(r["department"]).strip()
                    fact_val = str(r["factory"]).strip()
                    items_df = _safe_query_df(
                        conn,
                        """
                        SELECT clause_ref, question_text, verification, action_number
                        FROM audit_archive
                        WHERE (
                            (TRIM(COALESCE(unique_key, '')) != '' AND TRIM(unique_key) = ?)
                            OR (TRIM(COALESCE(audit_number, '')) = ? AND LOWER(TRIM(COALESCE(department, ''))) = LOWER(TRIM(?)))
                        )
                        """,
                        (uk_val, aud_num, dept_val)
                    )
                    nc_rows = []
                    for idx_r, ir in items_df.iterrows():
                        if str(ir.get("verification", "")).strip() == "غير مطابق":
                            nc_rows.append({
                                "item_key": f"sync_{idx_r}",
                                "action_number": str(ir.get("action_number", "") or "").strip(),
                                "clause_ref": str(ir.get("clause_ref", "") or "").strip(),
                                "nc_description": str(ir.get("question_text", "") or "").strip(),
                            })
                    if nc_rows:
                        sync_capa_from_checklist(conn, uk_val, fact_val, dept_val, nc_rows)
                        synced_audits += 1

                conn.commit()
                details_msg = f"مزامنة بنود عدم المطابقة إلى CAPA لعدد {synced_audits} مراجعة"
                log_system_event(conn, u_name, u_fname, u_role, action="SYNC_NC_TO_CAPA", target="capa_actions", details=details_msg)
                sys_logger.info(f"SYNC_NC_TO_CAPA: {details_msg} by={u_name}")
                st.success(f"✅ {details_msg}")
                st.rerun()

        if len(depts_no_chk_df) > 0 or len(depts_no_docs_df) > 0:
            with st.expander(
                f"⚠️ تنبيهات جاهزية قوائم الفحص والوثائق ({len(depts_no_chk_df)} إدارة بدون بنود فحص | {len(depts_no_docs_df)} إدارة بدون وثائق)",
                expanded=False
            ):
                col_w1, col_w2 = st.columns(2)
                with col_w1:
                    st.caption("إدارات بدون بنود في dept_checklist:")
                    if len(depts_no_chk_df) > 0:
                        st.dataframe(depts_no_chk_df, width="stretch", hide_index=True)
                    else:
                        st.info("جميع الإدارات لديها بنود فحص.")
                with col_w2:
                    st.caption("إدارات بدون وثائق في dept_documents:")
                    if len(depts_no_docs_df) > 0:
                        st.dataframe(depts_no_docs_df, width="stretch", hide_index=True)
                    else:
                        st.info("جميع الإدارات لديها وثائق معتمدة.")