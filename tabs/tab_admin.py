import os
import html
from datetime import datetime
import pandas as pd
import streamlit as st
from database import hash_pin_pbkdf2, log_system_event, clear_db_cache
from auth import ROLE_LABELS_AR, get_current_user
from logger_setup import LOG_FILE_PATH, sys_logger
from backup_manager import get_backup_config, create_full_zip_backup, list_local_backups, LOCAL_BACKUP_DIR
from email_notifier import _get_smtp_config, send_html_email, run_automated_capa_reminders, _wrap_qms_email_template


def _has_duplicate_user_field(conn, field_name: str, value: str, exclude_id: int | None = None) -> bool:
    """التحقق من تكرار username أو full_name بصيغة غير حساسة لحالة الأحرف والمسافات."""
    if field_name not in ("username", "full_name"):
        raise ValueError(f"Unsupported user field: {field_name}")
    clean_val = str(value or "").strip()
    if not clean_val:
        return False
    if exclude_id is not None:
        row = conn.execute(
            f"SELECT id FROM users_sign WHERE LOWER(TRIM(COALESCE({field_name}, ''))) = LOWER(?) AND id != ? LIMIT 1",
            (clean_val, exclude_id),
        ).fetchone()
    else:
        row = conn.execute(
            f"SELECT id FROM users_sign WHERE LOWER(TRIM(COALESCE({field_name}, ''))) = LOWER(?) LIMIT 1",
            (clean_val,),
        ).fetchone()
    return row is not None


def render_tab_admin(conn):
    curr_user = get_current_user() or {}
    curr_role = str(curr_user.get("role") or "").lower().strip()
    if curr_role != "admin":
        st.error("⛔ غير مصرح لك بالدخول إلى هذه الصفحة. هذه الصلاحية مخصصة لمدير النظام (Admin) فقط.")
        return

    cols_users = {r[1] for r in conn.execute("PRAGMA table_info(users_sign)").fetchall()}
    has_pin_hash_col = "pin_hash" in cols_users

    st.markdown("""<div style="background: rgba(15, 23, 42, 0.85); border: 1px solid #334155; border-right: 4px solid #10B981; border-radius: 12px; padding: 14px 20px; margin-bottom: 16px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px;">
<div>
<div style="font-size: 18px; font-weight: 800; color: #FFFFFF;">🛡️ إدارة الصلاحيات والحوكمة وسجل التدقيق المركزي</div>
<div style="font-size: 13px; color: #94A3B8; margin-top: 2px;">التحكم في حسابات المستخدمين (users_sign)، الأدوار الوظيفية، ومراقبة سجل النظام (system_audit_log & logs/system.log)</div>
</div>
<div style="background: rgba(16, 185, 129, 0.14); border: 1px solid rgba(16, 185, 129, 0.4); color: #34D399; padding: 6px 14px; border-radius: 8px; font-size: 12.5px; font-weight: 700;">Enterprise Security & Audit</div>
</div>""", unsafe_allow_html=True)

    sub_t1, sub_t2, sub_t3, sub_t4 = st.tabs([
        "👥 إدارة المستخدمين والصلاحيات (users_sign)",
        "📜 سجل التدقيق المركزي (system_audit_log)",
        "🖥️ سجل السيرفر الدوّار (logs/system.log)",
        "💾 النسخ الاحتياطي وإعدادات البريد (Backup & SMTP)",
    ])

    # 1. إدارة المستخدمين والصلاحيات
    with sub_t1:
        users_df = pd.read_sql_query("""
            SELECT id, full_name, username, role, department, factory, is_active, failed_attempts, locked_until
            FROM users_sign
            ORDER BY id ASC
        """, conn)

        with st.container(border=True):
            st.markdown('<div style="font-size: 15px; font-weight: 800; color: #F8FAFC; margin-bottom: 8px;">📋 قائمة المستخدمين المسجلين</div>', unsafe_allow_html=True)
            if not users_df.empty:
                disp_df = users_df.copy()
                disp_df["المسمى الوظيفي"] = disp_df["role"].map(
                    lambda r: ROLE_LABELS_AR.get(str(r or "").lower().strip(), r)
                )
                disp_df["الحالة"] = disp_df["is_active"].apply(lambda x: "✅ نشط" if int(x or 0) == 1 else "⛔ معطل")
                st.dataframe(
                    disp_df[["id", "full_name", "username", "المسمى الوظيفي", "department", "factory", "الحالة", "failed_attempts", "locked_until"]],
                    width="stretch",
                    hide_index=True,
                )

        c_edit, c_add = st.columns(2)
        with c_edit:
            with st.container(border=True):
                st.markdown('<div style="font-size: 15px; font-weight: 800; color: #F8FAFC; margin-bottom: 8px;">✏️ تعديل صلاحيات / كلمة مرور مستخدم قائم</div>', unsafe_allow_html=True)
                if not users_df.empty:
                    u_opts = {f"[{r['id']}] {r['full_name']} ({r['username']})": dict(r) for _, r in users_df.iterrows()}
                    sel_u_lbl = st.selectbox("اختر المستخدم:", list(u_opts.keys()), key="adm_sel_user")
                    u_obj = u_opts[sel_u_lbl]
                    target_uid = int(u_obj["id"])

                    role_keys = list(ROLE_LABELS_AR.keys())
                    curr_target_role = str(u_obj.get("role") or "").lower().strip()
                    curr_role_idx = role_keys.index(curr_target_role) if curr_target_role in role_keys else 2

                    new_fname = st.text_input("الاسم الكامل (يظهر في التوقيعات):", value=str(u_obj.get("full_name") or ""), key=f"adm_ed_fname_{target_uid}")
                    new_uname = st.text_input("اسم الدخول (Username):", value=str(u_obj.get("username") or ""), key=f"adm_ed_uname_{target_uid}")
                    new_role = st.selectbox(
                        "الدور الوظيفي (Role):",
                        options=role_keys,
                        index=curr_role_idx,
                        format_func=lambda k: ROLE_LABELS_AR[k],
                        key=f"adm_ed_role_{target_uid}",
                    )
                    new_dept = st.text_input("الإدارة:", value=str(u_obj.get("department") or ""), key=f"adm_ed_dept_{target_uid}")
                    new_fac = st.text_input("المصنع:", value=str(u_obj.get("factory") or ""), key=f"adm_ed_fac_{target_uid}")
                    new_active = st.checkbox(
                        "الحساب نشط (مسموح له بالدخول والتوقيع)",
                        value=bool(int(u_obj.get("is_active") or 0) == 1),
                        key=f"adm_ed_act_{target_uid}",
                    )
                    reset_pin = st.text_input(
                        "تعيين كلمة مرور / PIN جديدة (اتركها فارغة للإبقاء على الحالية):",
                        type="password",
                        key=f"adm_ed_pin_{target_uid}",
                    )

                    if st.button("💾 حفظ تحديثات المستخدم", type="primary", width="stretch", key=f"adm_ed_save_{target_uid}"):
                        fname_clean = new_fname.strip()
                        uname_clean = new_uname.strip()
                        role_clean = str(new_role or "auditor").lower().strip()
                        dept_clean = new_dept.strip()
                        fac_clean = new_fac.strip()
                        pin_clean = reset_pin.strip()

                        is_self = curr_user.get("id") == target_uid
                        was_active_admin = curr_target_role == "admin" and int(u_obj.get("is_active") or 0) == 1
                        other_active_admins = conn.execute(
                            "SELECT COUNT(*) FROM users_sign WHERE LOWER(TRIM(COALESCE(role, ''))) = 'admin' AND is_active = 1 AND id != ?",
                            (target_uid,),
                        ).fetchone()[0]

                        if not fname_clean or not uname_clean:
                            st.error("❌ يرجى إدخال الاسم الكامل واسم الدخول.")
                        elif is_self and not new_active:
                            st.error("⛔ لا يمكنك تعطيل حسابك الشخصي أثناء تسجيل الدخول.")
                        elif was_active_admin and (not new_active or role_clean != "admin") and other_active_admins == 0:
                            st.error("⛔ لا يمكن تعطيل أو تخفيض صلاحية آخر مدير نظام (Admin) نشط في النظام.")
                        elif _has_duplicate_user_field(conn, "username", uname_clean, exclude_id=target_uid):
                            st.error("❌ اسم الدخول (Username) مستخدم بالفعل لحساب آخر.")
                        elif _has_duplicate_user_field(conn, "full_name", fname_clean, exclude_id=target_uid):
                            st.error("❌ الاسم الكامل مسجل بالفعل لحساب آخر.")
                        else:
                            if pin_clean:
                                hashed_pbkdf2 = hash_pin_pbkdf2(pin_clean)
                                now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                                if has_pin_hash_col:
                                    conn.execute("""
                                        UPDATE users_sign
                                        SET full_name = ?, username = ?, role = ?, department = ?, factory = ?, is_active = ?,
                                            pin_hash = '', pin_pbkdf2 = ?, pin_migrated_at = ?, failed_attempts = 0, locked_until = NULL
                                        WHERE id = ?
                                    """, (fname_clean, uname_clean, role_clean, dept_clean, fac_clean, 1 if new_active else 0, hashed_pbkdf2, now_ts, target_uid))
                                else:
                                    conn.execute("""
                                        UPDATE users_sign
                                        SET full_name = ?, username = ?, role = ?, department = ?, factory = ?, is_active = ?,
                                            pin_pbkdf2 = ?, pin_migrated_at = ?, failed_attempts = 0, locked_until = NULL
                                        WHERE id = ?
                                    """, (fname_clean, uname_clean, role_clean, dept_clean, fac_clean, 1 if new_active else 0, hashed_pbkdf2, now_ts, target_uid))
                            else:
                                conn.execute("""
                                    UPDATE users_sign
                                    SET full_name = ?, username = ?, role = ?, department = ?, factory = ?, is_active = ?,
                                        failed_attempts = 0, locked_until = NULL
                                    WHERE id = ?
                                """, (fname_clean, uname_clean, role_clean, dept_clean, fac_clean, 1 if new_active else 0, target_uid))
                            conn.commit()
                            clear_db_cache()
                            log_system_event(
                                conn,
                                username=curr_user.get("username", ""),
                                full_name=curr_user.get("full_name", ""),
                                role="admin",
                                action="UPDATE_USER",
                                target=f"users_sign:{target_uid}",
                                details=f"تعديل بيانات/صلاحيات ({fname_clean}) إلى دور ({role_clean}) — نشط={new_active}"
                            )
                            sys_logger.info(f"ADMIN_UPDATE_USER: target={fname_clean} new_role={role_clean} active={new_active} by={curr_user.get('username')}")
                            st.success("✅ تم تحديث بيانات وصلاحيات المستخدم بنجاح.")
                            st.rerun()

        with c_add:
            with st.container(border=True):
                st.markdown('<div style="font-size: 15px; font-weight: 800; color: #F8FAFC; margin-bottom: 8px;">➕ إضافة مستخدم جديد للنظام</div>', unsafe_allow_html=True)
                with st.form("add_new_user_form", clear_on_submit=True):
                    add_fname = st.text_input("الاسم الكامل (يظهر في التوقيعات):")
                    add_uname = st.text_input("اسم الدخول (Username):")
                    add_role = st.selectbox(
                        "الدور الوظيفي:",
                        options=list(ROLE_LABELS_AR.keys()),
                        index=2,
                        format_func=lambda k: ROLE_LABELS_AR[k],
                    )
                    add_dept = st.text_input("الإدارة التابع لها:")
                    add_fac = st.selectbox("المصنع:", ["فيرست ورق", "باك لاين", "الكل"])
                    add_pin = st.text_input("كلمة المرور / رمز التوقيع (PIN):", type="password")
                    add_btn = st.form_submit_button("➕ إنشاء الحساب", type="primary", width="stretch")

                    if add_btn:
                        add_fname_c = add_fname.strip()
                        add_uname_c = add_uname.strip()
                        add_pin_c = add_pin.strip()
                        add_role_c = str(add_role or "auditor").lower().strip()
                        add_dept_c = add_dept.strip()

                        if not add_fname_c or not add_uname_c or not add_pin_c:
                            st.error("❌ يرجى إدخال الاسم الكامل واسم الدخول وكلمة المرور.")
                        elif _has_duplicate_user_field(conn, "username", add_uname_c):
                            st.error("❌ اسم الدخول (Username) مسجل مسبقاً لمستخدم آخر.")
                        elif _has_duplicate_user_field(conn, "full_name", add_fname_c):
                            st.error("❌ الاسم الكامل مسجل مسبقاً لمستخدم آخر.")
                        else:
                            hashed_pbkdf2 = hash_pin_pbkdf2(add_pin_c)
                            now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                            if has_pin_hash_col:
                                conn.execute("""
                                    INSERT INTO users_sign (
                                        full_name, username, role, department, factory, is_active, pin_hash, pin_pbkdf2, pin_migrated_at
                                    ) VALUES (?, ?, ?, ?, ?, 1, '', ?, ?)
                                """, (add_fname_c, add_uname_c, add_role_c, add_dept_c, add_fac, hashed_pbkdf2, now_ts))
                            else:
                                conn.execute("""
                                    INSERT INTO users_sign (
                                        full_name, username, role, department, factory, is_active, pin_pbkdf2, pin_migrated_at
                                    ) VALUES (?, ?, ?, ?, ?, 1, ?, ?)
                                """, (add_fname_c, add_uname_c, add_role_c, add_dept_c, add_fac, hashed_pbkdf2, now_ts))
                            conn.commit()
                            clear_db_cache()
                            log_system_event(
                                conn,
                                username=curr_user.get("username", ""),
                                full_name=curr_user.get("full_name", ""),
                                role="admin",
                                action="CREATE_USER",
                                target="users_sign",
                                details=f"إنشاء حساب جديد: {add_fname_c} ({add_role_c})"
                            )
                            sys_logger.info(f"ADMIN_CREATE_USER: name={add_fname_c} role={add_role_c} by={curr_user.get('username')}")
                            st.success(f"✅ تم إنشاء حساب ({add_fname_c}) بنجاح.")
                            st.rerun()

    # 2. سجل التدقيق المركزي (system_audit_log)
    with sub_t2:
        log_df = pd.read_sql_query(
            "SELECT id, event_time, username, full_name, role, action, target, details FROM system_audit_log ORDER BY id DESC LIMIT 500",
            conn,
        )
        with st.container(border=True):
            f_c1, f_c2 = st.columns([2.5, 1])
            with f_c1:
                q_log = st.text_input("بحث في سجل التدقيق:", placeholder="ابحث باسم المستخدم، نوع الحدث، أو التفاصيل...", key="adm_log_q")
            if q_log.strip() and not log_df.empty:
                ql = q_log.strip().lower()
                log_df = log_df[log_df.apply(lambda r: r.astype(str).str.lower().str.contains(ql, regex=False).any(), axis=1)]
            with f_c2:
                st.markdown('<div style="height: 26px;"></div>', unsafe_allow_html=True)
                st.download_button(
                    "📥 تصدير سجل التدقيق CSV",
                    data=log_df.to_csv(index=False).encode("utf-8-sig"),
                    file_name="system_audit_log.csv",
                    mime="text/csv",
                    width="stretch",
                )
            st.dataframe(log_df, width="stretch", hide_index=True, height=450)

    # 3. سجل السيرفر الدوّار (logs/system.log)
    with sub_t3:
        with st.container(border=True):
            safe_log_path = html.escape(str(LOG_FILE_PATH), quote=True)
            st.markdown(f'<div style="font-size: 14px; font-weight: 700; color: #CBD5E1; margin-bottom: 8px;">📂 مسار الملف: <code>{safe_log_path}</code> (Rotating 5MB x 5)</div>', unsafe_allow_html=True)
            if os.path.exists(LOG_FILE_PATH):
                with open(LOG_FILE_PATH, "r", encoding="utf-8", errors="replace") as lf:
                    lines = lf.readlines()[-150:]
                st.code("".join(lines) if lines else "الملف فارغ حالياً.", language="log")
            else:
                st.info("لم يتم إنشاء ملف السجل بعد.")

    # 4. النسخ الاحتياطي وإعدادات البريد (Backup & SMTP)
    with sub_t4:
        col_bk, col_smtp = st.columns(2)

        with col_bk:
            with st.container(border=True):
                st.markdown('<div style="font-size: 15px; font-weight: 800; color: #F8FAFC; margin-bottom: 8px;">💾 إدارة النسخ الاحتياطي الكامل (DB + Evidence ZIP)</div>', unsafe_allow_html=True)
                bk_cfg = get_backup_config(conn)
                bk_net_in = st.text_input(
                    "مسار حفظ النسخ الاحتياطية على الشبكة (اختياري):",
                    value=bk_cfg.get("backup_network_dir", ""),
                    placeholder=r"\\server\share\QMS_Backups",
                    key="adm_bk_net_dir",
                )
                bk_c1, bk_c2 = st.columns(2)
                with bk_c1:
                    try:
                        def_ret = max(5, int(bk_cfg.get("backup_retention") or 30))
                    except ValueError:
                        def_ret = 30
                    bk_ret_in = st.number_input("عدد النسخ المحتفظ بها (Retention):", min_value=5, max_value=365, value=def_ret, key="adm_bk_ret")
                with bk_c2:
                    st.markdown('<div style="height: 26px;"></div>', unsafe_allow_html=True)
                    bk_auto_in = st.checkbox("تفعيل النسخ اليومي التلقائي", value=(bk_cfg.get("auto_daily_backup", "1") == "1"), key="adm_bk_auto")

                bk_btn_c1, bk_btn_c2 = st.columns(2)
                with bk_btn_c1:
                    if st.button("💾 حفظ إعدادات النسخ", width="stretch", key="adm_bk_save_cfg"):
                        conn.execute("INSERT OR REPLACE INTO app_config (cfg_key, cfg_value) VALUES ('backup_network_dir', ?)", (bk_net_in.strip(),))
                        conn.execute("INSERT OR REPLACE INTO app_config (cfg_key, cfg_value) VALUES ('backup_retention', ?)", (str(int(bk_ret_in)),))
                        conn.execute("INSERT OR REPLACE INTO app_config (cfg_key, cfg_value) VALUES ('auto_daily_backup', ?)", ("1" if bk_auto_in else "0",))
                        conn.commit()
                        clear_db_cache()
                        log_system_event(
                            conn, curr_user.get("username", ""), curr_user.get("full_name", ""), "admin",
                            action="UPDATE_BACKUP_CONFIG", target="app_config",
                            details=f"تحديث إعدادات النسخ الاحتياطي (Retention={int(bk_ret_in)}, Auto={bk_auto_in})"
                        )
                        st.success("✅ تم حفظ إعدادات النسخ الاحتياطي.")
                        st.rerun()
                with bk_btn_c2:
                    if st.button("📦 إنشاء نسخة احتياطية الآن (ZIP)", type="primary", width="stretch", key="adm_bk_run_now"):
                        res = create_full_zip_backup(conn=conn, is_auto_daily=False)
                        if res.get("status") == "success":
                            log_system_event(
                                conn, curr_user.get("username", ""), curr_user.get("full_name", ""), "admin",
                                action="MANUAL_FULL_BACKUP", target=res["filename"],
                                details=f"إنشاء نسخة احتياطية كاملة ({res['size_mb']} MB) | Network={res.get('network_copied')}"
                            )
                            st.success(f"✅ تم إنشاء النسخة: `{res['filename']}` ({res['size_mb']} MB)")
                            if res.get("network_error"):
                                st.warning(res["network_error"])
                            st.rerun()
                        else:
                            st.error(f"❌ فشل إنشاء النسخة: {res.get('message', 'خطأ غير معروف')}")

                backups_list = list_local_backups()
                if backups_list:
                    st.caption(f"📁 النسخ الاحتياطية المحلية المتاحة ({len(backups_list)}):")
                    bk_df = pd.DataFrame(backups_list)[["filename", "type", "size_mb", "created_at"]].rename(columns={
                        "filename": "اسم الملف",
                        "type": "النوع",
                        "size_mb": "الحجم (MB)",
                        "created_at": "تاريخ الإنشاء",
                    })
                    st.dataframe(bk_df, width="stretch", hide_index=True, height=210)
                    sel_bk_name = st.selectbox("اختر نسخة لتحميلها:", [b["filename"] for b in backups_list], key="adm_bk_dl_sel")
                    safe_bk_path = os.path.realpath(os.path.join(LOCAL_BACKUP_DIR, os.path.basename(sel_bk_name)))
                    if os.path.commonpath([os.path.realpath(LOCAL_BACKUP_DIR), safe_bk_path]) == os.path.realpath(LOCAL_BACKUP_DIR) and os.path.isfile(safe_bk_path):
                        with open(safe_bk_path, "rb") as bf:
                            st.download_button(
                                f"📥 تحميل ({sel_bk_name})",
                                data=bf.read(),
                                file_name=sel_bk_name,
                                mime="application/zip",
                                width="stretch",
                            )
                else:
                    st.info("لا توجد نسخ احتياطية مضغوطة محفوظة محلياً حتى الآن.")

        with col_smtp:
            with st.container(border=True):
                st.markdown('<div style="font-size: 15px; font-weight: 800; color: #F8FAFC; margin-bottom: 8px;">📧 إعدادات خادم البريد وتنبيهات الـ CAPA (SMTP)</div>', unsafe_allow_html=True)
                smtp_cfg = _get_smtp_config(conn)
                smtp_en_in = st.checkbox("تفعيل إرسال إشعارات البريد الإلكتروني تلقائياً", value=(smtp_cfg.get("smtp_enabled", "0") == "1"), key="adm_smtp_en")

                sc1, sc2 = st.columns([2, 1])
                with sc1:
                    smtp_host_in = st.text_input("خادم SMTP Host:", value=smtp_cfg.get("smtp_host", ""), key="adm_smtp_host")
                with sc2:
                    try:
                        def_port = int(smtp_cfg.get("smtp_port") or 587)
                    except ValueError:
                        def_port = 587
                    smtp_port_in = st.number_input("المنفذ (Port):", min_value=1, max_value=65535, value=def_port, key="adm_smtp_port")

                sc3, sc4 = st.columns(2)
                with sc3:
                    smtp_user_in = st.text_input("حساب الإرسال (Email / Username):", value=smtp_cfg.get("smtp_user", ""), key="adm_smtp_user")
                with sc4:
                    smtp_pass_in = st.text_input("كلمة المرور (اتركها فارغة للإبقاء على الحالية):", type="password", key="adm_smtp_pass")

                sc5, sc6 = st.columns([1.6, 1])
                with sc5:
                    smtp_from_in = st.text_input("اسم المُرسل الظاهر:", value=smtp_cfg.get("smtp_from_name", "Enterprise QMS Portal"), key="adm_smtp_from")
                with sc6:
                    try:
                        def_rem = max(1, int(smtp_cfg.get("capa_reminder_hours") or 48))
                    except ValueError:
                        def_rem = 48
                    capa_rem_in = st.number_input("تذكير CAPA قبل الاستحقاق (ساعة):", min_value=1, max_value=720, value=def_rem, key="adm_capa_rem")

                if st.button("💾 حفظ إعدادات البريد (SMTP)", type="primary", width="stretch", key="adm_smtp_save"):
                    updates = [
                        ("smtp_enabled", "1" if smtp_en_in else "0"),
                        ("smtp_host", smtp_host_in.strip()),
                        ("smtp_port", str(int(smtp_port_in))),
                        ("smtp_user", smtp_user_in.strip()),
                        ("smtp_from_name", smtp_from_in.strip() or "Enterprise QMS Portal"),
                        ("capa_reminder_hours", str(int(capa_rem_in))),
                    ]
                    if smtp_pass_in:
                        updates.append(("smtp_password", smtp_pass_in))
                    for k_cfg, v_cfg in updates:
                        conn.execute("INSERT OR REPLACE INTO app_config (cfg_key, cfg_value) VALUES (?, ?)", (k_cfg, v_cfg))
                    conn.commit()
                    clear_db_cache()
                    log_system_event(
                        conn, curr_user.get("username", ""), curr_user.get("full_name", ""), "admin",
                        action="UPDATE_SMTP_CONFIG", target="app_config",
                        details=f"تحديث إعدادات SMTP (مفعل={smtp_en_in}, host={smtp_host_in.strip()}, port={int(smtp_port_in)})"
                    )
                    st.success("✅ تم حفظ إعدادات البريد الإلكتروني بنجاح.")
                    st.rerun()

                st.divider()
                test_to_in = st.text_input("بريد لاختبار الإرسال:", placeholder="name@company.com", key="adm_smtp_test_to")
                sb1, sb2 = st.columns(2)
                with sb1:
                    if st.button("📧 إرسال بريد اختباري", width="stretch", key="adm_smtp_test_btn"):
                        if "@" not in test_to_in.strip():
                            st.error("❌ يرجى إدخال بريد إلكتروني صحيح للاختبار.")
                        else:
                            test_html = _wrap_qms_email_template(
                                "رسالة اختبار من نظام المراجعات الداخلية",
                                "SMTP Test",
                                "<p>تم التحقق من إعدادات البريد الإلكتروني بنجاح. خدمة الإشعارات جاهزة للعمل.</p>",
                            )
                            ok_mail, msg_mail = send_html_email(conn, [test_to_in.strip()], "✅ اختبار إشعارات نظام المراجعة الداخلية QMS", test_html)
                            if ok_mail:
                                log_system_event(
                                    conn, curr_user.get("username", ""), curr_user.get("full_name", ""), "admin",
                                    action="SEND_TEST_EMAIL", target=test_to_in.strip(), details=msg_mail
                                )
                                st.success(msg_mail)
                            else:
                                st.error(msg_mail)
                with sb2:
                    if st.button("🔔 تشغيل تذكيرات CAPA الآن", width="stretch", key="adm_run_capa_rem"):
                        conn.execute("DELETE FROM app_config WHERE cfg_key = 'last_capa_reminder_date'")
                        conn.commit()
                        sent_cnt = run_automated_capa_reminders(conn)
                        log_system_event(
                            conn, curr_user.get("username", ""), curr_user.get("full_name", ""), "admin",
                            action="RUN_CAPA_REMINDERS", target="capa_actions",
                            details=f"تشغيل فحص وتذكير CAPA يدوياً — تم إرسال {sent_cnt} إشعار"
                        )
                        st.info(f"ℹ️ اكتمل فحص التذكيرات: تم إرسال ({sent_cnt}) إشعار بريد إلكتروني.")