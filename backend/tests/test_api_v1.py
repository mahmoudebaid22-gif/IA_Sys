from backend.tests.conftest import complete_required_signatures


def _login(client, org_id: int, username: str, password: str) -> dict[str, str]:
    resp = client.post(
        "/api/v1/auth/login",
        json={"organization_id": org_id, "username": username, "password": password},
    )
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_health_live_and_ready_endpoints(api_ctx):
    client = api_ctx["client"]
    live = client.get("/health/live")
    ready = client.get("/health/ready")
    assert live.status_code == 200 and live.json() == {"status": "ok"}
    assert ready.status_code == 200 and ready.json() == {"status": "ready"}


def test_me_requires_auth_and_never_leaks_password_hash(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]

    unauth = client.get("/api/v1/me")
    assert unauth.status_code == 401

    headers = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    me = client.get("/api/v1/me", headers=headers)
    assert me.status_code == 200
    body = me.json()
    assert body["username"] == "admin1"
    assert "password_hash" not in body
    assert "password" not in body


def test_fail_closed_empty_scope_user_sees_zero_resources(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]

    headers = _login(client, ids["org1_id"], "empty_scope", "EmptyPass1!")
    assert client.get("/api/v1/factories", headers=headers).json() == []
    assert client.get("/api/v1/departments", headers=headers).json() == []
    assert client.get("/api/v1/audit-plans", headers=headers).json() == []
    assert client.get("/api/v1/audits", headers=headers).json() == []


def test_rbac_scope_and_cross_org_idor_protection(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]

    admin1_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    auditee1_hdrs = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")
    admin2_hdrs = _login(client, ids["org2_id"], "admin2", "AdminPass2!")

    # Admin1 creates plan & audit in Org1 Factory1 Dept1 and Factory2 Dept2
    plan_resp = client.post(
        "/api/v1/audit-plans",
        headers=admin1_hdrs,
        json={"factory_id": ids["f1_id"], "year": 2026, "quarter": "Q3"},
    )
    assert plan_resp.status_code == 201
    plan_id = plan_resp.json()["id"]

    # Auditee cannot approve plan (RBAC)
    assert client.post(f"/api/v1/audit-plans/{plan_id}/approve", headers=auditee1_hdrs).status_code == 403
    # Org2 admin cannot approve Org1 plan (Cross-Org IDOR)
    assert client.post(f"/api/v1/audit-plans/{plan_id}/approve", headers=admin2_hdrs).status_code == 403
    # Org1 admin approves plan
    app_resp = client.post(f"/api/v1/audit-plans/{plan_id}/approve", headers=admin1_hdrs)
    assert app_resp.status_code == 200 and app_resp.json()["status"] == "APPROVED"

    a1 = client.post(
        "/api/v1/audits",
        headers=admin1_hdrs,
        json={"factory_id": ids["f1_id"], "department_id": ids["d1_id"], "plan_id": plan_id, "audit_number": "IA-01"},
    ).json()
    a2 = client.post(
        "/api/v1/audits",
        headers=admin1_hdrs,
        json={"factory_id": ids["f2_id"], "department_id": ids["d2_id"], "audit_number": "IA-02"},
    ).json()

    # Auditee1 scoped to F1/D1 can see a1, NOT a2
    assert client.get(f"/api/v1/audits/{a1['id']}", headers=auditee1_hdrs).status_code == 200
    assert client.get(f"/api/v1/audits/{a2['id']}", headers=auditee1_hdrs).status_code == 403
    visible_ids = [item["id"] for item in client.get("/api/v1/audits", headers=auditee1_hdrs).json()]
    assert visible_ids == [a1["id"]]

    # Org2 admin cannot access Org1 audit (IDOR blocked)
    assert client.get(f"/api/v1/audits/{a1['id']}", headers=admin2_hdrs).status_code == 403

    # Audit events restricted to audit_log.view (admin only)
    assert client.get("/api/v1/audit-events", headers=auditee1_hdrs).status_code == 403
    events_resp = client.get("/api/v1/audit-events", headers=admin1_hdrs)
    assert events_resp.status_code == 200 and len(events_resp.json()) >= 3


def test_audit_optimistic_locking_signature_identity_and_close_lifecycle(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]

    admin1_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    auditee1_hdrs = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")

    audit = client.post(
        "/api/v1/audits",
        headers=admin1_hdrs,
        json={"factory_id": ids["f1_id"], "department_id": ids["d1_id"], "audit_number": "IA-99"},
    ).json()
    aid = audit["id"]

    # Optimistic locking: valid update increments version 1 -> 2
    upd1 = client.put(
        f"/api/v1/audits/{aid}/draft",
        headers=admin1_hdrs,
        json={"summary_notes": "First draft", "expected_version": 1},
    )
    assert upd1.status_code == 200 and upd1.json()["version"] == 2

    # Stale version 1 is rejected with 409 Conflict
    stale = client.put(
        f"/api/v1/audits/{aid}/draft",
        headers=admin1_hdrs,
        json={"summary_notes": "Stale overwrite", "expected_version": 1},
    )
    assert stale.status_code == 409

    # Cannot close without any signature
    assert client.post(f"/api/v1/audits/{aid}/close", headers=admin1_hdrs).status_code == 422

    # Signature derives signer_user_id strictly from authenticated session
    sig = client.post(
        f"/api/v1/audits/{aid}/signatures",
        headers=auditee1_hdrs,
        json={"form_code": "IMP-IA-F04", "role_key": "auditee"},
    )
    assert sig.status_code == 201
    assert sig.json()["signer_user_id"] == ids["auditee1_id"]
    assert len(sig.json()["payload_hash"]) == 64

    # Close succeeds after all required signatures
    complete_required_signatures(client, ids["org1_id"], aid, admin1_hdrs, auditee1_hdrs)
    closed = client.post(f"/api/v1/audits/{aid}/close", headers=admin1_hdrs)
    assert closed.status_code == 200 and closed.json()["status"] == "CLOSED"

    # Closed audit is frozen against edits and new signatures
    assert (
        client.put(
            f"/api/v1/audits/{aid}/draft",
            headers=admin1_hdrs,
            json={"summary_notes": "Post close edit", "expected_version": closed.json()["version"]},
        ).status_code
        == 409
    )
    assert (
        client.post(
            "/api/v1/users",
            headers=admin1_hdrs,
            json={
                "username": "qm_api1",
                "display_name": "QA Manager 1",
                "email": "qm1@example.local",
                "role_key": "quality_manager",
                "scope_mode": "all",
                "password": "QmPassword1!",
                "scopes": [],
            },
        ).status_code
        == 201
    )
    qm1_hdrs = _login(client, ids["org1_id"], "qm_api1", "QmPassword1!")
    assert (
        client.post(
            f"/api/v1/audits/{aid}/signatures",
            headers=qm1_hdrs,
            json={"form_code": "IMP-IA-F04", "role_key": "qa_manager"},
        ).status_code
        == 409
    )

    # CAPA creation + RBAC on closing CAPA (auditee cannot close without capa.verify)
    capa = client.post(
        "/api/v1/capa-actions",
        headers=admin1_hdrs,
        json={"audit_id": aid, "action_number": "CAPA-01", "description": "Calibration label missing"},
    ).json()
    assert (
        client.patch(
            f"/api/v1/capa-actions/{capa['id']}",
            headers=auditee1_hdrs,
            json={"root_cause": "Missed schedule", "status": "CLOSED"},
        ).status_code
        == 403
    )
    ver_capa = client.post(
        f"/api/v1/capa-actions/{capa['id']}/verify",
        headers=admin1_hdrs,
        json={"voe_status": "EFFECTIVE", "voe_notes": "Calibration verified on floor"},
    )
    assert ver_capa.status_code == 200 and ver_capa.json()["voe_status"] == "EFFECTIVE"
    upd_capa = client.patch(
        f"/api/v1/capa-actions/{capa['id']}",
        headers=admin1_hdrs,
        json={"root_cause": "Missed schedule", "corrective_action": "Calibrated", "status": "CLOSED"},
    )
    assert upd_capa.status_code == 200 and upd_capa.json()["status"] == "CLOSED"
