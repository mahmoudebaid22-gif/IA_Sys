"""Tests for Task 2: REQUIRED_SIGNATURES matrix enforcement on close and GET /audits/{id}/signature-status."""

from backend.app.core.security import hash_secret
from backend.app.models.entities import Audit, User, UserScopeAssignment


def _login(client, org_id: int, username: str, password: str) -> dict[str, str]:
    r = client.post(
        "/api/v1/auth/login",
        json={"organization_id": org_id, "username": username, "password": password},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _create_user(
    session_factory,
    *,
    org_id: int,
    username: str,
    password: str,
    role_key: str,
    scope_mode: str,
    scopes: list[tuple[int | None, int | None]] | None = None,
) -> int:
    db = session_factory()
    try:
        u = User(
            organization_id=org_id,
            username=username,
            display_name=f"Synthetic {username}",
            email=f"{username}@example.local",
            role_key=role_key,
            scope_mode=scope_mode,
            password_hash=hash_secret(password),
        )
        db.add(u)
        db.flush()
        for fac_id, dept_id in (scopes or []):
            db.add(UserScopeAssignment(user_id=u.id, factory_id=fac_id, department_id=dept_id))
        db.commit()
        return u.id
    finally:
        db.close()


def _setup_signers(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    sf = api_ctx["session_factory"]

    _create_user(
        sf,
        org_id=ids["org1_id"],
        username="req_auditor",
        password="AuditorPass1!",
        role_key="auditor",
        scope_mode="all",
    )
    _create_user(
        sf,
        org_id=ids["org1_id"],
        username="req_qm",
        password="QmPassword1!",
        role_key="quality_manager",
        scope_mode="all",
    )
    return {
        "admin": _login(client, ids["org1_id"], "admin1", "AdminPass1!"),
        "auditor": _login(client, ids["org1_id"], "req_auditor", "AuditorPass1!"),
        "auditee": _login(client, ids["org1_id"], "auditee1", "AuditeePass1!"),
        "qm": _login(client, ids["org1_id"], "req_qm", "QmPassword1!"),
        "admin2": _login(client, ids["org2_id"], "admin2", "AdminPass2!"),
    }


def _create_audit(client, admin_hdrs, ids, number: str) -> int:
    r = client.post(
        "/api/v1/audits",
        headers=admin_hdrs,
        json={"factory_id": ids["f1_id"], "department_id": ids["d1_id"], "audit_number": number},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_close_with_partial_signatures_returns_422_listing_missing_slots(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    hdrs = _setup_signers(api_ctx)

    aid = _create_audit(client, hdrs["admin"], ids, "IA-REQ-PARTIAL-1")

    # 0 signatures -> 422 listing all 3 missing slots
    r0 = client.post(f"/api/v1/audits/{aid}/close", headers=hdrs["admin"])
    assert r0.status_code == 422, r0.text
    detail0 = r0.json()["detail"]
    assert "IMP-IA-F04:auditor" in detail0
    assert "IMP-IA-F04:auditee" in detail0
    assert "IMP-IA-F04:qa_manager" in detail0

    # Sign only auditor and auditee on IMP-IA-F04 -> missing qa_manager
    assert (
        client.post(
            f"/api/v1/audits/{aid}/signatures",
            headers=hdrs["auditor"],
            json={"form_code": "IMP-IA-F04", "role_key": "auditor"},
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/audits/{aid}/signatures",
            headers=hdrs["auditee"],
            json={"form_code": "IMP-IA-F04", "role_key": "auditee"},
        ).status_code
        == 201
    )

    r1 = client.post(f"/api/v1/audits/{aid}/close", headers=hdrs["admin"])
    assert r1.status_code == 422, r1.text
    detail1 = r1.json()["detail"]
    assert "IMP-IA-F04:qa_manager" in detail1
    assert "IMP-IA-F04:auditor" not in detail1
    assert "IMP-IA-F04:auditee" not in detail1


def test_close_succeeds_when_all_required_slots_signed_by_distinct_eligible_users(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    hdrs = _setup_signers(api_ctx)

    aid = _create_audit(client, hdrs["admin"], ids, "IA-REQ-COMPLETE-1")

    for role_key, user_hdrs in (
        ("auditor", hdrs["auditor"]),
        ("auditee", hdrs["auditee"]),
        ("qa_manager", hdrs["qm"]),
    ):
        r = client.post(
            f"/api/v1/audits/{aid}/signatures",
            headers=user_hdrs,
            json={"form_code": "IMP-IA-F04", "role_key": role_key},
        )
        assert r.status_code == 201, r.text

    closed = client.post(f"/api/v1/audits/{aid}/close", headers=hdrs["admin"])
    assert closed.status_code == 200, closed.text
    assert closed.json()["status"] == "CLOSED"


def test_hash_mismatch_on_any_slot_still_returns_409(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    sf = api_ctx["session_factory"]
    hdrs = _setup_signers(api_ctx)

    aid = _create_audit(client, hdrs["admin"], ids, "IA-REQ-TAMPER-1")

    for role_key, user_hdrs in (
        ("auditor", hdrs["auditor"]),
        ("auditee", hdrs["auditee"]),
        ("qa_manager", hdrs["qm"]),
    ):
        assert (
            client.post(
                f"/api/v1/audits/{aid}/signatures",
                headers=user_hdrs,
                json={"form_code": "IMP-IA-F04", "role_key": role_key},
            ).status_code
            == 201
        )

    # Tamper out-of-band in DB after all required signatures are collected
    db = sf()
    try:
        audit = db.get(Audit, aid)
        audit.summary_notes = "Tampered after all signatures"
        db.commit()
    finally:
        db.close()

    res = client.post(f"/api/v1/audits/{aid}/close", headers=hdrs["admin"])
    assert res.status_code == 409, res.text
    assert "integrity mismatch" in res.json()["detail"].lower()


def test_signature_status_endpoint_reflects_matrix_and_enforces_scope(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    hdrs = _setup_signers(api_ctx)

    aid = _create_audit(client, hdrs["admin"], ids, "IA-REQ-STATUS-1")

    # Cross-org user is denied (403)
    assert client.get(f"/api/v1/audits/{aid}/signature-status", headers=hdrs["admin2"]).status_code == 403

    # Initially: 3 required, 0 signed, 3 missing
    s0 = client.get(f"/api/v1/audits/{aid}/signature-status", headers=hdrs["auditee"])
    assert s0.status_code == 200, s0.text
    body0 = s0.json()
    assert body0["audit_id"] == aid
    assert body0["is_complete"] is False
    assert {(x["form_code"], x["role_key"]) for x in body0["required"]} == {
        ("IMP-IA-F04", "auditor"),
        ("IMP-IA-F04", "auditee"),
        ("IMP-IA-F04", "qa_manager"),
    }
    assert body0["signed"] == []
    assert len(body0["missing"]) == 3

    # Sign auditor slot -> 1 signed, 2 missing
    assert (
        client.post(
            f"/api/v1/audits/{aid}/signatures",
            headers=hdrs["auditor"],
            json={"form_code": "IMP-IA-F04", "role_key": "auditor"},
        ).status_code
        == 201
    )
    s1 = client.get(f"/api/v1/audits/{aid}/signature-status", headers=hdrs["admin"]).json()
    assert s1["is_complete"] is False
    assert {(x["form_code"], x["role_key"]) for x in s1["signed"]} == {("IMP-IA-F04", "auditor")}
    assert {(x["form_code"], x["role_key"]) for x in s1["missing"]} == {
        ("IMP-IA-F04", "auditee"),
        ("IMP-IA-F04", "qa_manager"),
    }

    # Sign remaining 2 slots -> complete
    assert (
        client.post(
            f"/api/v1/audits/{aid}/signatures",
            headers=hdrs["auditee"],
            json={"form_code": "IMP-IA-F04", "role_key": "auditee"},
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/audits/{aid}/signatures",
            headers=hdrs["qm"],
            json={"form_code": "IMP-IA-F04", "role_key": "qa_manager"},
        ).status_code
        == 201
    )
    s2 = client.get(f"/api/v1/audits/{aid}/signature-status", headers=hdrs["admin"]).json()
    assert s2["is_complete"] is True
    assert s2["missing"] == []
    assert len(s2["signed"]) == 3
