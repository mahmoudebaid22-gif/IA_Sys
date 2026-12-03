import streamlit as st
from database import authenticate_user, log_system_event
from logger_setup import sys_logger

ROLE_LABELS_AR = {
    "admin": "مدير النظام (Admin)",
    "quality_manager": "مدير جودة (Quality Manager)",
    "auditor": "مراجع داخلي (Auditor)",
    "auditee": "جهة مراجع عليها (Auditee)",
}

# مصفوفة الصلاحيات لكل دور
ROLE_PERMISSIONS = {
    "admin": {
        "view_dashboard": True,
        "edit_plan": True,
        "approve_plan": True,
        "exec_audit": True,
        "manage_capa": True,
        "view_master": True,
        "manage_users": True,
        "view_qualifications": True,
        "manage_qualifications": True,
    },
    "quality_manager": {
        "view_dashboard": True,
        "edit_plan": True,
        "approve_plan": True,
        "exec_audit": True,
        "manage_capa": True,
        "view_master": True,
        "manage_users": False,
        "view_qualifications": True,
        "manage_qualifications": True,
    },
    "auditor": {
        "view_dashboard": True,
        "edit_plan": False,
        "approve_plan": False,
        "exec_audit": True,
        "manage_capa": True,
        "view_master": False,
        "manage_users": False,
        "view_qualifications": True,
        "manage_qualifications": False,
    },
    "auditee": {
        "view_dashboard": True,
        "edit_plan": False,
        "approve_plan": False,
        "exec_audit": True,   # للتوقيع كجهة مراجع عليها والرد على CAPA
        "manage_capa": True,
        "view_master": False,
        "manage_users": False,
        "view_qualifications": False,
        "manage_qualifications": False,
    },
}


def get_current_user() -> dict | None:
    return st.session_state.get("auth_user")


def has_permission(perm_key: str) -> bool:
    user = get_current_user()
    if not user:
        return False
    role = str(user.get("role", "auditee")).lower().strip()
    return bool(ROLE_PERMISSIONS.get(role, {}).get(perm_key, False))


def get_user_scope() -> dict:
    """إرجاع نطاق العزل المؤسسي (المصنع والإدارة) للمستخدم الحالي"""
    user = get_current_user()
    if not user:
        return {"is_restricted": True, "factory": "", "department": ""}
    
    role = str(user.get("role", "auditee")).lower().strip()
    is_restricted = role == "auditee"
    
    return {
        "is_restricted": is_restricted,
        "factory": str(user.get("factory") or "").strip(),
        "department": str(user.get("department") or "").strip(),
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
            details="تسجيل خروج من النظام"
        )
        sys_logger.info(f"LOGOUT: user={user.get('username')} ({user.get('role')})")
    st.session_state.pop("auth_user", None)
    st.rerun()


def render_login_screen(conn) -> dict | None:
    """عرض شاشة الدخول المؤسسية وإرجاع بيانات المستخدم مع التحقق اللحظي من صلاحية الجلسة"""
    existing = get_current_user()
    if existing:
        uid = existing.get("id")
        row = None
        if uid is not None:
            row = conn.execute(
                "SELECT id, username, full_name, role, department, factory, is_active FROM users_sign WHERE id = ?",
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
            st.session_state["auth_notice"] = "⛔ تم إنهاء جلستك فوراً لأن حسابك غير نشط أو تم تعطيله. يرجى مراجعة مدير النظام."
            st.rerun()

        refreshed = {
            "id": row["id"],
            "username": str(row["username"] or row["full_name"] or "").strip(),
            "full_name": str(row["full_name"] or row["username"] or "").strip(),
            "role": str(row["role"] or "auditee").lower().strip(),
            "department": str(row["department"] or "").strip(),
            "factory": str(row["factory"] or "").strip(),
        }
        st.session_state["auth_user"] = refreshed
        return refreshed

    auth_notice = st.session_state.pop("auth_notice", None)

    st.markdown("""
    <style>
    .login-card {
        max-width: 460px;
        margin: 40px auto 16px auto;
        background: linear-gradient(145deg, #0F172A, #1E293B);
        border: 1px solid #334155;
        border-top: 4px solid #10B981;
        border-radius: 16px;
        padding: 28px 32px;
        box-shadow: 0 20px 40px rgba(0,0,0,0.45);
        text-align: center;
    }
    </style>
    <div class="login-card">
        <div style="font-size: 38px; margin-bottom: 8px;">🏭🛡️</div>
        <div style="font-size: 21px; font-weight: 900; color: #FFFFFF;">نظام إدارة المراجعات الداخلية والجودة</div>
        <div style="font-size: 13px; color: #94A3B8; margin-top: 4px;">ISO 19011 / ISO 9001 Enterprise QMS Portal</div>
    </div>
    """, unsafe_allow_html=True)

    _, col_mid, _ = st.columns([1, 1.4, 1])
    with col_mid:
        if auth_notice:
            st.error(auth_notice)
        with st.container(border=True):
            st.markdown('<div style="font-size: 16px; font-weight: 800; color: #F8FAFC; margin-bottom: 10px;">🔐 تسجيل الدخول المعتمد</div>', unsafe_allow_html=True)
            with st.form("enterprise_login_form", clear_on_submit=False):
                username_in = st.text_input("اسم المستخدم (Username):", placeholder="مثال: admin أو الاسم المسجل")
                password_in = st.text_input("كلمة المرور / رمز التوقيع (PIN):", type="password", placeholder="••••••••")
                submitted = st.form_submit_button("دخول إلى النظام 🚀", type="primary", width="stretch")

                if submitted:
                    if not username_in.strip() or not password_in.strip():
                        st.error("❌ يرجى إدخال اسم المستخدم وكلمة المرور.")
                    else:
                        user_obj, auth_err = authenticate_user(conn, username_in.strip(), password_in.strip())
                        if user_obj:
                            st.session_state["auth_user"] = user_obj
                            log_system_event(
                                conn,
                                username=user_obj["username"],
                                full_name=user_obj["full_name"],
                                role=user_obj["role"],
                                action="LOGIN_SUCCESS",
                                target="auth",
                                details="تم تسجيل الدخول بنجاح"
                            )
                            sys_logger.info(f"LOGIN_SUCCESS: user={user_obj['username']} role={user_obj['role']}")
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
                                details=fail_reason
                            )
                            sys_logger.warning(f"LOGIN_FAILED: username={username_in.strip()} reason={fail_reason}")
                            st.error(fail_reason)

        st.caption("ℹ️ جميع عمليات الدخول والتعديل والتوقيع مسجلة في سجل التدقيق المركزي (system_audit_log).")
    return None