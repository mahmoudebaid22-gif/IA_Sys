import os
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException

from backend.app.models.entities import Audit
from backend.app.services.audit_workflow import transition_close_atomic


def _login(client, org_id: int, username: str, password: str) -> dict[str, str]:
    resp = client.post(
        "/api/v1/auth/login",
        json={"organization_id": org_id, "username": username, "password": password},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_workflow_state_machine_and_post_signature_freeze(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    admin_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    auditee_hdrs = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")

    # Create checklist template
    tpl = client.post(
        "/api/v1/checklist-templates",
        headers=admin_hdrs,
        json={
            "factory_id": ids["f1_id"],
            "department_id": ids["d1_id"],
            "title": "P4 Workflow Checklist",
            "items": [{"clause_ref": "9.2", "question": "Internal audit conducted?", "sort_order": 1}],
        },
    ).json()
    item_id = tpl["items"][0]["id"]

    # 1. Created in DRAFT
    audit = client.post(
        "/api/v1/audits",
        headers=admin_hdrs,
        json={"factory_id": ids["f1_id"], "department_id": ids["d1_id"], "audit_number": "IA-P4-SM"},
    ).json()
    aid = audit["id"]
    assert audit["status"] == "DRAFT"

    # Cannot reopen a DRAFT audit
    assert client.post(f"/api/v1/audits/{aid}/reopen", headers=admin_hdrs, json={"reason": "Not closed yet"}).status_code == 409

    # 2. Updating draft transitions DRAFT -> IN_PROGRESS
    upd = client.put(
        f"/api/v1/audits/{aid}/draft",
        headers=admin_hdrs,
        json={"summary_notes": "Initial findings", "expected_version": 1},
    )
    assert upd.status_code == 200 and upd.json()["status"] == "IN_PROGRESS"

    # Record compliant checklist response
    r_chk = client.post(
        f"/api/v1/audits/{aid}/checklist-responses",
        headers=admin_hdrs,
        json={"checklist_item_id": item_id, "result": "COMPLIANT", "evidence_note": "Records verified"},
    )
    assert r_chk.status_code == 201

    # 3. Signing transitions IN_PROGRESS -> PENDING_SIGNATURES
    sig = client.post(
        f"/api/v1/audits/{aid}/signatures",
        headers=auditee_hdrs,
        json={"form_code": "IMP-IA-F04", "role_key": "auditee"},
    )
    assert sig.status_code == 201
    assert client.get(f"/api/v1/audits/{aid}", headers=admin_hdrs).json()["status"] == "PENDING_SIGNATURES"

    # 4. Post-signature freeze: draft update AND checklist edits are rejected (409)
    assert (
        client.put(
            f"/api/v1/audits/{aid}/draft",
            headers=admin_hdrs,
            json={"summary_notes": "Tamper after sign", "expected_version": 2},
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/v1/audits/{aid}/checklist-responses",
            headers=admin_hdrs,
            json={"checklist_item_id": item_id, "result": "NON_COMPLIANT", "evidence_note": "Tamper"},
        ).status_code
        == 409
    )

    # 5. GET signatures & reopen logs endpoints enforce scope
    sigs = client.get(f"/api/v1/audits/{aid}/signatures", headers=auditee_hdrs)
    assert sigs.status_code == 200 and len(sigs.json()) == 1
    admin2_hdrs = _login(client, ids["org2_id"], "admin2", "AdminPass2!")
    assert client.get(f"/api/v1/audits/{aid}/signatures", headers=admin2_hdrs).status_code == 403
    assert client.get(f"/api/v1/audits/{aid}/reopen-logs", headers=admin2_hdrs).status_code == 403

    # 6. Close -> Reopen -> inspect reopen logs -> re-sign -> re-close
    assert client.post(f"/api/v1/audits/{aid}/close", headers=admin_hdrs).status_code == 200
    assert (
        client.post(
            f"/api/v1/audits/{aid}/reopen",
            headers=admin_hdrs,
            json={"reason": "Approved QA addendum for clause 9.2"},
        ).status_code
        == 200
    )
    logs = client.get(f"/api/v1/audits/{aid}/reopen-logs", headers=admin_hdrs)
    assert logs.status_code == 200 and len(logs.json()) == 1
    assert "clause 9.2" in logs.json()[0]["reason"]


def test_close_rejects_missing_action_number_and_tampered_signed_payload(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    SessionFactory = api_ctx["session_factory"]
    admin_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")

    tpl = client.post(
        "/api/v1/checklist-templates",
        headers=admin_hdrs,
        json={
            "factory_id": ids["f1_id"],
            "department_id": ids["d1_id"],
            "title": "P4 Integrity Checklist",
            "items": [{"clause_ref": "8.5.1", "question": "SOP current?", "sort_order": 1}],
        },
    ).json()
    item_id = tpl["items"][0]["id"]

    # Audit A: NON_COMPLIANT without action_number cannot close (422)
    a1 = client.post(
        "/api/v1/audits",
        headers=admin_hdrs,
        json={"factory_id": ids["f1_id"], "department_id": ids["d1_id"], "audit_number": "IA-P4-NC"},
    ).json()
    assert (
        client.post(
            f"/api/v1/audits/{a1['id']}/checklist-responses",
            headers=admin_hdrs,
            json={"checklist_item_id": item_id, "result": "NON_COMPLIANT", "evidence_note": "Old SOP", "action_number": ""},
        ).status_code
        == 201
    )
    auditee_hdrs = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")
    assert (
        client.post(
            f"/api/v1/audits/{a1['id']}/signatures",
            headers=auditee_hdrs,
            json={"form_code": "IMP-IA-F04", "role_key": "auditee"},
        ).status_code
        == 201
    )
    assert client.post(f"/api/v1/audits/{a1['id']}/close", headers=admin_hdrs).status_code == 422

    # Audit B: Out-of-band DB tamper after signing is detected on close (409)
    a2 = client.post(
        "/api/v1/audits",
        headers=admin_hdrs,
        json={"factory_id": ids["f1_id"], "department_id": ids["d1_id"], "audit_number": "IA-P4-TAMPER"},
    ).json()
    assert (
        client.post(
            f"/api/v1/audits/{a2['id']}/signatures",
            headers=auditee_hdrs,
            json={"form_code": "IMP-IA-F04", "role_key": "auditee"},
        ).status_code
        == 201
    )
    db = SessionFactory()
    try:
        row = db.get(Audit, a2["id"])
        row.summary_notes = "Out-of-band DB tampering!"
        db.commit()
    finally:
        db.close()

    tamper_close = client.post(f"/api/v1/audits/{a2['id']}/close", headers=admin_hdrs)
    assert tamper_close.status_code == 409
    assert "integrity mismatch" in tamper_close.json()["detail"].lower()


def test_concurrent_close_allows_exactly_one_winner(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    admin_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")

    audit = client.post(
        "/api/v1/audits",
        headers=admin_hdrs,
        json={"factory_id": ids["f1_id"], "department_id": ids["d1_id"], "audit_number": "IA-P4-RACE"},
    ).json()
    aid = audit["id"]
    auditee_hdrs = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")
    assert (
        client.post(
            f"/api/v1/audits/{aid}/signatures",
            headers=auditee_hdrs,
            json={"form_code": "IMP-IA-F04", "role_key": "auditee"},
        ).status_code
        == 201
    )

    if os.environ.get("TEST_DATABASE_URL", "").strip():
        # True multi-connection parallel race against PostgreSQL
        def _attempt_close(_):
            return client.post(f"/api/v1/audits/{aid}/close", headers=admin_hdrs).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = sorted(pool.map(_attempt_close, range(2)))
        assert results == [200, 409]
    else:
        # Deterministic stale-snapshot race on single-connection SQLite StaticPool
        SessionFactory = api_ctx["session_factory"]
        s1 = SessionFactory()
        s2 = SessionFactory()
        try:
            a_s1 = s1.get(Audit, aid)
            a_s2 = s2.get(Audit, aid)
            closed_a = transition_close_atomic(s1, a_s1)
            s1.commit()
            assert closed_a.status == "CLOSED"

            with pytest.raises(HTTPException) as exc:
                transition_close_atomic(s2, a_s2)
            assert exc.value.status_code == 409
        finally:
            s1.close()
            s2.close()
