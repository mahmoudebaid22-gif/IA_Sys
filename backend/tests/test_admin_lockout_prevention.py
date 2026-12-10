"""Tests for Admin Lockout Prevention: no self-disable, no self-demotion, and last-active-admin protection."""

from backend.app.models.entities import User


def _login(client, org_id: int, username: str, password: str) -> dict[str, str]:
    r = client.post(
        "/api/v1/auth/login",
        json={"organization_id": org_id, "username": username, "password": password},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_admin_cannot_disable_or_demote_self(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    sf = api_ctx["session_factory"]
    admin_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")

    # Self-disable blocked with 409
    r_dis = client.patch(
        f"/api/v1/users/{ids['admin1_id']}",
        headers=admin_hdrs,
        json={"is_active": False},
    )
    assert r_dis.status_code == 409, r_dis.text

    # Self-demotion blocked with 409
    r_dem = client.patch(
        f"/api/v1/users/{ids['admin1_id']}",
        headers=admin_hdrs,
        json={"role_key": "auditor"},
    )
    assert r_dem.status_code == 409, r_dem.text

    # Admin1 remains active admin and can still call /me
    assert client.get("/api/v1/me", headers=admin_hdrs).status_code == 200
    db = sf()
    try:
        u = db.get(User, ids["admin1_id"])
        assert u.is_active is True
        assert u.role_key == "admin"
    finally:
        db.close()


def test_second_admin_can_be_disabled_but_last_active_admin_is_protected(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    admin1_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")

    # Create a second admin in Org 1
    r2 = client.post(
        "/api/v1/users",
        headers=admin1_hdrs,
        json={
            "username": "admin1_backup",
            "display_name": "Backup Admin",
            "email": "backup@example.local",
            "role_key": "admin",
            "scope_mode": "all",
            "password": "BackupPass1!",
            "scopes": [],
        },
    )
    assert r2.status_code == 201, r2.text
    admin2_id = r2.json()["id"]

    # admin1 CAN disable admin1_backup because admin1 remains active
    dis_backup = client.patch(f"/api/v1/users/{admin2_id}", headers=admin1_hdrs, json={"is_active": False})
    assert dis_backup.status_code == 200 and dis_backup.json()["is_active"] is False

    # Re-enable backup admin, then backup admin CAN demote admin1 (since backup remains active)
    assert client.patch(f"/api/v1/users/{admin2_id}", headers=admin1_hdrs, json={"is_active": True}).status_code == 200
    backup_hdrs = _login(client, ids["org1_id"], "admin1_backup", "BackupPass1!")
    demote_a1 = client.patch(f"/api/v1/users/{ids['admin1_id']}", headers=backup_hdrs, json={"role_key": "viewer"})
    assert demote_a1.status_code == 200 and demote_a1.json()["role_key"] == "viewer"

    # Now backup admin is the LAST active admin -> cannot disable or demote self (409)
    assert client.patch(f"/api/v1/users/{admin2_id}", headers=backup_hdrs, json={"is_active": False}).status_code == 409
    assert client.patch(f"/api/v1/users/{admin2_id}", headers=backup_hdrs, json={"role_key": "auditor"}).status_code == 409


def test_portal_disables_self_disable_button(api_ctx):
    client = api_ctx["client"]
    js = client.get("/portal/app.js").text
    assert "toggleBtn.disabled = !!isSelf;" in js
