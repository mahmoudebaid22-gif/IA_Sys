import os
import json
import html
from datetime import datetime
import pandas as pd
import streamlit as st
from database import (
    ALL_PERMISSION_KEYS,
    PERMISSION_DEFINITIONS,
    clear_db_cache,
    get_active_factories,
    get_org_profile,
    hash_pin_pbkdf2,
    log_system_event,
    save_org_logo,
    verify_pin_with_lockout,
)
from auth import (
    compute_user_scope,
    get_current_user,
    get_roles_catalog,
    get_user_effective_permissions,
    has_permission,
    save_user_permissions,
)
from i18n import fmt_tr, get_lang, get_theme, t, t_fmt
from logger_setup import LOG_FILE_PATH, sys_logger
from backup_manager import LOCAL_BACKUP_DIR, create_full_zip_backup, get_backup_config, list_local_backups, restore_full_zip_backup
from email_notifier import _get_smtp_config, _wrap_qms_email_template, run_automated_capa_reminders, send_html_email
from ui_components import (
    render_enterprise_divider,
    render_enterprise_html_table,
    render_enterprise_section_heading,
    render_page_header,
    render_table_pagination,
)


SCOPE_MODE_LABELS = {
    "role_default": "افتراضي حسب الدور (مقيّد للمراجع عليه فقط)",
    "all": "كافة المصانع والإدارات (بلا قيود)",
    "factories": "مصانع محددة (جميع الإدارات داخلها)",
    "factory_dept": "مصنع وإدارات محددة فقط",
}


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


def _safe_parse_json_list(raw_val) -> list[str]:
    txt = str(raw_val or "").strip()
    if not txt:
        return []
    try:
        parsed = json.loads(txt)
        if isinstance(parsed, list):
            return [" ".join(str(x).split()).strip() for x in parsed if str(x).strip()]
    except Exception:
        pass
    return [x.strip() for x in txt.split(",") if x.strip()]


def _summarize_visible_tabs(perms: dict[str, bool]) -> list[str]:
    tabs = []
    if perms.get("view_dashboard"):
        tabs.append("لوحة المؤشرات")
    if perms.get("view_plan") or perms.get("edit_plan") or perms.get("approve_plan"):
        tabs.append("خطة المراجعين")
    if (
        perms.get("exec_audit")
        or perms.get("manage_capa")
        or perms.get("sign_auditor")
        or perms.get("sign_auditee")
        or perms.get("sign_qa_manager")
        or perms.get("verify_capa_voe")
    ):
        tabs.append("التنفيذ والـ CAPA")
    if perms.get("view_qualifications") or perms.get("manage_qualifications"):
        tabs.append("تأهيل المراجعين")
    if perms.get("view_reports") or perms.get("export_mrm"):
        tabs.append("النماذج الرسمية A4")
    if perms.get("view_master") or perms.get("edit_master_db") or perms.get("import_bulk_data") or perms.get("run_sql_console"):
        tabs.append("قاعدة البيانات والمصانع")
    if perms.get("manage_users") or perms.get("view_audit_log") or perms.get("manage_system_ops"):
        tabs.append("الصلاحيات وسجل التدقيق")
    return tabs


def _render_permission_matrix_widgets(
    key_prefix: str,
    initial_perms: dict[str, bool],
    overrides: dict[str, bool] | None = None,
) -> dict[str, bool]:
    """عرض مصفوفة مربعات الاختيار للصلاحيات مجمّعة حسب الوحدات الوظيفية."""
    is_en = get_lang() == "en"
    groups_order: list[str] = []
    grouped: dict[str, list[dict]] = {}
    for pdef in PERMISSION_DEFINITIONS:
        g_lbl = pdef["group_en"] if is_en else pdef["group"]
        if g_lbl not in grouped:
            grouped[g_lbl] = []
            groups_order.append(g_lbl)
        grouped[g_lbl].append(pdef)

    selected_perms: dict[str, bool] = {}
    for g_idx, g_lbl in enumerate(groups_order):
        with st.container(border=True):
            st.markdown(f"**{g_lbl}**")
            items = grouped[g_lbl]
            cols = st.columns(2)
            for idx, pdef in enumerate(items):
                pk = pdef["key"]
                lbl = pdef["label_en"] if is_en else pdef["label_ar"]
                if overrides and pk in overrides:
                    lbl = f"{lbl} ⚡"
                w_key = f"{key_prefix}_perm_{pk}"
                if w_key not in st.session_state:
                    st.session_state[w_key] = bool(initial_perms.get(pk, False))
                with cols[idx % 2]:
                    selected_perms[pk] = st.checkbox(lbl, key=w_key)
    return selected_perms


def _count_other_user_managers(conn, exclude_uid: int, roles_cat: dict[str, dict]) -> int:
    """عدّ المستخدمين النشطين الآخرين الذين يملكون صلاحية manage_users فعلياً."""
    rows = conn.execute(
        "SELECT id, role FROM users_sign WHERE is_active = 1 AND id != ?",
        (int(exclude_uid),),
    ).fetchall()
    cnt = 0
    for r in rows:
        rk = str(r["role"] or "").lower().strip()
        eff, _ = get_user_effective_permissions(conn, int(r["id"]), rk)
        if eff.get("manage_users", False):
            cnt += 1
    return cnt


def render_tab_admin(conn):
    can_manage_users = has_permission("manage_users")
    can_view_logs = has_permission("view_audit_log")
    can_sys_ops = has_permission("manage_system_ops")

    if not (can_manage_users or can_view_logs or can_sys_ops):
        st.error(t("⛔ غير مصرح لك بالدخول إلى هذه الصفحة. يرجى مراجعة مدير النظام لتحديث صلاحياتك."))
        return

    curr_user = get_current_user() or {}
    curr_uid = curr_user.get("id")
    curr_uname = curr_user.get("username", "unknown")
    curr_fname = curr_user.get("full_name", "غير معروف")
    curr_role = str(curr_user.get("role") or "admin").lower().strip()

    cols_users = {r[1] for r in conn.execute("PRAGMA table_info(users_sign)").fetchall()}
    has_pin_hash_col = "pin_hash" in cols_users

    render_page_header(
        t("إدارة الصلاحيات والحوكمة وسجل التدقيق المركزي"),
        t("التحكم الديناميكي في صلاحيات كل مستخدم ونطاق مصانعه وإداراته، الأدوار المخصصة، وسجل التدقيق والنسخ الاحتياطي"),
        badge_text="Dynamic RBAC & Security",
    )

    tab_specs: list[tuple[str, str]] = []
    if can_manage_users:
        tab_specs.append(("users", t("إدارة المستخدمين والصلاحيات الفردية")))
    if can_view_logs:
        tab_specs.append(("audit_log", t("سجل التدقيق المركزي (system_audit_log)")))
        tab_specs.append(("server_log", t("سجل السيرفر الدوّار (logs/system.log)")))
    if can_sys_ops:
        tab_specs.append(("sys_ops", t("النسخ الاحتياطي والبريد والترويسة")))

    rendered_tabs = st.tabs([lbl for _, lbl in tab_specs])
    tab_map = {k: tb for (k, _), tb in zip(tab_specs, rendered_tabs)}

    # =========================================================================
    # 1. إدارة المستخدمين والصلاحيات الفردية والأدوار المخصصة
    # =========================================================================
    if "users" in tab_map:
        with tab_map["users"]:
            roles_cat = get_roles_catalog(conn)
            role_keys = list(roles_cat.keys())
            factories_all = get_active_factories(conn, include_inactive=True)
            depts_rows = conn.execute(
                "SELECT DISTINCT factory, department FROM departments_master WHERE TRIM(COALESCE(department, '')) != '' ORDER BY department ASC"
            ).fetchall()
            all_depts_unique = sorted({str(r["department"]).strip() for r in depts_rows if str(r["department"]).strip()})

            users_df = pd.read_sql_query("""
                SELECT id, full_name, username, role, department, factory, is_active,
                       failed_attempts, locked_until,
                       COALESCE(scope_mode, 'role_default') AS scope_mode,
                       COALESCE(allowed_factories_json, '[]') AS allowed_factories_json,
                       COALESCE(allowed_departments_json, '[]') AS allowed_departments_json
                FROM users_sign
                ORDER BY id ASC
            """, conn)

            overrides_counts_rows = conn.execute(
                "SELECT user_id, COUNT(*) AS cnt FROM user_permissions GROUP BY user_id"
            ).fetchall()
            ovr_count_map = {int(r["user_id"]): int(r["cnt"]) for r in overrides_counts_rows}

            with st.container(border=True):
                render_enterprise_section_heading(t("قائمة المستخدمين المسجلين وصلاحياتهم"))
                if not users_df.empty:
                    disp_df = users_df.copy()
                    col_job = t("الدور الأساسي")
                    col_perm_mode = t("نمط الصلاحيات")
                    col_scope = t("نطاق المصانع والإدارات")
                    col_stat = t("الحالة")

                    def _fmt_role(rk):
                        rkl = str(rk or "").lower().strip()
                        return t(roles_cat.get(rkl, {}).get("role_name_ar", rkl))

                    def _fmt_perm_mode(uid_val):
                        cnt = ovr_count_map.get(int(uid_val), 0)
                        return t_fmt(f"⚡ مخصص ({cnt} استثناء)", f"⚡ Custom ({cnt})") if cnt > 0 else t("قالب الدور الافتراضي")

                    def _fmt_scope(row):
                        sc = compute_user_scope(dict(row))
                        if not sc["is_restricted"]:
                            return t("كافة المصانع والإدارات")
                        facs_txt = "، ".join(sc["factories"]) if sc["factories"] else t("غير محدد")
                        if sc["is_dept_restricted"]:
                            depts_txt = "، ".join(sc["departments"]) if sc["departments"] else t("غير محدد")
                            return f"{facs_txt} — {depts_txt}"
                        return f"{facs_txt} ({t('كل الإدارات')})"

                    disp_df[col_job] = disp_df["role"].map(_fmt_role)
                    disp_df[col_perm_mode] = disp_df["id"].map(_fmt_perm_mode)
                    disp_df[col_scope] = disp_df.apply(_fmt_scope, axis=1)
                    disp_df[col_stat] = disp_df["is_active"].apply(lambda x: t("✅ نشط") if int(x or 0) == 1 else t("⛔ معطل"))

                    user_cols = [
                        {"key": "id", "label": "id", "kind": "index", "align": "center"},
                        {"key": "full_name", "label": t("الاسم الكامل"), "kind": "strong", "min_width": "140px"},
                        {"key": "username", "label": t("اسم الدخول"), "kind": "code"},
                        {"key": col_job, "label": col_job, "kind": "text", "min_width": "135px"},
                        {"key": col_perm_mode, "label": col_perm_mode, "kind": "status", "align": "center"},
                        {"key": col_scope, "label": col_scope, "kind": "text", "min_width": "170px"},
                        {"key": col_stat, "label": col_stat, "kind": "status", "align": "center"},
                        {"key": "failed_attempts", "label": t("محاولات فاشلة"), "kind": "index", "align": "center"},
                    ]
                    render_enterprise_html_table(
                        disp_df,
                        user_cols,
                        row_danger_fn=lambda rr: int(rr.get("is_active") or 0) != 1,
                        aria_label=t("قائمة المستخدمين المسجلين"),
                    )

            c_edit, c_add = st.columns([1.05, 1.0], gap="medium")

            # --- تعديل مستخدم قائم + مصفوفة صلاحياته الفردية ---
            with c_edit:
                with st.container(border=True):
                    render_enterprise_section_heading(t("تعديل مستخدم وصلاحياته الفردية"))
                    if not users_df.empty:
                        u_opts = {f"[{r['id']}] {r['full_name']} ({r['username']})": dict(r) for _, r in users_df.iterrows()}
                        sel_u_lbl = st.selectbox(t("اختر المستخدم لتعديله:"), list(u_opts.keys()), key="adm_sel_user")
                        u_obj = u_opts[sel_u_lbl]
                        target_uid = int(u_obj["id"])

                        curr_target_role = str(u_obj.get("role") or "auditor").lower().strip()
                        curr_role_idx = role_keys.index(curr_target_role) if curr_target_role in role_keys else 0
                        eff_perms, user_overrides = get_user_effective_permissions(conn, target_uid, curr_target_role)

                        ed_r1_c1, ed_r1_c2 = st.columns(2)
                        with ed_r1_c1:
                            new_fname = st.text_input(t("الاسم الكامل (يظهر في التوقيعات):"), value=str(u_obj.get("full_name") or ""), key=f"adm_ed_fname_{target_uid}")
                        with ed_r1_c2:
                            new_uname = st.text_input(t("اسم الدخول (Username):"), value=str(u_obj.get("username") or ""), key=f"adm_ed_uname_{target_uid}")

                        ed_r2_c1, ed_r2_c2 = st.columns(2, vertical_alignment="bottom")
                        with ed_r2_c1:
                            new_role = st.selectbox(
                                t("الدور الأساسي (قالب الصلاحيات):"),
                                options=role_keys,
                                index=curr_role_idx,
                                format_func=lambda k, _cat=roles_cat, _tr=fmt_tr(): _tr(_cat.get(k, {}).get("role_name_ar", k)),
                                key=f"adm_ed_role_{target_uid}",
                            )
                        with ed_r2_c2:
                            new_active = st.checkbox(
                                t("الحساب نشط (مسموح له بالدخول والتوقيع)"),
                                value=bool(int(u_obj.get("is_active") or 0) == 1),
                                key=f"adm_ed_act_{target_uid}",
                            )

                        # إعدادات نطاق المصانع والإدارات المرن
                        render_enterprise_divider()
                        st.markdown(f"**{t('نطاق المصانع والإدارات المسموحة للمستخدم')}**")
                        curr_scope_mode = str(u_obj.get("scope_mode") or "role_default").lower().strip()
                        if curr_scope_mode not in SCOPE_MODE_LABELS:
                            curr_scope_mode = "role_default"
                        scope_keys = list(SCOPE_MODE_LABELS.keys())
                        new_scope_mode = st.selectbox(
                            t("وضع النطاق:"),
                            options=scope_keys,
                            index=scope_keys.index(curr_scope_mode),
                            format_func=lambda k, _tr=fmt_tr(): _tr(SCOPE_MODE_LABELS[k]),
                            key=f"adm_ed_scmode_{target_uid}",
                        )

                        curr_fac_list = _safe_parse_json_list(u_obj.get("allowed_factories_json"))
                        if not curr_fac_list:
                            leg_f = str(u_obj.get("factory") or "").strip()
                            if leg_f and leg_f.lower() not in ("الكل", "all"):
                                curr_fac_list = [leg_f]
                        fac_options_edit = sorted(set(factories_all) | set(curr_fac_list))

                        curr_dept_list = _safe_parse_json_list(u_obj.get("allowed_departments_json"))
                        if not curr_dept_list:
                            leg_d = str(u_obj.get("department") or "").strip()
                            if leg_d and leg_d.lower() not in ("الكل", "all"):
                                curr_dept_list = [leg_d]
                        dept_options_edit = sorted(set(all_depts_unique) | set(curr_dept_list))

                        sel_facs_edit: list[str] = []
                        sel_depts_edit: list[str] = []
                        if new_scope_mode in ("factories", "factory_dept"):
                            sel_facs_edit = st.multiselect(
                                t("المصانع المسموحة (يمكن اختيار أكثر من مصنع):"),
                                options=fac_options_edit,
                                default=[f for f in curr_fac_list if f in fac_options_edit],
                                key=f"adm_ed_facs_{target_uid}",
                            )
                        if new_scope_mode in ("factory_dept", "role_default"):
                            if new_scope_mode == "role_default":
                                sc_c1, sc_c2 = st.columns(2)
                                with sc_c1:
                                    leg_fac_in = st.text_input(t("المصنع (اختياري):"), value=str(u_obj.get("factory") or ""), key=f"adm_ed_fac_{target_uid}")
                                    sel_facs_edit = [leg_fac_in.strip()] if leg_fac_in.strip() and leg_fac_in.strip() != "الكل" else []
                                with sc_c2:
                                    leg_dept_in = st.text_input(t("الإدارة (مهم للمراجع عليه):"), value=str(u_obj.get("department") or ""), key=f"adm_ed_dept_{target_uid}")
                                    sel_depts_edit = [leg_dept_in.strip()] if leg_dept_in.strip() else []
                            else:
                                sel_depts_edit = st.multiselect(
                                    t("الإدارات المسموحة:"),
                                    options=dept_options_edit,
                                    default=[d for d in curr_dept_list if d in dept_options_edit],
                                    key=f"adm_ed_depts_{target_uid}",
                                )

                        # مصفوفة الصلاحيات الفردية
                        render_enterprise_divider()
                        pm_h1, pm_h2 = st.columns([1.6, 1.0], vertical_alignment="center")
                        with pm_h1:
                            badge_ovr = f" — ⚡ {len(user_overrides)} {t('صلاحية مخصصة')}" if user_overrides else ""
                            st.markdown(f"**{t('مصفوفة الصلاحيات الفردية لهذا المستخدم')}{badge_ovr}**")
                        with pm_h2:
                            if st.button(t("تطبيق قالب الدور المختار"), icon=":material/restart_alt:", width="stretch", key=f"adm_ed_apply_role_{target_uid}"):
                                role_tpl = roles_cat.get(new_role, {}).get("permissions", {})
                                for pk in ALL_PERMISSION_KEYS:
                                    st.session_state[f"ed_u_{target_uid}_perm_{pk}"] = bool(role_tpl.get(pk, False))
                                st.rerun()

                        desired_edit_perms = _render_permission_matrix_widgets(
                            f"ed_u_{target_uid}",
                            eff_perms,
                            overrides=user_overrides,
                        )
                        preview_tabs = _summarize_visible_tabs(desired_edit_perms)
                        st.caption(
                            t_fmt("التبويبات التي ستظهر لهذا المستخدم: ", "Visible tabs for this user: ")
                            + (" | ".join(t(tb) for tb in preview_tabs) if preview_tabs else t("لا يوجد"))
                        )

                        render_enterprise_divider()
                        reset_pin = st.text_input(
                            t("تعيين كلمة مرور / PIN جديدة (اتركها فارغة للإبقاء على الحالية):"),
                            type="password",
                            key=f"adm_ed_pin_{target_uid}",
                        )

                        if st.button(t("💾 حفظ بيانات وصلاحيات المستخدم"), type="primary", width="stretch", key=f"adm_ed_save_{target_uid}"):
                            fname_clean = new_fname.strip()
                            uname_clean = new_uname.strip()
                            role_clean = str(new_role or "auditor").lower().strip()
                            pin_clean = reset_pin.strip()

                            if new_scope_mode == "all":
                                fac_legacy = "الكل"
                                dept_legacy = ""
                                facs_json = "[]"
                                depts_json = "[]"
                            elif new_scope_mode == "factories":
                                fac_legacy = sel_facs_edit[0] if len(sel_facs_edit) == 1 else ("الكل" if not sel_facs_edit else "، ".join(sel_facs_edit))
                                dept_legacy = ""
                                facs_json = json.dumps(sel_facs_edit, ensure_ascii=False)
                                depts_json = "[]"
                            elif new_scope_mode == "factory_dept":
                                fac_legacy = sel_facs_edit[0] if len(sel_facs_edit) == 1 else ("، ".join(sel_facs_edit) if sel_facs_edit else "")
                                dept_legacy = sel_depts_edit[0] if len(sel_depts_edit) == 1 else ("، ".join(sel_depts_edit) if sel_depts_edit else "")
                                facs_json = json.dumps(sel_facs_edit, ensure_ascii=False)
                                depts_json = json.dumps(sel_depts_edit, ensure_ascii=False)
                            else:
                                fac_legacy = sel_facs_edit[0] if sel_facs_edit else str(u_obj.get("factory") or "").strip()
                                dept_legacy = sel_depts_edit[0] if sel_depts_edit else str(u_obj.get("department") or "").strip()
                                facs_json = json.dumps(sel_facs_edit, ensure_ascii=False)
                                depts_json = json.dumps(sel_depts_edit, ensure_ascii=False)

                            is_self = curr_uid == target_uid
                            other_managers = _count_other_user_managers(conn, target_uid, roles_cat)
                            will_manage_users = bool(desired_edit_perms.get("manage_users", False)) and bool(new_active)

                            if not fname_clean or not uname_clean:
                                st.error(t("❌ يرجى إدخال الاسم الكامل واسم الدخول."))
                            elif is_self and (not new_active or not will_manage_users):
                                st.error(t("⛔ لا يمكنك تعطيل حسابك الشخصي أو سحب صلاحية إدارة المستخدمين من نفسك أثناء الجلسة."))
                            elif other_managers == 0 and not will_manage_users:
                                st.error(t("⛔ لا يمكن سحب صلاحية إدارة المستخدمين أو تعطيل آخر مدير صلاحيات نشط في النظام."))
                            elif _has_duplicate_user_field(conn, "username", uname_clean, exclude_id=target_uid):
                                st.error(t("❌ اسم الدخول (Username) مستخدم بالفعل لحساب آخر."))
                            elif _has_duplicate_user_field(conn, "full_name", fname_clean, exclude_id=target_uid):
                                st.error(t("❌ الاسم الكامل مسجل بالفعل لحساب آخر."))
                            else:
                                if pin_clean:
                                    hashed_pbkdf2 = hash_pin_pbkdf2(pin_clean)
                                    now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                                    if has_pin_hash_col:
                                        conn.execute("""
                                            UPDATE users_sign
                                            SET full_name = ?, username = ?, role = ?, department = ?, factory = ?, is_active = ?,
                                                scope_mode = ?, allowed_factories_json = ?, allowed_departments_json = ?,
                                                pin_hash = '', pin_pbkdf2 = ?, pin_migrated_at = ?, failed_attempts = 0, locked_until = NULL
                                            WHERE id = ?
                                        """, (
                                            fname_clean, uname_clean, role_clean, dept_legacy, fac_legacy, 1 if new_active else 0,
                                            new_scope_mode, facs_json, depts_json, hashed_pbkdf2, now_ts, target_uid,
                                        ))
                                    else:
                                        conn.execute("""
                                            UPDATE users_sign
                                            SET full_name = ?, username = ?, role = ?, department = ?, factory = ?, is_active = ?,
                                                scope_mode = ?, allowed_factories_json = ?, allowed_departments_json = ?,
                                                pin_pbkdf2 = ?, pin_migrated_at = ?, failed_attempts = 0, locked_until = NULL
                                            WHERE id = ?
                                        """, (
                                            fname_clean, uname_clean, role_clean, dept_legacy, fac_legacy, 1 if new_active else 0,
                                            new_scope_mode, facs_json, depts_json, hashed_pbkdf2, now_ts, target_uid,
                                        ))
                                else:
                                    conn.execute("""
                                        UPDATE users_sign
                                        SET full_name = ?, username = ?, role = ?, department = ?, factory = ?, is_active = ?,
                                            scope_mode = ?, allowed_factories_json = ?, allowed_departments_json = ?,
                                            failed_attempts = 0, locked_until = NULL
                                        WHERE id = ?
                                    """, (
                                        fname_clean, uname_clean, role_clean, dept_legacy, fac_legacy, 1 if new_active else 0,
                                        new_scope_mode, facs_json, depts_json, target_uid,
                                    ))

                                ovr_cnt = save_user_permissions(conn, target_uid, role_clean, desired_edit_perms, updated_by=curr_uname)
                                conn.commit()
                                clear_db_cache()
                                log_system_event(
                                    conn,
                                    username=curr_uname,
                                    full_name=curr_fname,
                                    role=curr_role,
                                    action="UPDATE_USER_RBAC",
                                    target=f"users_sign:{target_uid}",
                                    details=f"تحديث ({fname_clean}) | الدور={role_clean} | النطاق={new_scope_mode} | استثناءات={ovr_cnt} | نشط={new_active}",
                                )
                                sys_logger.info(f"ADMIN_UPDATE_USER_RBAC: target={fname_clean} role={role_clean} overrides={ovr_cnt} by={curr_uname}")
                                st.success(t("✅ تم حفظ بيانات وصلاحيات ونطاق المستخدم بنجاح."))
                                st.rerun()

            # --- إضافة مستخدم جديد مع تحديد صلاحياته منذ اللحظة الأولى ---
            with c_add:
                with st.container(border=True):
                    render_enterprise_section_heading(t("إضافة مستخدم جديد وتحديد صلاحياته"))
                    ad_r1_c1, ad_r1_c2 = st.columns(2)
                    with ad_r1_c1:
                        add_fname = st.text_input(t("الاسم الكامل (يظهر في التوقيعات):"), key="adm_add_fname")
                    with ad_r1_c2:
                        add_uname = st.text_input(t("اسم الدخول (Username):"), key="adm_add_uname")

                    def _sync_new_user_role_template():
                        rk_sel = st.session_state.get("adm_add_role", "auditor")
                        cat_now = get_roles_catalog(conn)
                        tpl = cat_now.get(rk_sel, {}).get("permissions", {})
                        for pk in ALL_PERMISSION_KEYS:
                            st.session_state[f"new_u_perm_{pk}"] = bool(tpl.get(pk, False))

                    ad_r2_c1, ad_r2_c2 = st.columns(2)
                    with ad_r2_c1:
                        default_add_idx = role_keys.index("auditor") if "auditor" in role_keys else 0
                        add_role = st.selectbox(
                            t("الدور الأساسي (يملأ الصلاحيات تلقائياً):"),
                            options=role_keys,
                            index=default_add_idx,
                            format_func=lambda k, _cat=roles_cat, _tr=fmt_tr(): _tr(_cat.get(k, {}).get("role_name_ar", k)),
                            key="adm_add_role",
                            on_change=_sync_new_user_role_template,
                        )
                    with ad_r2_c2:
                        add_pin = st.text_input(t("كلمة المرور / رمز التوقيع (PIN):"), type="password", key="adm_add_pin")

                    add_scope_mode = st.selectbox(
                        t("نطاق المصانع والإدارات للمستخدم الجديد:"),
                        options=list(SCOPE_MODE_LABELS.keys()),
                        index=0,
                        format_func=lambda k, _tr=fmt_tr(): _tr(SCOPE_MODE_LABELS[k]),
                        key="adm_add_scmode",
                    )

                    add_facs: list[str] = []
                    add_depts: list[str] = []
                    if add_scope_mode in ("factories", "factory_dept"):
                        add_facs = st.multiselect(
                            t("المصانع المسموحة:"),
                            options=factories_all,
                            default=factories_all[:1] if factories_all else [],
                            key="adm_add_facs",
                        )
                    if add_scope_mode == "factory_dept":
                        add_depts = st.multiselect(
                            t("الإدارات المسموحة:"),
                            options=all_depts_unique,
                            key="adm_add_depts",
                        )
                    elif add_scope_mode == "role_default":
                        ad_sc1, ad_sc2 = st.columns(2)
                        with ad_sc1:
                            add_fac_single = st.selectbox(
                                t("المصنع:"),
                                ["الكل"] + factories_all,
                                format_func=fmt_tr(),
                                key="adm_add_fac_legacy",
                            )
                            if add_fac_single != "الكل":
                                add_facs = [add_fac_single]
                        with ad_sc2:
                            add_dept_txt = st.text_input(t("الإدارة التابع لها (اختياري):"), key="adm_add_dept_legacy")
                            if add_dept_txt.strip():
                                add_depts = [add_dept_txt.strip()]

                    render_enterprise_divider()
                    st.markdown(f"**{t('تخصيص صلاحيات المستخدم الجديد قبل الإنشاء')}**")
                    base_add_tpl = roles_cat.get(add_role, {}).get("permissions", {})
                    desired_add_perms = _render_permission_matrix_widgets("new_u", base_add_tpl)
                    add_preview_tabs = _summarize_visible_tabs(desired_add_perms)
                    st.caption(
                        t_fmt("التبويبات التي ستظهر له: ", "Visible tabs: ")
                        + (" | ".join(t(tb) for tb in add_preview_tabs) if add_preview_tabs else t("لا يوجد"))
                    )

                    if st.button(t("إنشاء الحساب بالصلاحيات المحددة"), icon=":material/person_add:", type="primary", width="stretch", key="adm_add_submit_btn"):
                        add_fname_c = add_fname.strip()
                        add_uname_c = add_uname.strip()
                        add_pin_c = add_pin.strip()
                        add_role_c = str(add_role or "auditor").lower().strip()

                        if not add_fname_c or not add_uname_c or not add_pin_c:
                            st.error(t("❌ يرجى إدخال الاسم الكامل واسم الدخول وكلمة المرور."))
                        elif _has_duplicate_user_field(conn, "username", add_uname_c):
                            st.error(t("❌ اسم الدخول (Username) مسجل مسبقاً لمستخدم آخر."))
                        elif _has_duplicate_user_field(conn, "full_name", add_fname_c):
                            st.error(t("❌ الاسم الكامل مسجل مسبقاً لمستخدم آخر."))
                        else:
                            if add_scope_mode == "all":
                                fac_leg, dept_leg = "الكل", ""
                                facs_j, depts_j = "[]", "[]"
                            else:
                                fac_leg = add_facs[0] if len(add_facs) == 1 else ("الكل" if not add_facs else "، ".join(add_facs))
                                dept_leg = add_depts[0] if len(add_depts) == 1 else ("، ".join(add_depts) if add_depts else "")
                                facs_j = json.dumps(add_facs, ensure_ascii=False)
                                depts_j = json.dumps(add_depts, ensure_ascii=False)

                            hashed_pbkdf2 = hash_pin_pbkdf2(add_pin_c)
                            now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                            if has_pin_hash_col:
                                cur_ins = conn.execute("""
                                    INSERT INTO users_sign (
                                        full_name, username, role, department, factory, is_active,
                                        scope_mode, allowed_factories_json, allowed_departments_json,
                                        pin_hash, pin_pbkdf2, pin_migrated_at
                                    ) VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?, '', ?, ?)
                                """, (
                                    add_fname_c, add_uname_c, add_role_c, dept_leg, fac_leg,
                                    add_scope_mode, facs_j, depts_j, hashed_pbkdf2, now_ts,
                                ))
                            else:
                                cur_ins = conn.execute("""
                                    INSERT INTO users_sign (
                                        full_name, username, role, department, factory, is_active,
                                        scope_mode, allowed_factories_json, allowed_departments_json,
                                        pin_pbkdf2, pin_migrated_at
                                    ) VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?)
                                """, (
                                    add_fname_c, add_uname_c, add_role_c, dept_leg, fac_leg,
                                    add_scope_mode, facs_j, depts_j, hashed_pbkdf2, now_ts,
                                ))
                            new_uid = int(cur_ins.lastrowid)
                            ovr_new = save_user_permissions(conn, new_uid, add_role_c, desired_add_perms, updated_by=curr_uname)
                            conn.commit()
                            clear_db_cache()
                            log_system_event(
                                conn,
                                username=curr_uname,
                                full_name=curr_fname,
                                role=curr_role,
                                action="CREATE_USER_RBAC",
                                target=f"users_sign:{new_uid}",
                                details=f"إنشاء حساب ({add_fname_c}) | الدور={add_role_c} | النطاق={add_scope_mode} | استثناءات={ovr_new}",
                            )
                            sys_logger.info(f"ADMIN_CREATE_USER_RBAC: name={add_fname_c} role={add_role_c} overrides={ovr_new} by={curr_uname}")
                            for k_clr in ("adm_add_fname", "adm_add_uname", "adm_add_pin", "adm_add_dept_legacy"):
                                st.session_state.pop(k_clr, None)
                            st.success(t_fmt(f"✅ تم إنشاء حساب ({add_fname_c}) بصلاحياته المخصصة بنجاح.", f"✅ Account ({add_fname_c}) created with custom permissions."))
                            st.rerun()

            # --- إدارة قوالب الأدوار وإنشاء أدوار مخصصة ---
            with st.expander(t("إدارة قوالب الأدوار وإنشاء أدوار وظيفية جديدة (Roles Builder)"), icon=":material/admin_panel_settings:", expanded=False):
                rb_c1, rb_c2 = st.columns(2, gap="medium")
                with rb_c1:
                    st.markdown(f"**{t('تعديل صلاحيات دور قائم')}**")
                    edit_rkey = st.selectbox(
                        t("اختر الدور:"),
                        options=role_keys,
                        format_func=lambda k, _cat=roles_cat, _tr=fmt_tr(): f"{_tr(_cat[k]['role_name_ar'])} ({k})",
                        key="rb_sel_role",
                    )
                    r_meta = roles_cat[edit_rkey]
                    r_name_ar_in = st.text_input(t("الاسم الظاهر بالعربية:"), value=r_meta["role_name_ar"], key=f"rb_name_ar_{edit_rkey}")
                    r_desc_in = st.text_input(t("وصف الدور:"), value=r_meta.get("description", ""), key=f"rb_desc_{edit_rkey}")
                    desired_role_perms = _render_permission_matrix_widgets(f"rb_ed_{edit_rkey}", r_meta["permissions"])
                    if st.button(t("💾 حفظ قالب الدور"), type="primary", width="stretch", key=f"rb_save_{edit_rkey}"):
                        if edit_rkey == "admin" and not desired_role_perms.get("manage_users", False):
                            st.error(t("⛔ لا يمكن إزالة صلاحية إدارة المستخدمين من دور مدير النظام (admin)."))
                        else:
                            conn.execute(
                                """
                                UPDATE roles_master
                                SET role_name_ar = ?, description = ?, permissions_json = ?, updated_at = datetime('now', 'localtime')
                                WHERE role_key = ?
                                """,
                                (r_name_ar_in.strip() or r_meta["role_name_ar"], r_desc_in.strip(), json.dumps(desired_role_perms, ensure_ascii=False), edit_rkey),
                            )
                            conn.commit()
                            clear_db_cache()
                            log_system_event(
                                conn, curr_uname, curr_fname, curr_role,
                                action="UPDATE_ROLE_TEMPLATE", target=f"roles_master:{edit_rkey}",
                                details=f"تحديث قالب صلاحيات الدور ({edit_rkey})",
                            )
                            st.success(t("✅ تم تحديث قالب الدور بنجاح."))
                            st.rerun()

                with rb_c2:
                    st.markdown(f"**{t('إنشاء دور وظيفي جديد مخصص')}**")
                    new_rk_in = st.text_input(t("معرّف الدور بالإنجليزية (Role Key):"), placeholder="plant_quality_lead", key="rb_new_key")
                    new_rn_ar = st.text_input(t("اسم الدور بالعربية:"), placeholder="رئيس جودة مصنع", key="rb_new_name_ar")
                    new_rn_en = st.text_input(t("اسم الدور بالإنجليزية:"), placeholder="Plant Quality Lead", key="rb_new_name_en")
                    new_rdesc = st.text_input(t("وصف مختصر:"), key="rb_new_desc")
                    base_copy = st.selectbox(
                        t("نسخ صلاحيات مبدئية من:"),
                        options=role_keys,
                        format_func=lambda k, _cat=roles_cat, _tr=fmt_tr(): _tr(_cat[k]["role_name_ar"]),
                        key="rb_new_copy_from",
                    )
                    if st.button(t("➕ إنشاء الدور الجديد"), type="primary", width="stretch", key="rb_create_btn"):
                        rk_clean = "".join(c if c.isalnum() or c == "_" else "_" for c in new_rk_in.strip().lower()).strip("_")
                        if not rk_clean or not new_rn_ar.strip():
                            st.error(t("❌ يرجى إدخال معرّف الدور واسمه بالعربية."))
                        elif rk_clean in roles_cat:
                            st.error(t("❌ معرّف الدور موجود بالفعل."))
                        else:
                            tpl_p = dict(roles_cat[base_copy]["permissions"])
                            conn.execute(
                                """
                                INSERT INTO roles_master (role_key, role_name_ar, role_name_en, permissions_json, is_system, description)
                                VALUES (?, ?, ?, ?, 0, ?)
                                """,
                                (rk_clean, new_rn_ar.strip(), new_rn_en.strip() or new_rn_ar.strip(), json.dumps(tpl_p, ensure_ascii=False), new_rdesc.strip()),
                            )
                            conn.commit()
                            clear_db_cache()
                            log_system_event(
                                conn, curr_uname, curr_fname, curr_role,
                                action="CREATE_ROLE_TEMPLATE", target=f"roles_master:{rk_clean}",
                                details=f"إنشاء دور جديد: {new_rn_ar.strip()} ({rk_clean})",
                            )
                            st.success(t_fmt(f"✅ تم إنشاء الدور ({new_rn_ar.strip()}) ويمكنك الآن تعديل صلاحياته وتعيينه للمستخدمين.", f"✅ Role ({new_rn_ar.strip()}) created."))
                            st.rerun()

    # =========================================================================
    # 2. سجل التدقيق المركزي (system_audit_log)
    # =========================================================================
    if "audit_log" in tab_map:
        with tab_map["audit_log"]:
            log_df = pd.read_sql_query(
                "SELECT id, event_time, username, full_name, role, action, target, details FROM system_audit_log ORDER BY id DESC LIMIT 500",
                conn,
            )
            with st.container(border=True):
                f_c1, f_c2 = st.columns([2.5, 1], vertical_alignment="bottom")
                with f_c1:
                    q_log = st.text_input(t("بحث في سجل التدقيق:"), placeholder=t("ابحث باسم المستخدم، نوع الحدث، أو التفاصيل..."), key="adm_log_q")
                if q_log.strip() and not log_df.empty:
                    ql = q_log.strip().lower()
                    log_df = log_df[log_df.apply(lambda r: r.astype(str).str.lower().str.contains(ql, regex=False).any(), axis=1)]
                with f_c2:
                    st.download_button(
                        t("تصدير سجل التدقيق CSV"),
                        icon=":material/download:",
                        data=log_df.to_csv(index=False).encode("utf-8-sig"),
                        file_name="system_audit_log.csv",
                        mime="text/csv",
                        width="stretch",
                    )
                log_page_df, _, _, _, _ = render_table_pagination(log_df, "adm_audit_log", default_page_size=25)
                log_cols = [
                    {"key": "id", "label": "id", "kind": "index", "align": "center"},
                    {"key": "event_time", "label": t("وقت الحدث"), "kind": "date"},
                    {"key": "username", "label": t("اسم الدخول"), "kind": "code"},
                    {"key": "full_name", "label": t("الاسم الكامل"), "kind": "strong", "min_width": "135px"},
                    {"key": "role", "label": t("الدور"), "kind": "code", "align": "center"},
                    {"key": "action", "label": t("الإجراء"), "kind": "code"},
                    {"key": "target", "label": t("الهدف"), "kind": "code"},
                    {"key": "details", "label": t("التفاصيل"), "kind": "text", "min_width": "240px"},
                ]
                render_enterprise_html_table(
                    log_page_df,
                    log_cols,
                    aria_label=t("سجل التدقيق المركزي"),
                    empty_message=t("لا توجد أحداث مطابقة لبحثك في سجل التدقيق."),
                )

    # =========================================================================
    # 3. سجل السيرفر الدوّار (logs/system.log)
    # =========================================================================
    if "server_log" in tab_map:
        with tab_map["server_log"]:
            with st.container(border=True):
                safe_log_path = html.escape(str(LOG_FILE_PATH), quote=True)
                lbl_path = t_fmt("مسار الملف:", "Log File Path:")
                txt_c = "#CBD5E1" if get_theme() == "dark" else "#334155"
                st.markdown(f'<div style="font-size: 13.5px; font-weight: 600; color: {txt_c}; margin-bottom: 8px;">{lbl_path} <code>{safe_log_path}</code> (Rotating 5MB x 5)</div>', unsafe_allow_html=True)
                if os.path.exists(LOG_FILE_PATH):
                    with open(LOG_FILE_PATH, "r", encoding="utf-8", errors="replace") as lf:
                        lines = lf.readlines()[-150:]
                    st.code("".join(lines) if lines else t("الملف فارغ حالياً."), language="log")
                else:
                    st.info(t("لم يتم إنشاء ملف السجل بعد."))

    # =========================================================================
    # 4. النسخ الاحتياطي وإعدادات البريد والترويسة الموحدة للمجموعة
    # =========================================================================
    if "sys_ops" in tab_map:
        with tab_map["sys_ops"]:
            col_bk, col_smtp = st.columns(2)

            with col_bk:
                with st.container(border=True):
                    render_enterprise_section_heading(t("إدارة النسخ الاحتياطي الكامل (DB + Evidence ZIP)"))
                    bk_cfg = get_backup_config(conn)
                    bk_net_in = st.text_input(
                        t("مسار حفظ النسخ الاحتياطية على الشبكة (اختياري):"),
                        value=bk_cfg.get("backup_network_dir", ""),
                        placeholder=r"\\server\share\QMS_Backups",
                        key="adm_bk_net_dir",
                    )
                    bk_c1, bk_c2 = st.columns(2, vertical_alignment="center")
                    with bk_c1:
                        try:
                            def_ret = max(5, int(bk_cfg.get("backup_retention") or 30))
                        except ValueError:
                            def_ret = 30
                        bk_ret_in = st.number_input(t("عدد النسخ المحتفظ بها (Retention):"), min_value=5, max_value=365, value=def_ret, key="adm_bk_ret")
                    with bk_c2:
                        bk_auto_in = st.checkbox(t("تفعيل النسخ اليومي التلقائي"), value=(bk_cfg.get("auto_daily_backup", "1") == "1"), key="adm_bk_auto")

                    bk_btn_c1, bk_btn_c2 = st.columns(2)
                    with bk_btn_c1:
                        if st.button(t("💾 حفظ إعدادات النسخ"), width="stretch", key="adm_bk_save_cfg"):
                            conn.execute("INSERT OR REPLACE INTO app_config (cfg_key, cfg_value) VALUES ('backup_network_dir', ?)", (bk_net_in.strip(),))
                            conn.execute("INSERT OR REPLACE INTO app_config (cfg_key, cfg_value) VALUES ('backup_retention', ?)", (str(int(bk_ret_in)),))
                            conn.execute("INSERT OR REPLACE INTO app_config (cfg_key, cfg_value) VALUES ('auto_daily_backup', ?)", ("1" if bk_auto_in else "0",))
                            conn.commit()
                            clear_db_cache()
                            log_system_event(
                                conn, curr_uname, curr_fname, curr_role,
                                action="UPDATE_BACKUP_CONFIG", target="app_config",
                                details=f"تحديث إعدادات النسخ الاحتياطي (Retention={int(bk_ret_in)}, Auto={bk_auto_in})",
                            )
                            st.success(t("✅ تم حفظ إعدادات النسخ الاحتياطي."))
                            st.rerun()
                    with bk_btn_c2:
                        if st.button(t("📦 إنشاء نسخة احتياطية الآن (ZIP)"), type="primary", width="stretch", key="adm_bk_run_now"):
                            res = create_full_zip_backup(conn=conn, is_auto_daily=False)
                            if res.get("status") == "success":
                                log_system_event(
                                    conn, curr_uname, curr_fname, curr_role,
                                    action="MANUAL_FULL_BACKUP", target=res["filename"],
                                    details=f"إنشاء نسخة احتياطية كاملة ({res['size_mb']} MB) | Network={res.get('network_copied')}",
                                )
                                st.success(t_fmt(
                                    f"✅ تم إنشاء النسخة: `{res['filename']}` ({res['size_mb']} MB)",
                                    f"✅ Backup created: `{res['filename']}` ({res['size_mb']} MB)",
                                ))
                                if res.get("network_error"):
                                    st.warning(res["network_error"])
                                st.rerun()
                            else:
                                st.error(f"{t_fmt('❌ فشل إنشاء النسخة:', '❌ Backup failed:')} {res.get('message', t('خطأ غير معروف'))}")

                    backups_list = list_local_backups()
                    if backups_list:
                        st.caption(t_fmt(f"📁 النسخ الاحتياطية المحلية المتاحة ({len(backups_list)}):", f"📁 Available Local Backups ({len(backups_list)}):"))
                        col_fname = t("اسم الملف")
                        col_type = t("النوع")
                        col_size = t("الحجم (MB)")
                        col_cdt = t("تاريخ الإنشاء")
                        bk_df = pd.DataFrame(backups_list)[["filename", "type", "size_mb", "created_at"]].rename(columns={
                            "filename": col_fname,
                            "type": col_type,
                            "size_mb": col_size,
                            "created_at": col_cdt,
                        })
                        render_enterprise_html_table(
                            bk_df,
                            [
                                {"key": col_fname, "label": col_fname, "kind": "code"},
                                {"key": col_type, "label": col_type, "kind": "status", "align": "center", "translate": True},
                                {"key": col_size, "label": col_size, "kind": "index", "align": "center"},
                                {"key": col_cdt, "label": col_cdt, "kind": "date", "align": "center"},
                            ],
                            aria_label=t("النسخ الاحتياطية المحلية المتاحة"),
                        )
                        sel_bk_name = st.selectbox(t("اختر نسخة لتحميلها:"), [b["filename"] for b in backups_list], key="adm_bk_dl_sel")
                        safe_bk_path = os.path.realpath(os.path.join(LOCAL_BACKUP_DIR, os.path.basename(sel_bk_name)))
                        if os.path.commonpath([os.path.realpath(LOCAL_BACKUP_DIR), safe_bk_path]) == os.path.realpath(LOCAL_BACKUP_DIR) and os.path.isfile(safe_bk_path):
                            with open(safe_bk_path, "rb") as bf:
                                st.download_button(
                                    t_fmt(f"📥 تحميل ({sel_bk_name})", f"📥 Download ({sel_bk_name})"),
                                    data=bf.read(),
                                    file_name=sel_bk_name,
                                    mime="application/zip",
                                    width="stretch",
                                )
                    else:
                        st.info(t("لا توجد نسخ احتياطية مضغوطة محفوظة محلياً حتى الآن."))

                    render_enterprise_divider()
                    with st.expander(t("⏪ استعادة نسخة احتياطية كاملة (ZIP Restore)"), icon=":material/restore:", expanded=False):
                        st.warning(t("⚠️ سيتم استبدال قاعدة البيانات الحالية بالنسخة المختارة (مع أخذ لقطة احتياطية تلقائية قبل الاستعادة)."))
                        up_zip_bk = st.file_uploader(t("اختر ملف النسخة الاحتياطية (.zip):"), type=["zip"], key="adm_bk_restore_zip")
                        zip_pin = st.text_input(t("أدخل رمز PIN الخاص بك للتأكيد:"), type="password", key="adm_bk_restore_pin")
                        if up_zip_bk is not None and st.button(t("🚀 تأكيد واستعادة النسخة الكاملة"), type="primary", key="adm_bk_restore_btn"):
                            ok_p, _, err_p = verify_pin_with_lockout(int(curr_uid), zip_pin, conn=conn) if curr_uid else (False, None, "❌ جلسة غير صالحة.")
                            if not ok_p:
                                st.error(err_p or t("❌ رمز PIN غير صحيح."))
                            else:
                                ok_zr, msg_zr = restore_full_zip_backup(up_zip_bk.getvalue())
                                if ok_zr:
                                    log_system_event(conn, curr_uname, curr_fname, curr_role, action="RESTORE_FULL_ZIP_BACKUP", target=up_zip_bk.name, details=msg_zr)
                                    st.success(msg_zr)
                                    st.rerun()
                                else:
                                    st.error(msg_zr)

            with col_smtp:
                with st.container(border=True):
                    render_enterprise_section_heading(t("إعدادات خادم البريد وتنبيهات الـ CAPA (SMTP)"))
                    smtp_cfg = _get_smtp_config(conn)
                    smtp_en_in = st.checkbox(t("تفعيل إرسال إشعارات البريد الإلكتروني تلقائياً"), value=(smtp_cfg.get("smtp_enabled", "0") == "1"), key="adm_smtp_en")

                    sc1, sc2 = st.columns([2, 1])
                    with sc1:
                        smtp_host_in = st.text_input(t("خادم SMTP Host:"), value=smtp_cfg.get("smtp_host", ""), key="adm_smtp_host")
                    with sc2:
                        try:
                            def_port = int(smtp_cfg.get("smtp_port") or 587)
                        except ValueError:
                            def_port = 587
                        smtp_port_in = st.number_input(t("المنفذ (Port):"), min_value=1, max_value=65535, value=def_port, key="adm_smtp_port")

                    sc3, sc4 = st.columns(2)
                    with sc3:
                        smtp_user_in = st.text_input(t("حساب الإرسال (Email / Username):"), value=smtp_cfg.get("smtp_user", ""), key="adm_smtp_user")
                    with sc4:
                        smtp_pass_in = st.text_input(t("كلمة المرور (اتركها فارغة للإبقاء على الحالية):"), type="password", key="adm_smtp_pass")

                    sc5, sc6 = st.columns([1.6, 1])
                    with sc5:
                        smtp_from_in = st.text_input(t("اسم المُرسل الظاهر:"), value=smtp_cfg.get("smtp_from_name", "Enterprise QMS Portal"), key="adm_smtp_from")
                    with sc6:
                        try:
                            def_rem = max(1, int(smtp_cfg.get("capa_reminder_hours") or 48))
                        except ValueError:
                            def_rem = 48
                        capa_rem_in = st.number_input(t("تذكير CAPA قبل الاستحقاق (ساعة):"), min_value=1, max_value=720, value=def_rem, key="adm_capa_rem")

                    if st.button(t("💾 حفظ إعدادات البريد (SMTP)"), type="primary", width="stretch", key="adm_smtp_save"):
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
                            conn, curr_uname, curr_fname, curr_role,
                            action="UPDATE_SMTP_CONFIG", target="app_config",
                            details=f"تحديث إعدادات SMTP (مفعل={smtp_en_in}, host={smtp_host_in.strip()}, port={int(smtp_port_in)})",
                        )
                        st.success(t("✅ تم حفظ إعدادات البريد الإلكتروني بنجاح."))
                        st.rerun()

                    st.divider()
                    test_to_in = st.text_input(t("بريد لاختبار الإرسال:"), placeholder="name@company.com", key="adm_smtp_test_to")
                    sb1, sb2 = st.columns(2)
                    with sb1:
                        if st.button(t("📧 إرسال بريد اختباري"), width="stretch", key="adm_smtp_test_btn"):
                            if "@" not in test_to_in.strip():
                                st.error(t("❌ يرجى إدخال بريد إلكتروني صحيح للاختبار."))
                            else:
                                test_html = _wrap_qms_email_template(
                                    "رسالة اختبار من نظام المراجعات الداخلية",
                                    "SMTP Test",
                                    "<p>تم التحقق من إعدادات البريد الإلكتروني بنجاح. خدمة الإشعارات جاهزة للعمل.</p>",
                                )
                                ok_mail, msg_mail = send_html_email(conn, [test_to_in.strip()], "✅ اختبار إشعارات نظام المراجعة الداخلية QMS", test_html)
                                if ok_mail:
                                    log_system_event(
                                        conn, curr_uname, curr_fname, curr_role,
                                        action="SEND_TEST_EMAIL", target=test_to_in.strip(), details=msg_mail,
                                    )
                                    st.success(msg_mail)
                                else:
                                    st.error(msg_mail)
                    with sb2:
                        if st.button(t("🔔 تشغيل تذكيرات CAPA الآن"), width="stretch", key="adm_run_capa_rem"):
                            conn.execute("DELETE FROM app_config WHERE cfg_key = 'last_capa_reminder_date'")
                            conn.commit()
                            sent_cnt = run_automated_capa_reminders(conn)
                            log_system_event(
                                conn, curr_uname, curr_fname, curr_role,
                                action="RUN_CAPA_REMINDERS", target="capa_actions",
                                details=f"تشغيل فحص وتذكير CAPA يدوياً — تم إرسال {sent_cnt} إشعار",
                            )
                            st.info(t_fmt(
                                f"ℹ️ اكتمل فحص التذكيرات: تم إرسال ({sent_cnt}) إشعار بريد إلكتروني.",
                                f"ℹ️ Reminder check completed: ({sent_cnt}) email notification(s) sent.",
                            ))

            # --- إعدادات الهوية والتخصيص الكامل للمؤسسة (White-Label Studio) ---
            with st.container(border=True):
                render_enterprise_section_heading(t("إعدادات هوية المؤسسة، الشعارات، وأكواد النماذج (White-Label)"))
                prof_now = get_org_profile(conn)
                wl1, wl2 = st.columns(2)
                with wl1:
                    wl_name_ar = st.text_input(t("اسم المنصة / المؤسسة (عربي):"), value=prof_now["org_name_ar"], key="wl_org_ar")
                    wl_sub_ar = st.text_input(t("العنوان الفرعي (عربي):"), value=prof_now["org_subtitle_ar"], key="wl_sub_ar")
                    wl_c1_ar = st.text_input(t("الاسم القانوني للشركة الأولى في تقارير A4 (عربي):"), value=prof_now["org_company1_ar"], key="wl_c1_ar")
                    wl_c2_ar = st.text_input(t("الاسم القانوني للشركة الثانية — اختياري للمجموعات (عربي):"), value=prof_now["org_company2_ar"], key="wl_c2_ar")
                    wl_logo1_up = st.file_uploader(t("رفع شعار الشركة الأساسي (PNG/JPG):"), type=["png", "jpg", "jpeg", "webp"], key="wl_logo1")
                with wl2:
                    wl_name_en = st.text_input(t("اسم المنصة / المؤسسة (إنجليزي):"), value=prof_now["org_name_en"], key="wl_org_en")
                    wl_sub_en = st.text_input(t("العنوان الفرعي (إنجليزي):"), value=prof_now["org_subtitle_en"], key="wl_sub_en")
                    wl_c1_en = st.text_input(t("الاسم القانوني للشركة الأولى (إنجليزي):"), value=prof_now["org_company1_en"], key="wl_c1_en")
                    wl_c2_en = st.text_input(t("الاسم القانوني للشركة الثانية — اختياري (إنجليزي):"), value=prof_now["org_company2_en"], key="wl_c2_en")
                    wl_logo2_up = st.file_uploader(t("رفع الشعار الثاني — اختياري للمجموعات:"), type=["png", "jpg", "jpeg", "webp"], key="wl_logo2")

                render_enterprise_divider()
                fc1, fc2, fc3, fc4, fc5, fc6 = st.columns(6)
                with fc1:
                    wl_f01 = st.text_input(t("كود الخطة (F01):"), value=prof_now["form_code_f01"], key="wl_f01")
                with fc2:
                    wl_f02 = st.text_input(t("كود الإخطار (F02):"), value=prof_now["form_code_f02"], key="wl_f02")
                with fc3:
                    wl_f03 = st.text_input(t("كود الفحص (F03):"), value=prof_now["form_code_f03"], key="wl_f03")
                with fc4:
                    wl_f04 = st.text_input(t("كود التقرير (F04):"), value=prof_now["form_code_f04"], key="wl_f04")
                with fc5:
                    wl_irev = st.text_input(t("الإصدار والمراجعة:"), value=prof_now["form_issue_rev"], key="wl_irev")
                with fc6:
                    wl_std = st.text_input(t("المواصفة المرجعية:"), value=prof_now["org_standard_label"], key="wl_std")

                wl_unit_ar = st.text_input(t("مسمى الوحدة التنظيمية في التقارير (مصنع / فرع / موقع):"), value=prof_now["org_unit_label_ar"], key="wl_unit_ar")

                if st.button(t("💾 حفظ هوية المؤسسة وإعدادات النماذج"), icon=":material/save:", type="primary", key="adm_grp_save_btn"):
                    wl_updates = {
                        "org_name_ar": wl_name_ar.strip() or prof_now["org_name_ar"],
                        "org_name_en": wl_name_en.strip() or prof_now["org_name_en"],
                        "org_subtitle_ar": wl_sub_ar.strip(),
                        "org_subtitle_en": wl_sub_en.strip(),
                        "org_company1_ar": wl_c1_ar.strip(),
                        "org_company1_en": wl_c1_en.strip(),
                        "org_company2_ar": wl_c2_ar.strip(),
                        "org_company2_en": wl_c2_en.strip(),
                        "form_code_f01": wl_f01.strip() or "IMS-IA-PLAN",
                        "form_code_f02": wl_f02.strip() or "IMP-IA-F02",
                        "form_code_f03": wl_f03.strip() or "IMP-IA-F03",
                        "form_code_f04": wl_f04.strip() or "IMP-IA-F04",
                        "form_issue_rev": wl_irev.strip() or "Issue: 1 / Rev.: 0",
                        "org_standard_label": wl_std.strip() or "ISO 9001:2015 / ISO 19011",
                        "org_unit_label_ar": wl_unit_ar.strip() or "المصنع / الموقع",
                    }
                    if wl_logo1_up is not None:
                        wl_updates["org_logo1_path"] = save_org_logo(wl_logo1_up, slot=1)
                    if wl_logo2_up is not None:
                        wl_updates["org_logo2_path"] = save_org_logo(wl_logo2_up, slot=2)
                    for k_w, v_w in wl_updates.items():
                        conn.execute("INSERT OR REPLACE INTO app_config (cfg_key, cfg_value) VALUES (?, ?)", (k_w, v_w))
                    conn.commit()
                    clear_db_cache()
                    log_system_event(
                        conn, curr_uname, curr_fname, curr_role,
                        action="UPDATE_ORG_BRANDING", target="app_config",
                        details=f"تحديث هوية المؤسسة والنماذج ({wl_updates['org_name_ar']})",
                    )
                    st.success(t("✅ تم حفظ هوية المؤسسة والشعارات وأكواد النماذج بنجاح."))
                    st.rerun()
