import os
import html
from datetime import datetime, date
import pandas as pd
import streamlit as st
from database import clear_db_cache, log_system_event
from auth import get_current_user, has_permission, get_user_scope, ROLE_LABELS_AR
from logger_setup import sys_logger
from utils import (
    QUARTERS_LIST,
    make_plan_key,
    get_network_path,
    format_date_ar,
    get_arabic_day_name,
    clean_text,
)


def get_current_quarter_index(month: int) -> int:
    """تحديد رقم الربع السنوي الحالي (0 لـ Q1، 1 لـ Q2، 2 لـ Q3، 3 لـ Q4)"""
    return (month - 1) // 3


def get_quarter_date_bounds(year: int, quarter_str: str) -> tuple[date, date]:
    """إرجاع تاريخ بداية ونهاية الربع السنوي المحدد بدقة"""
    if "Q2" in quarter_str:
        return date(year, 4, 1), date(year, 6, 30)
    elif "Q3" in quarter_str:
        return date(year, 7, 1), date(year, 9, 30)
    elif "Q4" in quarter_str:
        return date(year, 10, 1), date(year, 12, 31)
    return date(year, 1, 1), date(year, 3, 31)


def is_period_in_past(year: int, quarter_str: str, today_dt: date) -> bool:
    """التحقق مما إذا كانت السنة أو الربع السنوي المختار قد انتهى زمنياً"""
    _, q_end = get_quarter_date_bounds(year, quarter_str)
    return q_end < today_dt


def _parse_plan_date_strict(val: str):
    s = str(val or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s[:10], fmt).date()
        except ValueError:
            continue
    return "INVALID"


def _load_plan_master_references(conn, factory: str) -> tuple[set[str], set[str], pd.DataFrame, dict[str, tuple[str, str]]]:
    """تحميل القيم المرجعية المعتمدة للمصانع والإدارات والمراجعين."""
    fac_clean = clean_text(factory)
    fac_rows = conn.execute(
        "SELECT DISTINCT factory FROM departments_master WHERE factory IS NOT NULL AND TRIM(factory) != ''"
    ).fetchall()
    valid_factories = {clean_text(r["factory"]) for r in fac_rows if clean_text(r["factory"])}

    dept_rows = conn.execute(
        "SELECT DISTINCT department FROM departments_master WHERE TRIM(COALESCE(factory, '')) = ? AND TRIM(COALESCE(department, '')) != ''",
        (fac_clean,),
    ).fetchall()
    if not dept_rows:
        dept_rows = conn.execute(
            "SELECT DISTINCT department FROM departments_master WHERE TRIM(COALESCE(department, '')) != ''"
        ).fetchall()
    valid_depts = {clean_text(r["department"]) for r in dept_rows if clean_text(r["department"])}

    auditors_all_df = pd.read_sql_query("SELECT full_name, auditor_dept FROM auditors_team ORDER BY id ASC", conn)
    auditor_lookup: dict[str, tuple[str, str]] = {}
    if not auditors_all_df.empty:
        for _, ar in auditors_all_df.iterrows():
            fn = clean_text(ar["full_name"])
            if fn:
                auditor_lookup[fn] = (str(ar["full_name"]).strip(), clean_text(ar["auditor_dept"]))

    return valid_factories, valid_depts, auditors_all_df, auditor_lookup


def _find_duplicate_schedule_conflict(
    conn,
    factory: str,
    dept: str,
    audit_number: str,
    plan_year: int,
    plan_quarter: str,
    plan_key: str,
    exclude_id: int = -1,
) -> list[str]:
    """التحقق من عدم تكرار جدولة نفس الإدارة/المصنع في نفس الربع أو بنفس رقم المراجعة."""
    errs = []
    fac_c = clean_text(factory)
    dept_c = clean_text(dept)
    num_c = clean_text(audit_number)

    if dept_c:
        same_q = conn.execute(
            """
            SELECT id FROM audit_schedule
            WHERE (plan_key = ? OR (TRIM(COALESCE(factory, '')) = ? AND plan_year = ? AND TRIM(COALESCE(plan_quarter, '')) = ?))
              AND TRIM(COALESCE(department, '')) = ?
              AND id != ?
            LIMIT 1
            """,
            (plan_key, fac_c, int(plan_year), clean_text(plan_quarter), dept_c, int(exclude_id)),
        ).fetchone()
        if same_q:
            errs.append(f"❌ الإدارة ({dept_c}) مجدولة بالفعل في مصنع ({fac_c}) لنفس الربع ({plan_quarter} {plan_year}).")

    if dept_c and num_c:
        same_num = conn.execute(
            """
            SELECT id, plan_key FROM audit_schedule
            WHERE TRIM(COALESCE(factory, '')) = ?
              AND TRIM(COALESCE(department, '')) = ?
              AND TRIM(COALESCE(audit_number, '')) = ?
              AND id != ?
            LIMIT 1
            """,
            (fac_c, dept_c, num_c, int(exclude_id)),
        ).fetchone()
        if same_num:
            errs.append(
                f"❌ رقم المراجعة ({num_c}) مسجل مسبقاً لنفس الإدارة ({dept_c}) والمصنع ({fac_c}) في الخطة ({same_num['plan_key'] or '-'})."
            )
    return errs


def render_tab_plan(conn):
    if not (has_permission("view_dashboard") or has_permission("edit_plan") or has_permission("approve_plan")):
        st.error("⛔ غير مصرح لك بالوصول إلى شاشة خطة المراجعات.")
        return

    curr_user = get_current_user() or {}
    u_name = curr_user.get("username", "unknown")
    u_fname = curr_user.get("full_name", "غير معروف")
    u_role = str(curr_user.get("role", "auditee")).lower().strip()

    user_scope = get_user_scope()
    is_restricted = bool(user_scope.get("is_restricted"))
    scope_factory = clean_text(user_scope.get("factory") or "")
    scope_dept = clean_text(user_scope.get("department") or "")

    can_edit_plan = has_permission("edit_plan") and (not is_restricted)
    can_approve_plan = has_permission("approve_plan") and (not is_restricted)

    today_dt = datetime.now().date()
    curr_year = today_dt.year
    curr_q_idx = get_current_quarter_index(today_dt.month)
    curr_q_name = QUARTERS_LIST[curr_q_idx]

    safe_curr_q = html.escape(str(curr_q_name), quote=True)
    safe_today_ar = html.escape(str(format_date_ar(today_dt)), quote=True)

    st.markdown(f"""<div style="background: rgba(15, 23, 42, 0.85); border: 1px solid #334155; border-right: 4px solid #10B981; border-radius: 12px; padding: 14px 20px; margin-bottom: 16px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px;">
<div>
<div style="font-size: 18px; font-weight: 800; color: #FFFFFF;">📋 قائمة توزيع المراجعين الداخليين على الجهات المراجع عليها</div>
<div style="font-size: 13px; color: #94A3B8; margin-top: 2px;">الفترة النشطة حالياً: <strong style="color:#34D399;">{safe_curr_q} — {curr_year}</strong> (تاريخ اليوم: {safe_today_ar}) • القوائم السابقة متاحة للاطلاع والطباعة فقط</div>
</div>
<div style="background: rgba(16, 185, 129, 0.14); border: 1px solid rgba(16, 185, 129, 0.4); color: #34D399; padding: 6px 14px; border-radius: 8px; font-size: 12.5px; font-weight: 700;">ISO 19011 Audit Program</div>
</div>""", unsafe_allow_html=True)

    if is_restricted:
        st.info(
            f"🔒 وضع العزل المؤسسي: بصفتك (**{ROLE_LABELS_AR.get(u_role, u_role)}**) تُعرض خطط مصنع "
            f"**{scope_factory or 'المخصص'}** وإدارة **{scope_dept or 'غير محددة'}** فقط دون صلاحية التعديل أو الحذف."
        )
    elif not can_edit_plan:
        st.info(f"👁️ وضع العرض فقط: صلاحيتك الحالية (**{ROLE_LABELS_AR.get(u_role, u_role)}**) تتيح لك استعراض خطة التوزيع والانطلاق لتنفيذ المراجعة دون تعديل أو اعتماد الجدول.")

    factories_df = pd.read_sql_query(
        "SELECT DISTINCT factory FROM departments_master WHERE factory IS NOT NULL AND TRIM(factory) != ''",
        conn,
    )
    factories = [clean_text(f) for f in factories_df["factory"].tolist() if clean_text(f)] if not factories_df.empty else ["فيرست ورق", "باك لاين"]
    if is_restricted and scope_factory and scope_factory != "الكل":
        factories = [scope_factory]

    db_years_rows = conn.execute("SELECT DISTINCT plan_year FROM audit_plans_master WHERE plan_year IS NOT NULL AND plan_year < ?", (curr_year,)).fetchall()
    archive_years = [int(r["plan_year"]) for r in db_years_rows]
    years_opts = sorted(list(set(archive_years + [curr_year])))
    default_year_idx = years_opts.index(curr_year)

    with st.container(border=True):
        st.markdown('<div style="font-size: 15px; font-weight: 800; color: #F8FAFC; margin-bottom: 10px;">🎯 تحديد المصنع والفترة الزمنية للقائمة</div>', unsafe_allow_html=True)
        sel_c1, sel_c2, sel_c3 = st.columns([1.2, 1, 1.3])
        with sel_c1:
            sel_plan_factory = st.selectbox("المصنع / الموقع:", factories, key="plan_sel_factory")
        with sel_c2:
            sel_plan_year = st.selectbox("السنة المالية:", years_opts, index=default_year_idx, key="plan_sel_year")
        with sel_c3:
            if sel_plan_year == curr_year:
                allowed_quarters = QUARTERS_LIST[:curr_q_idx + 1]
                q_default_idx = len(allowed_quarters) - 1
            else:
                allowed_quarters = QUARTERS_LIST
                q_default_idx = 0
            sel_plan_quarter = st.selectbox("الربع السنوي:", allowed_quarters, index=q_default_idx, key="plan_sel_quarter")

    q_start_dt, q_end_dt = get_quarter_date_bounds(sel_plan_year, sel_plan_quarter)
    period_is_past = is_period_in_past(sel_plan_year, sel_plan_quarter, today_dt)
    current_plan_key = make_plan_key(sel_plan_factory, sel_plan_year, sel_plan_quarter)
    plan_meta_row = conn.execute("SELECT * FROM audit_plans_master WHERE plan_key = ?", (current_plan_key,)).fetchone()
    sched_df = pd.read_sql_query(
        "SELECT * FROM audit_schedule WHERE plan_key = ? ORDER BY id ASC",
        conn,
        params=(current_plan_key,)
    )

    if is_restricted:
        if not scope_dept:
            sched_df = sched_df.iloc[0:0].copy()
        else:
            dept_mask = sched_df["department"].fillna("").apply(clean_text) == scope_dept
            if scope_factory and scope_factory != "الكل":
                dept_mask = dept_mask & (sched_df["factory"].fillna("").apply(clean_text) == scope_factory)
            sched_df = sched_df[dept_mask].copy()

    safe_sel_factory = html.escape(str(sel_plan_factory), quote=True)
    safe_sel_quarter = html.escape(str(sel_plan_quarter), quote=True)

    if plan_meta_row is None and sched_df.empty:
        if period_is_past:
            st.info(f"ℹ️ لا توجد قائمة توزيع مسجلة في الأرشيف لـ **{sel_plan_factory} — {sel_plan_quarter} {sel_plan_year}**. (هذه الفترة منتهية ولا يمكن إنشاء قائمة جديدة لها).")
            return

        if not can_edit_plan:
            st.warning(f"⚠️ لا توجد مراجعات مجدولة لإدارتك في الربع الحالي (**{sel_plan_factory} — {sel_plan_quarter} {sel_plan_year}**) حتى الآن.")
            return

        valid_factories, _, _, _ = _load_plan_master_references(conn, sel_plan_factory)

        with st.container(border=True):
            st.info(f"ℹ️ لم يتم إنشاء قائمة توزيع المراجعين للربع الحالي (**{sel_plan_factory} — {sel_plan_quarter} {sel_plan_year}**) بعد.")
            new_c1, new_c2 = st.columns(2)
            with new_c1:
                if st.button("➕ فتح قائمة توزيع جديدة للربع الحالي", type="primary", width="stretch"):
                    if not has_permission("edit_plan") or is_restricted:
                        st.error("⛔ غير مصرح لك بإنشاء خطة مراجعة.")
                        st.stop()
                    if valid_factories and clean_text(sel_plan_factory) not in valid_factories:
                        st.error(f"❌ المصنع المختار ({sel_plan_factory}) غير مسجل في البيانات المرجعية.")
                        st.stop()
                    conn.execute("""
                        INSERT INTO audit_plans_master (
                            plan_key, factory, plan_year, plan_quarter, plan_status, created_at
                        ) VALUES (?, ?, ?, ?, 'OPEN', ?)
                    """, (current_plan_key, sel_plan_factory, sel_plan_year, sel_plan_quarter, datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
                    conn.commit()
                    clear_db_cache()
                    log_system_event(
                        conn, u_name, u_fname, u_role,
                        action="OPEN_PLAN",
                        target=current_plan_key,
                        details=f"فتح قائمة توزيع جديدة لـ {sel_plan_factory} ({sel_plan_quarter} {sel_plan_year})"
                    )
                    sys_logger.info(f"OPEN_PLAN: plan={current_plan_key} by={u_name}")
                    st.success(f"✅ تم فتح قائمة توزيع **{sel_plan_quarter} {sel_plan_year}** بحالة مسودة (OPEN). أضف الإدارات أدناه.")
                    st.rerun()

            with new_c2:
                existing_plans = conn.execute("SELECT plan_key FROM audit_plans_master ORDER BY created_at DESC").fetchall()
                if existing_plans:
                    if st.button("📋 فتح القائمة مع استنساخ هيكل الإدارات من آخر ربع", width="stretch"):
                        if not has_permission("edit_plan") or is_restricted:
                            st.error("⛔ غير مصرح لك باستنساخ خطة مراجعة.")
                            st.stop()
                        if valid_factories and clean_text(sel_plan_factory) not in valid_factories:
                            st.error(f"❌ المصنع المختار ({sel_plan_factory}) غير مسجل في البيانات المرجعية.")
                            st.stop()

                        src_plan = existing_plans[0]["plan_key"]
                        src_rows = conn.execute("SELECT * FROM audit_schedule WHERE plan_key = ? ORDER BY id ASC", (src_plan,)).fetchall()
                        conn.execute("""
                            INSERT INTO audit_plans_master (
                                plan_key, factory, plan_year, plan_quarter, plan_status, created_at
                            ) VALUES (?, ?, ?, ?, 'OPEN', ?)
                        """, (current_plan_key, sel_plan_factory, sel_plan_year, sel_plan_quarter, datetime.now().strftime("%Y-%m-%d %H:%M:%S")))

                        q_num = sel_plan_quarter.split("Q")[1][0] if "Q" in sel_plan_quarter else "1"
                        seen_clone_depts = set()
                        cloned_cnt = 0
                        for sr in src_rows:
                            sr_dept = clean_text(sr["department"])
                            if not sr_dept or sr_dept in seen_clone_depts:
                                continue
                            clone_audit_num = f"{q_num}/{sel_plan_year}"
                            dup_errs = _find_duplicate_schedule_conflict(
                                conn, sel_plan_factory, sr_dept, clone_audit_num,
                                sel_plan_year, sel_plan_quarter, current_plan_key
                            )
                            if dup_errs:
                                continue
                            seen_clone_depts.add(sr_dept)
                            conn.execute("""
                                INSERT INTO audit_schedule (
                                    factory, department, auditor_name, auditor_dept, audit_number,
                                    planned_day, planned_date, actual_day, actual_date, status, unique_key,
                                    plan_year, plan_quarter, plan_key
                                ) VALUES (?, ?, ?, ?, ?, '', '', '', '', 'مخطط', '', ?, ?, ?)
                            """, (
                                sel_plan_factory, sr_dept, clean_text(sr["auditor_name"]), clean_text(sr["auditor_dept"]),
                                clone_audit_num, sel_plan_year, sel_plan_quarter, current_plan_key
                            ))
                            cloned_cnt += 1
                        conn.commit()
                        clear_db_cache()
                        log_system_event(
                            conn, u_name, u_fname, u_role,
                            action="CLONE_PLAN",
                            target=current_plan_key,
                            details=f"فتح واستنساخ قائمة توزيع ({cloned_cnt} إدارة) من {src_plan}"
                        )
                        sys_logger.info(f"CLONE_PLAN: plan={current_plan_key} from={src_plan} count={cloned_cnt} by={u_name}")
                        st.success(f"✅ تم فتح قائمة الربع الحالي واستنساخ {cloned_cnt} إدارة بتواريخ فارغة جاهزة للجدولة.")
                        st.rerun()
        return

    if plan_meta_row is None:
        conn.execute("""
            INSERT OR IGNORE INTO audit_plans_master (
                plan_key, factory, plan_year, plan_quarter, plan_status, created_at
            ) VALUES (?, ?, ?, ?, 'OPEN', ?)
        """, (current_plan_key, sel_plan_factory, sel_plan_year, sel_plan_quarter, datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
        conn.commit()
        clear_db_cache()
        plan_meta_row = conn.execute("SELECT * FROM audit_plans_master WHERE plan_key = ?", (current_plan_key,)).fetchone()

    plan_status = str(plan_meta_row["plan_status"] or "OPEN").upper()
    is_plan_locked = (plan_status == "APPROVED") or period_is_past or (not can_edit_plan)

    if is_restricted and sched_df.empty:
        st.info(f"ℹ️ لا توجد مراجعات مجدولة لإدارتك (**{scope_dept or 'غير محددة'}**) في **{sel_plan_factory} — {sel_plan_quarter} {sel_plan_year}**.")
        return

    tot_items = len(sched_df)
    done_items = int((sched_df["actual_date"].fillna("").str.strip() != "").sum()) if not sched_df.empty else 0
    rem_items = tot_items - done_items
    pct_items = int(round((done_items / tot_items) * 100)) if tot_items > 0 else 0

    safe_plan_status = html.escape(str(plan_status), quote=True)

    st.markdown(f"""<div style="display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 16px;">
<div style="background: #0F172A; border: 1px solid #334155; border-radius: 12px; padding: 14px 16px;">
<div style="font-size: 12px; color: #94A3B8; font-weight: 700;">إجمالي المراجعات المجدولة</div>
<div style="font-size: 24px; font-weight: 900; color: #FFFFFF; margin-top: 4px;">{tot_items}</div>
<div style="font-size: 11.5px; color: #3B82F6; font-weight: 700; margin-top: 2px;">{safe_sel_quarter} {sel_plan_year}</div>
</div>
<div style="background: #0F172A; border: 1px solid #334155; border-radius: 12px; padding: 14px 16px;">
<div style="font-size: 12px; color: #94A3B8; font-weight: 700;">المراجعات المنفذة (CLOSE)</div>
<div style="font-size: 24px; font-weight: 900; color: #10B981; margin-top: 4px;">{done_items}</div>
<div style="font-size: 11.5px; color: #34D399; font-weight: 700; margin-top: 2px;">مغلقة ومعتمدة</div>
</div>
<div style="background: #0F172A; border: 1px solid #334155; border-radius: 12px; padding: 14px 16px;">
<div style="font-size: 12px; color: #94A3B8; font-weight: 700;">المتبقي قيد التنفيذ</div>
<div style="font-size: 24px; font-weight: 900; color: #F59E0B; margin-top: 4px;">{rem_items}</div>
<div style="font-size: 11.5px; color: #FBBF24; font-weight: 700; margin-top: 2px;">مخطط / مفتوح</div>
</div>
<div style="background: #0F172A; border: 1px solid #334155; border-radius: 12px; padding: 14px 16px;">
<div style="font-size: 12px; color: #94A3B8; font-weight: 700;">نسبة إنجاز القائمة</div>
<div style="font-size: 24px; font-weight: 900; color: #FFFFFF; margin-top: 4px;">{pct_items}%</div>
<div style="font-size: 11.5px; color: #94A3B8; font-weight: 700; margin-top: 2px;">حالة الخطة: {safe_plan_status}</div>
</div>
</div>""", unsafe_allow_html=True)

    if period_is_past:
        st.markdown(f"""<div class="closed-banner">
⏳ أرشيف ربع منتهي: هذه القائمة تخص <strong>{safe_sel_quarter} {sel_plan_year}</strong> وقد انتهت فترتها الزمنية، لذا هي مفتوحة للاطلاع والطباعة فقط.
</div>""", unsafe_allow_html=True)
    elif plan_status == "APPROVED":
        safe_edit_note = html.escape(str(plan_meta_row["last_edit_note"] or ""), quote=True)
        safe_approved_at = html.escape(str(plan_meta_row["approved_at"] or "-"), quote=True)
        edit_note_txt = f" | آخر سبب تعديل: {safe_edit_note}" if safe_edit_note else ""
        st.markdown(f"""<div class="approved-plan-banner">
🔒 حالة القائمة: <strong>معتمدة ومغلقة ضد التعديل العشوائي (APPROVED)</strong> — تاريخ الاعتماد: {safe_approved_at}{edit_note_txt}
</div>""", unsafe_allow_html=True)

        if can_approve_plan:
            with st.expander("⚠️ هل أخطأت في بيانات وتحتاج لتعديل هذه القائمة المعتمدة؟ (فك القفل للتعديل)"):
                st.warning("تنبيه: فك القفل سيتيح لك تعديل أسماء المراجعين أو التواريخ المخططة أو حذف صفوف غير منفذة مضافة بالخطأ في هذه القائمة.")
                unlock_reason = st.text_input("اكتب سبب التعديل (إلزامي للتوثيق):", placeholder="مثال: تصحيح اسم القائم بالمراجعة لإدارة المشتريات")
                if st.button("🔓 تأكيد فك القفل وإتاحة التعديل", type="primary"):
                    if not has_permission("approve_plan") or is_restricted:
                        st.error("⛔ غير مصرح لك بفك قفل الخطة المعتمدة.")
                        st.stop()
                    if not unlock_reason.strip():
                        st.error("❌ يرجى كتابة سبب التعديل أولاً لتوثيق التغيير.")
                    else:
                        conn.execute("""
                            UPDATE audit_plans_master
                            SET plan_status = 'OPEN', last_edit_note = ?
                            WHERE plan_key = ?
                        """, (f"{unlock_reason.strip()} ({datetime.now().strftime('%Y-%m-%d %H:%M')})", current_plan_key))
                        conn.commit()
                        clear_db_cache()
                        log_system_event(
                            conn, u_name, u_fname, u_role,
                            action="UNLOCK_PLAN",
                            target=current_plan_key,
                            details=f"فك قفل خطة معتمدة — السبب: {unlock_reason.strip()}"
                        )
                        sys_logger.warning(f"UNLOCK_PLAN: plan={current_plan_key} reason={unlock_reason.strip()} by={u_name}")
                        st.success("🔓 تم فتح القائمة للتعديل. يمكنك الآن تصحيح البيانات وحفظها ثم إعادة الاعتماد.")
                        st.rerun()
    elif can_edit_plan:
        safe_d_min = html.escape(str(format_date_ar(max(today_dt, q_start_dt))), quote=True)
        safe_d_max = html.escape(str(format_date_ar(q_end_dt)), quote=True)
        st.markdown(f"""<div class="draft-banner">
📝 حالة القائمة: <strong>مسودة قابلة للتعديل والإضافة والحذف (OPEN)</strong> — التواريخ المسموحة داخل هذا الربع: من <strong>{safe_d_min}</strong> إلى <strong>{safe_d_max}</strong>.
</div>""", unsafe_allow_html=True)

    if not period_is_past:
        with st.container(border=True):
            st.markdown('<div style="font-size: 15px; font-weight: 800; color: #F8FAFC; margin-bottom: 10px;">🚀 الانطلاق السريع لتنفيذ مراجعة من هذه القائمة</div>', unsafe_allow_html=True)
            if not sched_df.empty:
                l_c1, l_c2 = st.columns([2.6, 1.4])
                sched_options = {
                    f"[{r['id']}] {r['department']} — المراجع: {r['auditor_name']} | رقم المراجعة: {r['audit_number']} | المخطط: {format_date_ar(r['planned_date']) or 'غير محدد'} ({'✅ منفذة ومغلقة' if r['actual_date'] else '⏳ مخطط'})": dict(r)
                    for _, r in sched_df.iterrows()
                }
                with l_c1:
                    selected_plan_label = st.selectbox("اختر الجهة المراجع عليها:", list(sched_options.keys()), key="launch_select")
                with l_c2:
                    st.markdown('<div style="height: 26px;"></div>', unsafe_allow_html=True)
                    if st.button("▶️ فتح في شاشة التنفيذ", type="primary", width="stretch"):
                        chosen_item = sched_options[selected_plan_label]
                        if is_restricted and clean_text(chosen_item.get("department")) != scope_dept:
                            st.error("⛔ غير مصرح لك بفتح مراجعة خارج نطاق إدارتك.")
                            st.stop()
                        st.session_state["active_schedule_item"] = chosen_item
                        st.success(f"✅ تم تحميل بيانات مراجعة (**{chosen_item['department']}**). انتقل إلى تبويب **(✍️ التنفيذ والتوقيع والـ CAPA)**.")
            else:
                st.info("القائمة فارغة حالياً. أضف الإدارات المستهدفة في هذا الربع من القسم أدناه.")

    if not sched_df.empty and has_permission("view_qualifications"):
        st.caption("🪪 ملفات تأهيل المراجعين (البطاقة الشخصية والشهادات) محفوظة داخل النظام ومتاحة مباشرة من تبويب **(🪪 تأهيل المراجعين والشهادات)**.")

    dup_depts = []
    if not sched_df.empty and not is_restricted:
        conflict_rows = sched_df[
            sched_df["department"].fillna("").apply(clean_text) == sched_df["auditor_dept"].fillna("").apply(clean_text)
        ]
        for _, cr in conflict_rows.iterrows():
            if clean_text(cr["department"]) != "":
                st.warning(f"⚠️ تنبيه حيادية المراجع (ISO 19011): المراجع **{cr['auditor_name']}** تابع لنفس الإدارة المراجع عليها (**{cr['department']}**). يُنصح بتغيير المراجع.")

        dup_depts = sched_df[sched_df["department"].fillna("").apply(clean_text).duplicated(keep=False)]["department"].unique().tolist()
        if dup_depts:
            st.error(f"❌ تنبيه تكرار: الإدارات التالية مكررة أكثر من مرة في نفس القائمة: **{', '.join(dup_depts)}**. يرجى حذف التكرار.")

    valid_factories, valid_depts, auditors_all_df, auditor_lookup = _load_plan_master_references(conn, sel_plan_factory)

    with st.container(border=True):
        st.markdown(f'<div style="font-size: 16px; font-weight: 800; color: #FFFFFF; margin-bottom: 10px;">📋 جدول توزيع المراجعين — {safe_sel_factory} ({safe_sel_quarter} {sel_plan_year})</div>', unsafe_allow_html=True)
        if not sched_df.empty:
            edit_sched_df = sched_df.copy()
            edit_sched_df["حالة_التنفيذ"] = edit_sched_df["actual_date"].apply(
                lambda x: "✅ منفذ (CLOSE)" if str(x or "").strip() != "" else "⏳ مخطط"
            )

            aud_list_opts = auditors_all_df["full_name"].tolist() if not auditors_all_df.empty else []
            dept_edit_opts = sorted(valid_depts) if valid_depts else []

            display_cols = [
                "id", "department", "auditor_name", "auditor_dept",
                "audit_number", "planned_day", "planned_date", "actual_day", "actual_date", "حالة_التنفيذ"
            ]
            if can_edit_plan and not is_plan_locked:
                edit_sched_df["حذف"] = False
                display_cols.append("حذف")

            dynamic_table_height = min(460, max(160, (len(edit_sched_df) + 1) * 38 + 30))

            col_cfg = {
                "id": st.column_config.NumberColumn("م", disabled=True, width="small"),
                "department": (
                    st.column_config.SelectboxColumn("الجهة المراجع عليها", options=dept_edit_opts, width="medium")
                    if dept_edit_opts
                    else st.column_config.TextColumn("الجهة المراجع عليها", width="medium")
                ),
                "auditor_name": (
                    st.column_config.SelectboxColumn("القائم بالمراجعة", options=aud_list_opts, width="medium")
                    if aud_list_opts
                    else st.column_config.TextColumn("القائم بالمراجعة", width="medium")
                ),
                "auditor_dept": st.column_config.TextColumn("الإدارة التابع لها", disabled=True, width="medium"),
                "audit_number": st.column_config.TextColumn("رقم المراجعة", width="small"),
                "planned_day": st.column_config.TextColumn("اليوم المخطط", disabled=True, width="small"),
                "planned_date": st.column_config.TextColumn("التاريخ المخطط (YYYY-MM-DD)", width="medium"),
                "actual_day": st.column_config.TextColumn("اليوم الفعلي", disabled=True, width="small"),
                "actual_date": st.column_config.TextColumn("التاريخ الفعلي", disabled=True, width="small"),
                "حالة_التنفيذ": st.column_config.TextColumn("حالة التنفيذ", disabled=True, width="small"),
            }
            if "حذف" in display_cols:
                col_cfg["حذف"] = st.column_config.CheckboxColumn("حذف؟", default=False, width="small")

            updated_sched = st.data_editor(
                edit_sched_df[display_cols],
                width="stretch",
                hide_index=True,
                height=dynamic_table_height,
                disabled=is_plan_locked,
                column_config=col_cfg,
            )

            if not is_plan_locked and can_edit_plan:
                st.markdown('<div style="height: 8px;"></div>', unsafe_allow_html=True)
                b_c1, b_c2 = st.columns(2)
                with b_c1:
                    if st.button("💾 حفظ التعديلات وحذف الصفوف المحددة", width="stretch"):
                        if not has_permission("edit_plan") or is_restricted:
                            st.error("⛔ غير مصرح لك بتعديل خطة المراجعة.")
                            st.stop()
                        if valid_factories and clean_text(sel_plan_factory) not in valid_factories:
                            st.error(f"❌ المصنع ({sel_plan_factory}) غير مسجل في البيانات المرجعية.")
                            st.stop()

                        orig_by_id = {int(r["id"]): r for _, r in sched_df.iterrows()}
                        min_allowed_dt = max(today_dt, q_start_dt)
                        validation_errs = []
                        ops = []
                        seen_depts_in_batch: dict[str, int] = {}
                        seen_dept_num_in_batch: dict[tuple[str, str], int] = {}

                        for _, r in updated_sched.iterrows():
                            row_id = int(r["id"])
                            orig = orig_by_id.get(row_id, {})
                            is_closed_row = str(orig.get("actual_date") or "").strip() != ""
                            is_marked_delete = bool(r.get("حذف", False))

                            if is_marked_delete:
                                if is_closed_row:
                                    validation_errs.append(f"❌ لا يمكن حذف مراجعة ({orig.get('department', '')}) لأنها منفذة ومغلقة بالفعل!")
                                    continue
                                ops.append(("DELETE", row_id, None, dict(orig)))
                                continue

                            dept_val = clean_text(r["department"])
                            aud_nm_raw = str(r["auditor_name"] or "").strip()
                            aud_nm_c = clean_text(aud_nm_raw)
                            aud_num_val = clean_text(r["audit_number"])
                            plan_d_raw = str(r["planned_date"] or "").strip()

                            if is_closed_row:
                                orig_pd_norm = str(orig.get("planned_date") or "").strip()
                                parsed_curr_pd = _parse_plan_date_strict(plan_d_raw) if plan_d_raw else None
                                curr_pd_norm = parsed_curr_pd.strftime("%Y-%m-%d") if (parsed_curr_pd and parsed_curr_pd != "INVALID") else plan_d_raw
                                changed_protected = (
                                    dept_val != clean_text(orig.get("department"))
                                    or aud_nm_c != clean_text(orig.get("auditor_name"))
                                    or aud_num_val != clean_text(orig.get("audit_number"))
                                    or curr_pd_norm != orig_pd_norm
                                )
                                if changed_protected:
                                    validation_errs.append(f"🔒 لا يمكن تعديل بيانات مراجعة ({orig.get('department', '')}) بعد إغلاقها وتنفيذها فعلياً.")
                                    continue
                                seen_depts_in_batch[dept_val] = row_id
                                seen_dept_num_in_batch[(dept_val, aud_num_val)] = row_id
                                continue

                            if not dept_val:
                                validation_errs.append(f"❌ اسم الإدارة فارغ في الصف رقم ({row_id}).")
                                continue
                            if valid_depts and dept_val not in valid_depts:
                                validation_errs.append(f"❌ الإدارة ({dept_val}) غير مسجلة في البيانات المرجعية لمصنع ({sel_plan_factory}).")
                                continue

                            if not aud_nm_c:
                                validation_errs.append(f"❌ يجب تحديد القائم بالمراجعة لإدارة ({dept_val}).")
                                continue
                            if auditor_lookup and aud_nm_c not in auditor_lookup:
                                validation_errs.append(f"❌ المراجع ({aud_nm_raw}) غير مسجل في جدول فريق المراجعين (`auditors_team`).")
                                continue

                            if not aud_num_val:
                                validation_errs.append(f"❌ يجب إدخال رقم المراجعة لإدارة ({dept_val}).")
                                continue

                            if dept_val in seen_depts_in_batch:
                                validation_errs.append(
                                    f"❌ تكرار غير مسموح: الإدارة ({dept_val}) مكررة في نفس القائمة (الصف {seen_depts_in_batch[dept_val]} والصف {row_id})."
                                )
                                continue
                            seen_depts_in_batch[dept_val] = row_id

                            if (dept_val, aud_num_val) in seen_dept_num_in_batch:
                                validation_errs.append(
                                    f"❌ تكرار غير مسموح: الإدارة ({dept_val}) بنفس رقم المراجعة ({aud_num_val})."
                                )
                                continue
                            seen_dept_num_in_batch[(dept_val, aud_num_val)] = row_id

                            other_dup = conn.execute(
                                """
                                SELECT id, plan_key FROM audit_schedule
                                WHERE TRIM(COALESCE(factory, '')) = ?
                                  AND TRIM(COALESCE(department, '')) = ?
                                  AND TRIM(COALESCE(audit_number, '')) = ?
                                  AND plan_key != ?
                                LIMIT 1
                                """,
                                (clean_text(sel_plan_factory), dept_val, aud_num_val, current_plan_key),
                            ).fetchone()
                            if other_dup:
                                validation_errs.append(
                                    f"❌ رقم المراجعة ({aud_num_val}) لإدارة ({dept_val}) مستخدم بالفعل في خطة أخرى ({other_dup['plan_key']})."
                                )
                                continue

                            plan_day = ""
                            plan_d_norm = ""
                            orig_plan_d = str(orig.get("planned_date") or "").strip()

                            if plan_d_raw:
                                parsed_pd = _parse_plan_date_strict(plan_d_raw)
                                if parsed_pd == "INVALID":
                                    validation_errs.append(f"❌ صيغة التاريخ المخطط ({plan_d_raw}) لإدارة ({dept_val}) غير صحيحة. استخدم YYYY-MM-DD.")
                                    continue
                                if parsed_pd < q_start_dt or parsed_pd > q_end_dt:
                                    validation_errs.append(
                                        f"❌ التاريخ المخطط ({plan_d_raw}) لإدارة ({dept_val}) خارج نطاق {sel_plan_quarter} {sel_plan_year} ({q_start_dt} إلى {q_end_dt})!"
                                    )
                                    continue
                                plan_d_norm = parsed_pd.strftime("%Y-%m-%d")
                                if plan_d_norm != orig_plan_d and parsed_pd < min_allowed_dt:
                                    validation_errs.append(
                                        f"❌ التاريخ المخطط المعدّل ({plan_d_raw}) لإدارة ({dept_val}) يجب ألا يكون في الماضي (الحد الأدنى {min_allowed_dt})!"
                                    )
                                    continue
                                plan_day = get_arabic_day_name(parsed_pd)

                            if auditor_lookup and aud_nm_c in auditor_lookup:
                                aud_nm_save, aud_dp = auditor_lookup[aud_nm_c]
                            else:
                                aud_nm_save = aud_nm_raw
                                aud_dp = clean_text(r["auditor_dept"])

                            ops.append(("UPDATE", row_id, (
                                dept_val,
                                aud_nm_save,
                                aud_dp,
                                aud_num_val,
                                plan_day,
                                plan_d_norm,
                                row_id
                            ), dict(orig)))

                        if validation_errs:
                            for e in validation_errs:
                                st.error(e)
                            st.warning("⚠️ لم يتم حفظ أي تعديلات لتجنب الحفظ الجزئي. صحح الأخطاء أعلاه ثم أعد المحاولة.")
                        else:
                            try:
                                cur = conn.cursor()
                                deleted_items = []
                                updated_items = []
                                for op_type, row_id, params, orig_info in ops:
                                    if op_type == "DELETE":
                                        cur.execute("DELETE FROM audit_schedule WHERE id = ?", (row_id,))
                                        deleted_items.append((row_id, orig_info))
                                    else:
                                        cur.execute("""
                                            UPDATE audit_schedule
                                            SET department = ?, auditor_name = ?, auditor_dept = ?,
                                                audit_number = ?, planned_day = ?, planned_date = ?
                                            WHERE id = ?
                                        """, params)
                                        changed = (
                                            params[0] != clean_text(orig_info.get("department"))
                                            or clean_text(params[1]) != clean_text(orig_info.get("auditor_name"))
                                            or params[3] != clean_text(orig_info.get("audit_number"))
                                            or params[5] != str(orig_info.get("planned_date") or "").strip()
                                        )
                                        if changed:
                                            updated_items.append(
                                                f"[{row_id}] {params[0]} ({params[1]} | {params[3]} | {params[5] or 'بدون تاريخ'})"
                                            )
                                conn.commit()
                                clear_db_cache()

                                for del_id, del_orig in deleted_items:
                                    log_system_event(
                                        conn, u_name, u_fname, u_role,
                                        action="DELETE_PLAN_ITEM",
                                        target=f"{current_plan_key}:row_{del_id}",
                                        details=(
                                            f"حذف صف من الخطة — الإدارة: {del_orig.get('department', '')} | "
                                            f"المراجع: {del_orig.get('auditor_name', '')} | "
                                            f"رقم المراجعة: {del_orig.get('audit_number', '')}"
                                        )
                                    )
                                    sys_logger.info(
                                        f"DELETE_PLAN_ITEM: plan={current_plan_key} id={del_id} dept={del_orig.get('department')} by={u_name}"
                                    )

                                if updated_items or not deleted_items:
                                    upd_detail = (
                                        f"تحديث {len(updated_items)} صف: " + " ؛ ".join(updated_items[:10])
                                        if updated_items
                                        else "حفظ جدول الخطة (دون تغييرات في الحقول)"
                                    )
                                    log_system_event(
                                        conn, u_name, u_fname, u_role,
                                        action="UPDATE_PLAN",
                                        target=current_plan_key,
                                        details=upd_detail
                                    )
                                    sys_logger.info(
                                        f"UPDATE_PLAN: plan={current_plan_key} updated={len(updated_items)} deleted={len(deleted_items)} by={u_name}"
                                    )

                                msg = "✅ تم حفظ جميع التعديلات وتحديث إدارات المراجعين تلقائياً."
                                if deleted_items:
                                    msg += f" (تم حذف عدد {len(deleted_items)} صف)."
                                st.success(msg)
                                st.rerun()
                            except Exception as ex:
                                conn.rollback()
                                sys_logger.exception(f"Error updating plan {current_plan_key}: {ex}")
                                st.error(f"خطأ أثناء الحفظ: {ex}")

                with b_c2:
                    if can_approve_plan:
                        if st.button("✅ اعتماد القائمة وقفلها ضد التعديل (APPROVED)", type="primary", width="stretch"):
                            if not has_permission("approve_plan") or is_restricted:
                                st.error("⛔ غير مصرح لك باعتماد الخطة.")
                                st.stop()
                            latest_rows = conn.execute(
                                "SELECT * FROM audit_schedule WHERE plan_key = ? ORDER BY id ASC",
                                (current_plan_key,),
                            ).fetchall()
                            if not latest_rows:
                                st.error("❌ لا يمكن اعتماد قائمة فارغة. أضف إدارة واحدة على الأقل أولاً.")
                                st.stop()

                            approve_errs = []
                            seen_app_depts = set()
                            for lr in latest_rows:
                                d_c = clean_text(lr["department"])
                                a_c = clean_text(lr["auditor_name"])
                                n_c = clean_text(lr["audit_number"])
                                pd_c = str(lr["planned_date"] or "").strip()
                                if not d_c or not a_c or not n_c or not pd_c:
                                    approve_errs.append(f"• الصف [{lr['id']}] ({d_c or 'بدون إدارة'}) يفتقد بيانات إلزامية (الإدارة/المراجع/رقم المراجعة/التاريخ المخطط).")
                                if d_c in seen_app_depts:
                                    approve_errs.append(f"• الإدارة ({d_c}) مكررة في القائمة.")
                                seen_app_depts.add(d_c)

                            if dup_depts or approve_errs:
                                st.error("❌ تعذّر اعتماد القائمة للأسباب التالية:\n" + "\n".join(approve_errs or ["وجود إدارات مكررة في القائمة."]))
                            else:
                                conn.execute("""
                                    UPDATE audit_plans_master
                                    SET plan_status = 'APPROVED', approved_at = ?
                                    WHERE plan_key = ?
                                """, (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), current_plan_key))
                                conn.commit()
                                clear_db_cache()
                                log_system_event(
                                    conn, u_name, u_fname, u_role,
                                    action="APPROVE_PLAN",
                                    target=current_plan_key,
                                    details=f"اعتماد وقفل خطة {sel_plan_factory} ({sel_plan_quarter} {sel_plan_year}) — عدد المراجعات: {len(latest_rows)}"
                                )
                                sys_logger.info(f"APPROVE_PLAN: plan={current_plan_key} by={u_name}")
                                st.success("🔒 تم اعتماد قائمة التوزيع وقفلها بنجاح!")
                                st.rerun()
                    else:
                        st.info("ℹ️ اعتماد الخطة النهائي متاح لمدير الجودة فقط.")

    if not is_plan_locked and can_edit_plan:
        with st.expander("➕ إضافة إدارة جديدة إلى قائمة الربع الحالي", expanded=sched_df.empty):
            depts_fac_df = pd.read_sql_query(
                "SELECT DISTINCT department FROM departments_master WHERE TRIM(COALESCE(factory, '')) = ? AND TRIM(COALESCE(department, '')) != ''",
                conn,
                params=(clean_text(sel_plan_factory),)
            )
            if depts_fac_df.empty:
                depts_fac_df = pd.read_sql_query(
                    "SELECT DISTINCT department FROM departments_master WHERE TRIM(COALESCE(department, '')) != ''",
                    conn,
                )

            existing_depts_in_plan = {clean_text(d) for d in sched_df["department"].tolist()} if not sched_df.empty else set()
            all_dept_opts = [clean_text(d) for d in depts_fac_df["department"].tolist() if clean_text(d)] if not depts_fac_df.empty else []
            remaining_depts = [d for d in all_dept_opts if d not in existing_depts_in_plan]

            min_picker_dt = max(today_dt, q_start_dt)
            default_picker_dt = min_picker_dt if min_picker_dt <= q_end_dt else q_end_dt

            ac1, ac2, ac3, ac4 = st.columns(4)
            with ac1:
                dept_choices = remaining_depts if remaining_depts else all_dept_opts
                new_dept = st.selectbox("الجهة المراجع عليها:", dept_choices, key="add_q_dept") if dept_choices else st.text_input("الجهة المراجع عليها:", key="add_q_dept_txt")
            with ac2:
                aud_opts = auditors_all_df["full_name"].tolist() if not auditors_all_df.empty else []
                new_aud = st.selectbox("القائم بالمراجعة:", aud_opts, key="add_q_aud") if aud_opts else st.text_input("القائم بالمراجعة:", key="add_q_aud_txt")
            with ac3:
                default_aud_dept = ""
                new_aud_c = clean_text(new_aud)
                if new_aud_c in auditor_lookup:
                    default_aud_dept = auditor_lookup[new_aud_c][1]
                new_aud_dept = st.text_input(
                    "الإدارة التابع لها المراجع (تلقائي):",
                    value=default_aud_dept,
                    disabled=True if auditor_lookup else False,
                    key=f"add_q_aud_dept_{new_aud}"
                )
            with ac4:
                q_num_def = sel_plan_quarter.split("Q")[1][0] if "Q" in sel_plan_quarter else "1"
                new_aud_num = st.text_input("رقم المراجعة:", value=f"{q_num_def}/{sel_plan_year}", key="add_q_num")

            ac5, ac6 = st.columns([1.5, 2.5])
            with ac5:
                new_plan_date = st.date_input(
                    "التاريخ المخطط للتنفيذ (داخل الربع الحالي):",
                    value=default_picker_dt,
                    min_value=min_picker_dt,
                    max_value=q_end_dt,
                    key="add_q_date"
                )
            with ac6:
                new_dept_c = clean_text(new_dept)
                if new_dept_c and new_aud_dept and new_dept_c == clean_text(new_aud_dept):
                    st.warning(f"⚠️ تنبيه: المراجع ({new_aud}) ينتمي لنفس الإدارة المراجع عليها ({new_dept_c})!")
                if new_dept_c in existing_depts_in_plan:
                    st.error(f"❌ تنبيه: إدارة ({new_dept_c}) مضافة بالفعل في قائمة {sel_plan_quarter}!")

            if st.button("➕ إدراج الإدارة في قائمة الربع الحالي", type="primary"):
                if not has_permission("edit_plan") or is_restricted:
                    st.error("⛔ غير مصرح لك بإضافة صفوف للخطة.")
                    st.stop()

                new_dept_c = clean_text(new_dept)
                new_aud_c = clean_text(new_aud)
                new_num_c = clean_text(new_aud_num)

                add_errs = []
                if valid_factories and clean_text(sel_plan_factory) not in valid_factories:
                    add_errs.append(f"❌ المصنع ({sel_plan_factory}) غير مسجل في البيانات المرجعية.")
                if not new_dept_c:
                    add_errs.append("❌ يجب تحديد الجهة المراجع عليها.")
                elif valid_depts and new_dept_c not in valid_depts:
                    add_errs.append(f"❌ الإدارة ({new_dept_c}) غير مسجلة في البيانات المرجعية لمصنع ({sel_plan_factory}).")
                if not new_aud_c:
                    add_errs.append("❌ يجب تحديد القائم بالمراجعة.")
                elif auditor_lookup and new_aud_c not in auditor_lookup:
                    add_errs.append(f"❌ المراجع ({new_aud}) غير مسجل في جدول فريق المراجعين.")
                if not new_num_c:
                    add_errs.append("❌ يجب إدخال رقم المراجعة.")
                if new_plan_date < min_picker_dt or new_plan_date > q_end_dt:
                    add_errs.append(
                        f"❌ التاريخ يجب أن يكون داخل نطاق {sel_plan_quarter} {sel_plan_year} ({format_date_ar(min_picker_dt)} إلى {format_date_ar(q_end_dt)})."
                    )

                add_errs.extend(
                    _find_duplicate_schedule_conflict(
                        conn, sel_plan_factory, new_dept_c, new_num_c,
                        sel_plan_year, sel_plan_quarter, current_plan_key
                    )
                )

                if add_errs:
                    for err_m in add_errs:
                        st.error(err_m)
                else:
                    if auditor_lookup and new_aud_c in auditor_lookup:
                        save_aud_name, save_aud_dept = auditor_lookup[new_aud_c]
                    else:
                        save_aud_name, save_aud_dept = str(new_aud or "").strip(), clean_text(new_aud_dept)

                    conn.execute("""
                        INSERT INTO audit_schedule (
                            factory, department, auditor_name, auditor_dept, audit_number,
                            planned_day, planned_date, actual_day, actual_date, status, unique_key,
                            plan_year, plan_quarter, plan_key
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, '', '', 'مخطط', '', ?, ?, ?)
                    """, (
                        sel_plan_factory, new_dept_c, save_aud_name, save_aud_dept, new_num_c,
                        get_arabic_day_name(new_plan_date), new_plan_date.strftime("%Y-%m-%d"),
                        sel_plan_year, sel_plan_quarter, current_plan_key
                    ))
                    conn.commit()
                    clear_db_cache()
                    log_system_event(
                        conn, u_name, u_fname, u_role,
                        action="ADD_PLAN_ITEM",
                        target=current_plan_key,
                        details=f"إضافة إدارة ({new_dept_c}) — المراجع: {save_aud_name} — رقم المراجعة: {new_num_c} — الموعد: {new_plan_date.strftime('%Y-%m-%d')}"
                    )
                    sys_logger.info(f"ADD_PLAN_ITEM: plan={current_plan_key} dept={new_dept_c} num={new_num_c} by={u_name}")
                    st.success(f"✅ تمت إضافة (**{new_dept_c}**) إلى قائمة {sel_plan_quarter} {sel_plan_year}.")
                    st.rerun()