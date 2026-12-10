"""Tests for User Edit (with optional password reset), safe ISO-compliant User Delete, and Audit Log."""

import json

from sqlalchemy import select

from backend.app.models.entities import AuditEvent, User


def _login(client, org_id: int, username: str, password: str) -> dict[str, str]:
    r = client.post(
        "/api/v1/auth/login",
        json={"organization_id": org_id, "username": username, "password": password},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_update_user_with_optional_password_reset_and_audit_log_no_leak(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    sf = api_ctx["session_factory"]
    admin_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")

    created = client.post(
        "/api/v1/users",
        headers=admin_hdrs,
        json={
            "username": "u_edit_test",
            "display_name": "Original Name",
            "email": "orig@example.local",
            "role_key": "auditee",
            "scope_mode": "factory_dept",
            "password": "OldPassword1!",
            "scopes": [{"factory_id": ids["f1_id"], "department_id": ids["d1_id"]}],
        },
    )
    assert created.status_code == 201, created.text
    uid = created.json()["id"]

    # 1. Update profile/role WITHOUT password -> old password still works
    upd1 = client.patch(
        f"/api/v1/users/{uid}",
        headers=admin_hdrs,
        json={
            "display_name": "Updated Auditor",
            "role_key": "auditor",
            "scope_mode": "factories",
            "scopes": [{"factory_id": ids["f1_id"], "department_id": None}],
        },
    )
    assert upd1.status_code == 200, upd1.text
    assert upd1.json()["display_name"] == "Updated Auditor"
    assert upd1.json()["role_key"] == "auditor"
    assert client.post(
        "/api/v1/auth/login",
        json={"organization_id": ids["org1_id"], "username": "u_edit_test", "password": "OldPassword1!"},
    ).status_code == 200

    # 2. Weak password (< 8 chars) rejected with 422
    weak = client.patch(f"/api/v1/users/{uid}", headers=admin_hdrs, json={"password": "123"})
    assert weak.status_code == 422

    # 3. Strong password updates hash -> old password fails (401), new succeeds (200)
    new_secret = "BrandNewPass99!"
    upd2 = client.patch(f"/api/v1/users/{uid}", headers=admin_hdrs, json={"password": new_secret})
    assert upd2.status_code == 200, upd2.text

    assert client.post(
        "/api/v1/auth/login",
        json={"organization_id": ids["org1_id"], "username": "u_edit_test", "password": "OldPassword1!"},
    ).status_code == 401
    assert client.post(
        "/api/v1/auth/login",
        json={"organization_id": ids["org1_id"], "username": "u_edit_test", "password": new_secret},
    ).status_code == 200

    # 4. AuditEvent records USER_UPDATED with changed_fields and NEVER leaks the password
    db = sf()
    try:
        events = (
            db.execute(
                select(AuditEvent).where(
                    AuditEvent.entity_type == "user",
                    AuditEvent.entity_id == str(uid),
                    AuditEvent.action == "USER_UPDATED",
                )
            )
            .scalars()
            .all()
        )
        assert len(events) >= 2
        raw_all = " ".join(e.details_json for e in events)
        assert new_secret not in raw_all
        last_details = json.loads(events[-1].details_json)
        assert "password" in last_details.get("changed_fields", [])
    finally:
        db.close()


def test_delete_unreferenced_user_succeeds_and_audits_user_deleted(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    sf = api_ctx["session_factory"]
    admin1_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    auditee1_hdrs = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")
    admin2_hdrs = _login(client, ids["org2_id"], "admin2", "AdminPass2!")

    created = client.post(
        "/api/v1/users",
        headers=admin1_hdrs,
        json={
            "username": "u_mistake",
            "display_name": "Added By Mistake",
            "email": "mistake@example.local",
            "role_key": "viewer",
            "scope_mode": "all",
            "password": "TempPassword1!",
            "scopes": [],
        },
    )
    assert created.status_code == 201, created.text
    uid = created.json()["id"]

    # Non-admin and cross-org admin are blocked (403)
    assert client.delete(f"/api/v1/users/{uid}", headers=auditee1_hdrs).status_code == 403
    assert client.delete(f"/api/v1/users/{uid}", headers=admin2_hdrs).status_code == 403

    # Authorized admin deletes unreferenced user -> 204
    del_r = client.delete(f"/api/v1/users/{uid}", headers=admin1_hdrs)
    assert del_r.status_code == 204, del_r.text

    db = sf()
    try:
        assert db.get(User, uid) is None
        ev = db.execute(
            select(AuditEvent).where(
                AuditEvent.entity_type == "user",
                AuditEvent.entity_id == str(uid),
                AuditEvent.action == "USER_DELETED",
            )
        ).scalar_one_or_none()
        assert ev is not None
        assert "u_mistake" in ev.details_json
    finally:
        db.close()


def test_delete_user_blocks_self_delete_and_referenced_users_with_409(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    sf = api_ctx["session_factory"]
    admin1_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")

    # 1. Admin cannot delete own account -> 409
    self_del = client.delete(f"/api/v1/users/{ids['admin1_id']}", headers=admin1_hdrs)
    assert self_del.status_code == 409, self_del.text

    # 2. User who signed an audit cannot be deleted -> 409 (ISO audit trail integrity)
    u_resp = client.post(
        "/api/v1/users",
        headers=admin1_hdrs,
        json={
            "username": "u_signer_keep",
            "display_name": "Auditor Signer",
            "email": "signer@example.local",
            "role_key": "auditor",
            "scope_mode": "factories",
            "password": "SignerPass1!",
            "scopes": [{"factory_id": ids["f1_id"], "department_id": None}],
        },
    )
    assert u_resp.status_code == 201
    signer_id = u_resp.json()["id"]
    signer_hdrs = _login(client, ids["org1_id"], "u_signer_keep", "SignerPass1!")

    audit = client.post(
        "/api/v1/audits",
        headers=admin1_hdrs,
        json={"factory_id": ids["f1_id"], "department_id": ids["d1_id"], "audit_number": "IA-DEL-USER-1"},
    ).json()
    sign_r = client.post(
        f"/api/v1/audits/{audit['id']}/signatures",
        headers=signer_hdrs,
        json={"form_code": "IMP-IA-F04", "role_key": "auditor"},
    )
    assert sign_r.status_code == 201

    del_signer = client.delete(f"/api/v1/users/{signer_id}", headers=admin1_hdrs)
    assert del_signer.status_code == 409, del_signer.text

    db = sf()
    try:
        assert db.get(User, signer_id) is not None
    finally:
        db.close()


def test_portal_users_table_wired_with_edit_password_and_delete_modals(api_ctx):
    client = api_ctx["client"]
    js = client.get("/portal/app.js").text

    assert "/api/v1/users/${u.id}" in js
    assert 'method: "DELETE"' in js
    assert 'type: "password"' in js
    assert "تعديل بيانات المستخدم" in js
    assert "تأكيد حذف المستخدم" in js
