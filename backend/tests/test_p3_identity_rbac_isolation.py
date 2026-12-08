from datetime import datetime, timedelta, timezone

import jwt

from backend.app.core.config import get_settings
from backend.app.core.permissions import scope_allows
from backend.app.models.entities import Department


def _login(client, org_id: int, username: str, password: str) -> dict[str, str]:
    resp = client.post(
        "/api/v1/auth/login",
        json={"organization_id": org_id, "username": username, "password": password},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_jwt_strict_issuer_audience_expiry_and_jti_validation(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    settings = get_settings()
    now = datetime.now(timezone.utc)

    bad_tokens = [
        # Wrong issuer
        jwt.encode(
            {
                "iss": "wrong-issuer",
                "aud": settings.jwt_audience,
                "sub": str(ids["admin1_id"]),
                "org_id": ids["org1_id"],
                "jti": "j1",
                "iat": int(now.timestamp()),
                "exp": int((now + timedelta(minutes=10)).timestamp()),
            },
            settings.jwt_secret,
            algorithm=settings.jwt_algorithm,
        ),
        # Wrong audience
        jwt.encode(
            {
                "iss": settings.jwt_issuer,
                "aud": "wrong-audience",
                "sub": str(ids["admin1_id"]),
                "org_id": ids["org1_id"],
                "jti": "j2",
                "iat": int(now.timestamp()),
                "exp": int((now + timedelta(minutes=10)).timestamp()),
            },
            settings.jwt_secret,
            algorithm=settings.jwt_algorithm,
        ),
        # Expired token
        jwt.encode(
            {
                "iss": settings.jwt_issuer,
                "aud": settings.jwt_audience,
                "sub": str(ids["admin1_id"]),
                "org_id": ids["org1_id"],
                "jti": "j3",
                "iat": int((now - timedelta(minutes=20)).timestamp()),
                "exp": int((now - timedelta(minutes=5)).timestamp()),
            },
            settings.jwt_secret,
            algorithm=settings.jwt_algorithm,
        ),
        # Missing jti
        jwt.encode(
            {
                "iss": settings.jwt_issuer,
                "aud": settings.jwt_audience,
                "sub": str(ids["admin1_id"]),
                "org_id": ids["org1_id"],
                "iat": int(now.timestamp()),
                "exp": int((now + timedelta(minutes=10)).timestamp()),
            },
            settings.jwt_secret,
            algorithm=settings.jwt_algorithm,
        ),
    ]

    for tok in bad_tokens:
        r = client.get("/api/v1/me", headers={"Authorization": f"Bearer {tok}"})
        assert r.status_code == 401


def test_local_password_login_blocked_in_production_with_oidc(api_ctx, monkeypatch):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("JWT_SECRET", "synthetic-prod-secret-for-test-only-0123456789abcdef")
    monkeypatch.setenv("OIDC_ISSUER_URL", "https://idp.example.local/realms/qms")
    monkeypatch.delenv("ALLOW_LOCAL_AUTH", raising=False)

    r = client.post(
        "/api/v1/auth/login",
        json={"organization_id": ids["org1_id"], "username": "admin1", "password": "AdminPass1!"},
    )
    assert r.status_code == 403


def test_exact_pair_scope_prevents_cross_product_and_incomplete_factory_dept_leak(api_ctx):
    # Unit-level proof: assigned (F1, D1) & (F2, D2) must NOT allow (F1, D2) or (F2, D1)
    pairs = [(1, 10), (2, 20)]
    assert scope_allows(
        user_org_id=1,
        scope_mode="factory_dept",
        allowed_factory_ids=[1, 2],
        allowed_department_ids=[10, 20],
        allowed_scope_pairs=pairs,
        target_org_id=1,
        target_factory_id=1,
        target_department_id=10,
    )
    assert not scope_allows(
        user_org_id=1,
        scope_mode="factory_dept",
        allowed_factory_ids=[1, 2],
        allowed_department_ids=[10, 20],
        allowed_scope_pairs=pairs,
        target_org_id=1,
        target_factory_id=1,
        target_department_id=20,
    )
    # Incomplete factory_dept (factory set, department missing) fails closed even for factory-level queries
    assert not scope_allows(
        user_org_id=1,
        scope_mode="factory_dept",
        allowed_factory_ids=[1],
        allowed_department_ids=[],
        allowed_scope_pairs=[(1, None)],
        target_org_id=1,
        target_factory_id=1,
        target_department_id=None,
    )

    # End-to-end API proof: factory_dept user cannot list/download factory-wide files (department_id=None)
    # or upload to out-of-scope resources
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    admin1_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    auditee1_hdrs = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")

    # Admin uploads a factory-wide file (department_id=None) via auditor certificate endpoint
    png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
    aud_resp = client.post(
        "/api/v1/auditors",
        headers=admin1_hdrs,
        json={"factory_id": ids["f1_id"], "full_name": "Synthetic Scope Auditor"},
    )
    assert aud_resp.status_code == 201, aud_resp.text
    aud_id = aud_resp.json()["id"]
    cert_resp = client.post(
        f"/api/v1/auditors/{aud_id}/certificates",
        headers=admin1_hdrs,
        data={"cert_title": "ISO 19011", "issuer": "Synthetic Body"},
        files={"file": ("policy.png", png_bytes, "image/png")},
    )
    assert cert_resp.status_code == 201, cert_resp.text
    factory_file_id = cert_resp.json()["stored_file_id"]
    assert factory_file_id is not None

    # Department-scoped auditee1 cannot list or download factory-wide files (department_id=None)
    assert all(f["id"] != factory_file_id for f in client.get("/api/v1/files", headers=auditee1_hdrs).json())
    assert client.get(f"/api/v1/files/{factory_file_id}/download", headers=auditee1_hdrs).status_code == 403

    # Department-scoped auditee1 cannot upload to an audit in another factory/dept
    f2_audit = client.post(
        "/api/v1/audits",
        headers=admin1_hdrs,
        json={"factory_id": ids["f2_id"], "department_id": ids["d2_id"], "audit_number": "IA-SCOPE-F2"},
    )
    assert f2_audit.status_code == 201, f2_audit.text
    up_auditee = client.post(
        "/api/v1/files/upload",
        headers=auditee1_hdrs,
        data={"factory_id": str(ids["f2_id"]), "department_id": str(ids["d2_id"]), "entity_type": "audit", "entity_id": str(f2_audit.json()["id"])},
        files={"file": ("policy2.png", png_bytes, "image/png")},
    )
    assert up_auditee.status_code == 403


def test_user_manage_rbac_immediate_revocation_and_viewer_export_denial(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    admin1_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    auditee1_hdrs = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")
    admin2_hdrs = _login(client, ids["org2_id"], "admin2", "AdminPass2!")

    # Non-admin cannot access /api/v1/users
    assert client.get("/api/v1/users", headers=auditee1_hdrs).status_code == 403

    # Admin1 creates a scoped viewer in F1/D1
    created = client.post(
        "/api/v1/users",
        headers=admin1_hdrs,
        json={
            "username": "viewer1",
            "display_name": "Scoped Viewer",
            "email": "viewer1@example.local",
            "role_key": "viewer",
            "scope_mode": "factory_dept",
            "password": "ViewerPass1!",
            "scopes": [{"factory_id": ids["f1_id"], "department_id": ids["d1_id"]}],
        },
    )
    assert created.status_code == 201, created.text
    viewer_id = created.json()["id"]
    assert "password_hash" not in created.json()

    # Cross-org admin2 cannot see or modify Org1 users, nor assign Org1 factories
    org2_users = client.get("/api/v1/users", headers=admin2_hdrs).json()
    assert all(u["organization_id"] == ids["org2_id"] for u in org2_users)
    assert client.patch(f"/api/v1/users/{viewer_id}", headers=admin2_hdrs, json={"is_active": False}).status_code == 403
    assert (
        client.post(
            "/api/v1/users",
            headers=admin2_hdrs,
            json={
                "username": "cross_org_probe",
                "display_name": "Probe",
                "role_key": "viewer",
                "scope_mode": "factories",
                "password": "ProbePass1!",
                "scopes": [{"factory_id": ids["f1_id"]}],
            },
        ).status_code
        == 403
    )

    # Viewer can read scoped KPIs & audits, but is DENIED data.export (CSV) and write endpoints
    viewer_hdrs = _login(client, ids["org1_id"], "viewer1", "ViewerPass1!")
    assert client.get("/api/v1/reports/kpis", headers=viewer_hdrs).status_code == 200
    assert client.get("/api/v1/reports/audits-export.csv", headers=viewer_hdrs).status_code == 403
    assert client.get("/api/v1/audit-events", headers=viewer_hdrs).status_code == 403

    # Admin1 shrinks viewer1 scope to empty -> immediate fail-closed on next request with SAME token
    shrunk = client.patch(f"/api/v1/users/{viewer_id}", headers=admin1_hdrs, json={"scopes": []})
    assert shrunk.status_code == 200
    assert client.get("/api/v1/factories", headers=viewer_hdrs).json() == []

    # Admin1 deactivates viewer1 -> immediate 401 on next request with SAME token
    deact = client.patch(f"/api/v1/users/{viewer_id}", headers=admin1_hdrs, json={"is_active": False})
    assert deact.status_code == 200
    assert client.get("/api/v1/me", headers=viewer_hdrs).status_code == 401


def test_cross_org_and_cross_factory_plan_id_idor_rejected_on_audit_create(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    admin1_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    admin2_hdrs = _login(client, ids["org2_id"], "admin2", "AdminPass2!")

    plan_org2 = client.post(
        "/api/v1/audit-plans",
        headers=admin2_hdrs,
        json={"factory_id": ids["f_org2_id"], "year": 2026, "quarter": "Q2"},
    ).json()
    plan_f2 = client.post(
        "/api/v1/audit-plans",
        headers=admin1_hdrs,
        json={"factory_id": ids["f2_id"], "year": 2026, "quarter": "Q2"},
    ).json()

    # Org1 admin cannot link an Org1/F1 audit to an Org2 plan
    r1 = client.post(
        "/api/v1/audits",
        headers=admin1_hdrs,
        json={
            "factory_id": ids["f1_id"],
            "department_id": ids["d1_id"],
            "plan_id": plan_org2["id"],
            "audit_number": "IA-IDOR-1",
        },
    )
    assert r1.status_code == 403

    # Org1 admin cannot link an Org1/F1 audit to an F2 plan
    r2 = client.post(
        "/api/v1/audits",
        headers=admin1_hdrs,
        json={
            "factory_id": ids["f1_id"],
            "department_id": ids["d1_id"],
            "plan_id": plan_f2["id"],
            "audit_number": "IA-IDOR-2",
        },
    )
    assert r2.status_code == 403
