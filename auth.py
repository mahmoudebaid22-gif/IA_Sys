import html
import json
import streamlit as st
from database import (
    ALL_PERMISSION_KEYS,
    DEFAULT_ROLE_DEFINITIONS,
    PERMISSION_DEFINITIONS,
    authenticate_user,
    clear_db_cache,
    get_org_profile,
    hash_pin_pbkdf2,
    log_system_event,
)
from logger_setup import sys_logger
from ui_components import render_enterprise_section_heading
from i18n import get_theme, t, t_fmt

ROLE_LABELS_AR = {
    k: v["role_name_ar"] for k, v in DEFAULT_ROLE_DEFINITIONS.items()
}

# مصفوفة الصلاحيات الافتراضية لكل دور (تُستكمل وتُتجاوز ديناميكياً من roles_master و user_permissions)
ROLE_PERMISSIONS = {
    k: dict(v["permissions"]) for k, v in DEFAULT_ROLE_DEFINITIONS.items()
}


def _safe_json_list(raw_val) -> list[str]:
    if isinstance(raw_val, list):
        return [" ".join(str(x).split()).strip() for x in raw_val if str(x).strip()]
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


def get_roles_catalog(conn) -> dict[str, dict]:
    """قراءة كل الأدوار الوظيفية وقوالب صلاحياتها من قاعدة البيانات."""
    catalog: dict[str, dict] = {}
    for k, d in DEFAULT_ROLE_DEFINITIONS.items():
        catalog[k] = {
            "role_key": k,
            "role_name_ar": d["role_name_ar"],
            "role_name_en": d["role_name_en"],
            "permissions": dict(d["permissions"]),
            "is_system": int(d.get("is_system", 1)),
            "description": d.get("description", ""),
        }
    if conn is None:
        return catalog
    try:
        rows = conn.execute(
            "SELECT role_key, role_name_ar, role_name_en, permissions_json, is_system, description FROM roles_master ORDER BY is_system DESC, role_key ASC"
        ).fetchall()
        for r in rows:
            rk = str(r["role_key"] or "").lower().strip()
            if not rk:
                continue
            base_perms = dict(catalog.get(rk, {}).get("permissions", {pk: False for pk in ALL_PERMISSION_KEYS}))
            try:
                loaded = json.loads(r["permissions_json"] or "{}")
                if isinstance(loaded, dict):
                    for pk in ALL_PERMISSION_KEYS:
                        if pk in loaded:
                            base_perms[pk] = bool(loaded[pk])
            except Exception:
                pass
            catalog[rk] = {
                "role_key": rk,
                "role_name_ar": str(r["role_name_ar"] or rk).strip(),
                "role_name_en": str(r["role_name_en"] or r["role_name_ar"] or rk).strip(),
                "permissions": base_perms,
                "is_system": int(r["is_system"] or 0),
                "description": str(r["description"] or "").strip(),
            }
    except Exception:
        pass
    return catalog


def get_role_label(conn, role_key: str) -> str:
    rk = str(role_key or "").lower().strip()
    if conn is not None:
        cat = get_roles_catalog(conn)
        if rk in cat:
            return cat[rk]["role_name_ar"]
    return ROLE_LABELS_AR.get(rk, rk)


def get_role_permissions(conn, role_key: str) -> dict[str, bool]:
    rk = str(role_key or "auditee").lower().strip()
    cat = get_roles_catalog(conn)
    if rk in cat:
        return dict(cat[rk]["permissions"])
    return {pk: bool(ROLE_PERMISSIONS.get(rk, {}).get(pk, False)) for pk in ALL_PERMISSION_KEYS}


def get_user_effective_permissions(conn, user_id: int | None, role_key: str) -> tuple[dict[str, bool], dict[str, bool]]:
    """حساب الصلاحيات الفعلية للمستخدم: قالب الدور + الاستثناءات الفردية في user_permissions."""
    effective = get_role_permissions(conn, role_key)
    overrides: dict[str, bool] = {}
    if conn is not None and user_id is not None:
        try:
            rows = conn.execute(
                "SELECT perm_key, is_allowed FROM user_permissions WHERE user_id = ?",
                (int(user_id),),
            ).fetchall()
            for r in rows:
                pk = str(r["perm_key"] or "").strip()
                if pk in effective or pk in ALL_PERMISSION_KEYS:
                    val = bool(int(r["is_allowed"] or 0) == 1)
                    effective[pk] = val
                    overrides[pk] = val
        except Exception:
            pass
    return effective, overrides


def save_user_permissions(
    conn,
    user_id: int,
    role_key: str,
    desired_perms: dict[str, bool],
    updated_by: str = "",
) -> int:
    """حفظ فروقات الصلاحيات الفردية للمستخدم مقارنة بقالب دوره الأساسي. يرجع عدد الصلاحيات المخصصة."""
    base_perms = get_role_permissions(conn, role_key)
    conn.execute("DELETE FROM user_permissions WHERE user_id = ?", (int(user_id),))
    override_count = 0
    for pk in ALL_PERMISSION_KEYS:
        desired_val = bool(desired_perms.get(pk, base_perms.get(pk, False)))
        base_val = bool(base_perms.get(pk, False))
        if desired_val != base_val:
            conn.execute(
                """
                INSERT INTO user_permissions (user_id, perm_key, is_allowed, updated_at, updated_by)
                VALUES (?, ?, ?, datetime('now', 'localtime'), ?)
                """,
                (int(user_id), pk, 1 if desired_val else 0, str(updated_by or "")),
            )
            override_count += 1
    return override_count


def compute_user_scope(user_obj: dict | None) -> dict:
    """حساب نطاق العزل المؤسسي المرن (الكل / مصانع محددة / مصنع وإدارات محددة) للمستخدم."""
    if not user_obj:
        return {
            "scope_mode": "factory_dept",
            "is_restricted": True,
            "is_dept_restricted": True,
            "factories": [],
            "departments": [],
            "factory": "",
            "department": "",
        }

    role = str(user_obj.get("role") or "auditee").lower().strip()
    raw_mode = str(user_obj.get("scope_mode") or "role_default").lower().strip()
    if raw_mode not in ("role_default", "all", "factories", "factory_dept"):
        raw_mode = "role_default"

    eff_mode = raw_mode
    if raw_mode == "role_default":
        eff_mode = "factory_dept" if role == "auditee" else "all"

    fac_list = _safe_json_list(user_obj.get("allowed_factories_json"))
    legacy_fac = " ".join(str(user_obj.get("factory") or "").split()).strip()
    if not fac_list and legacy_fac and legacy_fac.lower() not in ("الكل", "all"):
        fac_list = [legacy_fac]
    fac_list = [f for f in fac_list if f.lower() not in ("الكل", "all")]

    dept_list = _safe_json_list(user_obj.get("allowed_departments_json"))
    legacy_dept = " ".join(str(user_obj.get("department") or "").split()).strip()
    if not dept_list and legacy_dept and legacy_dept.lower() not in ("الكل", "all"):
        dept_list = [legacy_dept]
    dept_list = [d for d in dept_list if d.lower() not in ("الكل", "all")]

    if eff_mode == "all":
        return {
            "scope_mode": "all",
            "is_restricted": False,
            "is_dept_restricted": False,
            "factories": [],
            "departments": [],
            "factory": "",
            "department": "",
        }

    if eff_mode == "factories":
        return {
            "scope_mode": "factories",
            "is_restricted": bool(fac_list),
            "is_dept_restricted": False,
            "factories": fac_list,
            "departments": [],
            "factory": fac_list[0] if len(fac_list) == 1 else "، ".join(fac_list),
            "department": "",
        }

    # eff_mode == "factory_dept"
    return {
        "scope_mode": "factory_dept",
        "is_restricted": True,
        "is_dept_restricted": True,
        "factories": fac_list,
        "departments": dept_list,
        "factory": fac_list[0] if len(fac_list) == 1 else "، ".join(fac_list),
        "department": dept_list[0] if len(dept_list) == 1 else "، ".join(dept_list),
    }


def matches_user_scope(
    row_factory: str,
    row_department: str = "",
    scope: dict | None = None,
    check_department: bool = True,
) -> bool:
    """التحقق من وقوع سجل معين ضمن نطاق المصانع والإدارات المسموحة للمستخدم."""
    sc = scope if scope is not None else get_user_scope()
    if not sc.get("is_restricted"):
        return True

    allowed_facs = [str(f).strip().lower() for f in (sc.get("factories") or []) if str(f).strip()]
    r_fac = " ".join(str(row_factory or "").split()).strip().lower()
    if allowed_facs:
        if r_fac and r_fac not in ("الكل", "all") and r_fac not in allowed_facs:
            return False
        if not r_fac:
            return False

    if check_department and sc.get("is_dept_restricted"):
        allowed_depts = [str(d).strip().lower() for d in (sc.get("departments") or []) if str(d).strip()]
        if not allowed_depts:
            return False
        r_dept = " ".join(str(row_department or "").split()).strip().lower()
        if r_dept not in allowed_depts:
            return False

    return True


def get_current_user() -> dict | None:
    return st.session_state.get("auth_user")


def has_permission(perm_key: str) -> bool:
    user = get_current_user()
    if not user:
        return False
    perms = user.get("permissions")
    if isinstance(perms, dict) and perm_key in perms:
        return bool(perms.get(perm_key, False))
    role = str(user.get("role", "auditee")).lower().strip()
    return bool(ROLE_PERMISSIONS.get(role, {}).get(perm_key, False))


def get_user_scope() -> dict:
    """إرجاع نطاق العزل المؤسسي (المصانع والإدارات) للمستخدم الحالي."""
    user = get_current_user()
    if not user:
        return compute_user_scope(None)
    if isinstance(user.get("scope"), dict):
        return user["scope"]
    return compute_user_scope(user)


def _hydrate_user_session(conn, row_dict: dict) -> dict:
    uid = row_dict.get("id")
    role_key = str(row_dict.get("role") or "auditee").lower().strip()
    eff_perms, overrides = get_user_effective_permissions(conn, uid, role_key)
    role_label = get_role_label(conn, role_key)
    scope = compute_user_scope(row_dict)
    return {
        "id": uid,
        "username": str(row_dict.get("username") or row_dict.get("full_name") or "").strip(),
        "full_name": str(row_dict.get("full_name") or row_dict.get("username") or "").strip(),
        "role": role_key,
        "role_label": role_label,
        "department": str(row_dict.get("department") or "").strip(),
        "factory": str(row_dict.get("factory") or "").strip(),
        "scope_mode": str(row_dict.get("scope_mode") or "role_default").strip(),
        "allowed_factories_json": str(row_dict.get("allowed_factories_json") or "[]"),
        "allowed_departments_json": str(row_dict.get("allowed_departments_json") or "[]"),
        "must_change_password": int(row_dict.get("must_change_password") or 0),
        "permissions": eff_perms,
        "permission_overrides": overrides,
        "scope": scope,
    }


def logout_user(conn):
    user = get_current_user()
    if user:
        log_system_event(
            conn,
            username=user.get("username", ""),
            full_name=user.get("full_name", ""),
            role=user.get("role", ""),
            action="LOGOUT",
            target="session",
            details="تسجيل خروج من النظام",
        )
        sys_logger.info(f"LOGOUT: user={user.get('username')} ({user.get('role')})")
    st.session_state.pop("auth_user", None)
    st.rerun()


def render_login_screen(conn) -> dict | None:
    """عرض شاشة الدخول المؤسسية وإرجاع بيانات المستخدم مع التحقق اللحظي من صلاحية الجلسة والصلاحيات."""
    existing = get_current_user()
    if existing:
        uid = existing.get("id")
        row = None
        if uid is not None:
            row = conn.execute(
                """
                SELECT id, username, full_name, role, department, factory, is_active,
                       COALESCE(must_change_password, 0) AS must_change_password,
                       COALESCE(scope_mode, 'role_default') AS scope_mode,
                       COALESCE(allowed_factories_json, '[]') AS allowed_factories_json,
                       COALESCE(allowed_departments_json, '[]') AS allowed_departments_json
                FROM users_sign WHERE id = ?
                """,
                (uid,),
            ).fetchone()

        if not row or int(row["is_active"] or 0) != 1:
            log_system_event(
                conn,
                username=existing.get("username", ""),
                full_name=existing.get("full_name", ""),
                role=str(existing.get("role") or "").lower().strip(),
                action="SESSION_REVOKED",
                target=f"users_sign:{uid}",
                details="تم إبطال الجلسة النشطة تلقائياً بسبب تعطيل الحساب أو حذفه",
            )
            sys_logger.warning(f"SESSION_REVOKED: user_id={uid} username={existing.get('username')}")
            st.session_state.pop("auth_user", None)
            st.session_state["auth_notice"] = t("⛔ تم إنهاء جلستك فوراً لأن حسابك غير نشط أو تم تعطيله. يرجى مراجعة مدير النظام.")
            st.rerun()

        if int(row["must_change_password"] or 0) == 1:
            _, col_chg, _ = st.columns([1, 1.4, 1])
            with col_chg:
                with st.container(border=True, key="force_pw_change_card"):
                    render_enterprise_section_heading(t("تعيين كلمة مرور جديدة إلزامياً لأول دخول"))
                    st.warning(t("🔒 لحماية بيانات مؤسستك، يرجى تغيير كلمة المرور الافتراضية قبل متابعة استخدام النظام."))
                    with st.form("force_pw_change_form", border=False):
                        p1 = st.text_input(t("كلمة المرور الجديدة (6 أحرف/أرقام على الأقل):"), type="password")
                        p2 = st.text_input(t("تأكيد كلمة المرور الجديدة:"), type="password")
                        if st.form_submit_button(t("حفظ وتفعيل كلمة المرور الجديدة"), type="primary", width="stretch"):
                            if len(p1.strip()) < 6:
                                st.error(t("❌ يجب أن تتكون كلمة المرور من 6 أحرف أو أرقام على الأقل."))
                            elif p1.strip() != p2.strip():
                                st.error(t("❌ كلمتا المرور غير متطابقتين."))
                            elif p1.strip() == "admin123":
                                st.error(t("❌ لا يمكن استخدام كلمة المرور الافتراضية admin123 مرة أخرى."))
                            else:
                                new_hash = hash_pin_pbkdf2(p1.strip())
                                conn.execute(
                                    "UPDATE users_sign SET pin_pbkdf2 = ?, must_change_password = 0, pin_migrated_at = datetime('now', 'localtime') WHERE id = ?",
                                    (new_hash, int(uid)),
                                )
                                conn.commit()
                                clear_db_cache()
                                log_system_event(
                                    conn,
                                    username=str(row["username"] or ""),
                                    full_name=str(row["full_name"] or ""),
                                    role=str(row["role"] or ""),
                                    action="FORCE_PASSWORD_CHANGE",
                                    target=f"users_sign:{uid}",
                                    details="تم تغيير كلمة المرور الافتراضية عند أول تسجيل دخول",
                                )
                                st.success(t("✅ تم تحديث كلمة المرور بنجاح."))
                                st.rerun()
            return None

        refreshed = _hydrate_user_session(conn, dict(row))
        st.session_state["auth_user"] = refreshed
        return refreshed

    auth_notice = st.session_state.pop("auth_notice", None)
    is_dark = get_theme() == "dark"
    lc_bg = "#111827" if is_dark else "#FFFFFF"
    lc_bd = "#334155" if is_dark else "#DCE2EA"
    lc_top = "#2563EB" if is_dark else "#183B63"
    lc_eyebrow = "#93C5FD" if is_dark else "#183B63"
    lc_title = "#F8FAFC" if is_dark else "#0F172A"
    lc_sub = "#94A3B8" if is_dark else "#64748B"

    org_prof = get_org_profile(conn)
    eyebrow_txt = html.escape(f"{org_prof.get('org_standard_label') or 'ISO 19011 / ISO 9001'} • Enterprise QMS Portal", quote=True)
    title_txt = html.escape(t_fmt(org_prof.get("org_name_ar") or "نظام إدارة المراجعات الداخلية والجودة", org_prof.get("org_name_en") or "Internal Audit & Quality Management System"), quote=True)

    st.html(f"""
    <style>
    .login-card {{
        max-width: 480px;
        margin: 18px auto 14px auto;
        background: {lc_bg};
        border: 1px solid {lc_bd};
        border-top: 4px solid {lc_top};
        border-radius: 10px;
        padding: 24px 28px;
        box-shadow: 0 1px 3px rgba(15, 23, 42, 0.05);
        text-align: center;
    }}
    .login-eyebrow {{
        font-family: 'Inter', sans-serif;
        font-size: 11px;
        font-weight: 700;
        color: {lc_eyebrow};
        letter-spacing: 0.6px;
        text-transform: uppercase;
        margin-bottom: 6px;
    }}
    </style>
    <div class="login-card">
        <div class="login-eyebrow">{eyebrow_txt}</div>
        <div style="font-size: 20px; font-weight: 700; color: {lc_title};">{title_txt}</div>
        <div style="font-size: 13px; color: {lc_sub}; margin-top: 4px;">{html.escape(t_fmt("بوابة الحوكمة والتدقيق الميداني والاعتماد الإلكتروني", "Governance, Field Audit & Electronic Sign-Off Portal"), quote=True)}</div>
    </div>
    """)

    _, col_mid, _ = st.columns([1, 1.4, 1])
    with col_mid:
        if auth_notice:
            st.error(auth_notice)
        with st.container(border=True, key="login_form_card"):
            render_enterprise_section_heading(t("تسجيل الدخول المعتمد"))
            with st.form("enterprise_login_form", clear_on_submit=False, border=False):
                username_in = st.text_input(t("اسم المستخدم (Username):"), placeholder=t("مثال: admin أو الاسم المسجل"))
                password_in = st.text_input(t("كلمة المرور / رمز التوقيع (PIN):"), type="password", placeholder="••••••••")
                submitted = st.form_submit_button(t("دخول إلى النظام"), type="primary", width="stretch")

                if submitted:
                    if not username_in.strip() or not password_in.strip():
                        st.error(t("❌ يرجى إدخال اسم المستخدم وكلمة المرور."))
                    else:
                        user_obj, auth_err = authenticate_user(conn, username_in.strip(), password_in.strip())
                        if user_obj:
                            row_full = conn.execute(
                                """
                                SELECT id, username, full_name, role, department, factory, is_active,
                                       COALESCE(must_change_password, 0) AS must_change_password,
                                       COALESCE(scope_mode, 'role_default') AS scope_mode,
                                       COALESCE(allowed_factories_json, '[]') AS allowed_factories_json,
                                       COALESCE(allowed_departments_json, '[]') AS allowed_departments_json
                                FROM users_sign WHERE id = ?
                                """,
                                (user_obj["id"],),
                            ).fetchone()
                            hydrated = _hydrate_user_session(conn, dict(row_full) if row_full else user_obj)
                            st.session_state["auth_user"] = hydrated
                            log_system_event(
                                conn,
                                username=hydrated["username"],
                                full_name=hydrated["full_name"],
                                role=hydrated["role"],
                                action="LOGIN_SUCCESS",
                                target="auth",
                                details="تم تسجيل الدخول بنجاح",
                            )
                            sys_logger.info(f"LOGIN_SUCCESS: user={hydrated['username']} role={hydrated['role']}")
                            st.rerun()
                        else:
                            fail_reason = auth_err or "محاولة دخول فاشلة (بيانات غير صحيحة أو حساب معطل)"
                            log_system_event(
                                conn,
                                username=username_in.strip(),
                                full_name="غير معروف",
                                role="unknown",
                                action="LOGIN_FAILED",
                                target="auth",
                                details=fail_reason,
                            )
                            sys_logger.warning(f"LOGIN_FAILED: username={username_in.strip()} reason={fail_reason}")
                            st.error(fail_reason)

        st.caption(t("ℹ️ جميع عمليات الدخول والتعديل والتوقيع مسجلة في سجل التدقيق المركزي (system_audit_log)."))
    return None
