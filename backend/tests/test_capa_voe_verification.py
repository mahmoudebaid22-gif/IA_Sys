"""Tests for Task 5 (Option A): explicit CAPA VoE verification, no auto-EFFECTIVE on close, RBAC & audit trail."""

from sqlalchemy import select

from backend.app.models.entities import AuditEvent, CapaAction


def _login(client, org_id: int, username: str, password: str) -> dict[str, str]:
    r = client.post(
        "/api/v1/auth/login",
        json={"organization_id": org_id, "username": username, "password": password},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _create_capa_ready_for_voe(client, admin_hdrs: dict[str, str], factory_id: int, department_id: int, code: str) -> int:
    audit = client.post(
        "/api/v1/audits",
        headers=admin_hdrs,
        json={"factory_id": factory_id, "department_id": department_id, "audit_number": f"IA-{code}"},
    )
    assert audit.status_code == 201, audit.text
    aid = audit.json()["id"]

    capa = client.post(
        "/api/v1/capa-actions",
        headers=admin_hdrs,
        json={"audit_id": aid, "action_number": f"CAPA-{code}", "description": "Synthetic NC"},
    )
    assert capa.status_code == 201, capa.text
    cid = capa.json()["id"]

    upd = client.patch(
        f"/api/v1/capa-actions/{cid}",
        headers=admin_hdrs,
        json={"root_cause": "Missing checklist step", "corrective_action": "Updated SOP and trained staff"},
    )
    assert upd.status_code == 200, upd.text
    return cid


def test_closing_capa_with_pending_voe_rejected_and_never_mutates_voe_status(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    sf = api_ctx["session_factory"]
    admin_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")

    cid = _create_capa_ready_for_voe(client, admin_hdrs, ids["f1_id"], ids["d1_id"], "VOE-PEND")

    r = client.patch(f"/api/v1/capa-actions/{cid}", headers=admin_hdrs, json={"status": "CLOSED"})
    assert r.status_code == 422, r.text

    db = sf()
    try:
        rec = db.get(CapaAction, cid)
        assert rec.status == "OPEN"
        assert rec.voe_status == "PENDING"
        assert rec.voe_verified_by_user_id is None
        assert rec.voe_verified_at is None
        assert rec.closed_at is None
    finally:
        db.close()


def test_patch_cannot_set_voe_status_directly_without_verify_endpoint(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    sf = api_ctx["session_factory"]
    admin_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")

    cid = _create_capa_ready_for_voe(client, admin_hdrs, ids["f1_id"], ids["d1_id"], "VOE-PATCH")

    r = client.patch(
        f"/api/v1/capa-actions/{cid}",
        headers=admin_hdrs,
        json={"voe_status": "EFFECTIVE", "voe_notes": "Attempted bypass via PATCH"},
    )
    assert r.status_code == 422, r.text

    db = sf()
    try:
        rec = db.get(CapaAction, cid)
        assert rec.voe_status == "PENDING"
        assert rec.voe_verified_by_user_id is None
        assert rec.voe_verified_at is None
    finally:
        db.close()


def test_verify_without_notes_returns_422(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    sf = api_ctx["session_factory"]
    admin_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")

    cid = _create_capa_ready_for_voe(client, admin_hdrs, ids["f1_id"], ids["d1_id"], "VOE-NONOTES")

    for bad_notes in ("", "   "):
        r = client.post(
            f"/api/v1/capa-actions/{cid}/verify",
            headers=admin_hdrs,
            json={"voe_status": "EFFECTIVE", "voe_notes": bad_notes},
        )
        assert r.status_code == 422, (bad_notes, r.status_code, r.text)

    db = sf()
    try:
        rec = db.get(CapaAction, cid)
        assert rec.voe_status == "PENDING"
        assert rec.voe_verified_by_user_id is None
    finally:
        db.close()


def test_verify_without_capa_verify_permission_returns_403(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    sf = api_ctx["session_factory"]
    admin_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    auditee_hdrs = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")

    cid = _create_capa_ready_for_voe(client, admin_hdrs, ids["f1_id"], ids["d1_id"], "VOE-RBAC")

    r = client.post(
        f"/api/v1/capa-actions/{cid}/verify",
        headers=auditee_hdrs,
        json={"voe_status": "EFFECTIVE", "voe_notes": "Auditee attempting self-verification"},
    )
    assert r.status_code == 403, r.text

    db = sf()
    try:
        rec = db.get(CapaAction, cid)
        assert rec.voe_status == "PENDING"
        assert rec.voe_verified_by_user_id is None
    finally:
        db.close()


def test_not_effective_verification_blocks_closing(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    sf = api_ctx["session_factory"]
    admin_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")

    cid = _create_capa_ready_for_voe(client, admin_hdrs, ids["f1_id"], ids["d1_id"], "VOE-NOTEFF")

    ver = client.post(
        f"/api/v1/capa-actions/{cid}/verify",
        headers=admin_hdrs,
        json={"voe_status": "NOT_EFFECTIVE", "voe_notes": "Recurrence observed during follow-up inspection"},
    )
    assert ver.status_code == 200, ver.text
    vbody = ver.json()
    assert vbody["voe_status"] == "NOT_EFFECTIVE"
    assert vbody["voe_verified_by_user_id"] == ids["admin1_id"]
    assert vbody["voe_verified_at"] is not None

    close_r = client.patch(f"/api/v1/capa-actions/{cid}", headers=admin_hdrs, json={"status": "CLOSED"})
    assert close_r.status_code in (409, 422), close_r.text

    db = sf()
    try:
        rec = db.get(CapaAction, cid)
        assert rec.status == "REOPENED"
        assert rec.voe_status == "NOT_EFFECTIVE"
        assert rec.closed_at is None
    finally:
        db.close()


def test_explicit_effective_verification_allows_close_and_audits_all_transitions(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    sf = api_ctx["session_factory"]
    admin_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")

    cid = _create_capa_ready_for_voe(client, admin_hdrs, ids["f1_id"], ids["d1_id"], "VOE-OK")

    ver = client.post(
        f"/api/v1/capa-actions/{cid}/verify",
        headers=admin_hdrs,
        json={"voe_status": "EFFECTIVE", "voe_notes": "Verified on shop floor with calibration logs"},
    )
    assert ver.status_code == 200, ver.text
    vbody = ver.json()
    assert vbody["voe_status"] == "EFFECTIVE"
    assert vbody["voe_verified_by_user_id"] == ids["admin1_id"]
    assert vbody["voe_verified_at"] is not None
    assert vbody["voe_notes"] == "Verified on shop floor with calibration logs"
    assert vbody["status"] == "OPEN"

    close_r = client.patch(f"/api/v1/capa-actions/{cid}", headers=admin_hdrs, json={"status": "CLOSED"})
    assert close_r.status_code == 200, close_r.text
    cbody = close_r.json()
    assert cbody["status"] == "CLOSED"
    assert cbody["voe_status"] == "EFFECTIVE"
    assert cbody["closed_at"] is not None

    # Closed CAPA cannot be re-verified (409)
    reverify = client.post(
        f"/api/v1/capa-actions/{cid}/verify",
        headers=admin_hdrs,
        json={"voe_status": "NOT_EFFECTIVE", "voe_notes": "Late edit attempt after CAPA closure"},
    )
    assert reverify.status_code == 409, reverify.text

    db = sf()
    try:
        actions = [
            e.action
            for e in db.execute(
                select(AuditEvent).where(
                    AuditEvent.entity_type == "capa",
                    AuditEvent.entity_id == str(cid),
                )
            )
            .scalars()
            .all()
        ]
        assert "CREATE_CAPA" in actions
        assert "VERIFY_CAPA_VOE" in actions
        assert "UPDATE_CAPA" in actions
    finally:
        db.close()
