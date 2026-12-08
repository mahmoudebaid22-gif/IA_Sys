import pytest

from backend.app.models.entities import StoredFile
from backend.app.services.outbox import build_env_smtp_sender

VALID_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def _login(client, org_id: int, username: str, password: str) -> dict[str, str]:
    resp = client.post(
        "/api/v1/auth/login",
        json={"organization_id": org_id, "username": username, "password": password},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_file_sanitization_count_limit_nosniff_and_checksum_integrity(api_ctx, monkeypatch):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    SessionFactory = api_ctx["session_factory"]
    admin_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")

    monkeypatch.setenv("MAX_FILES_PER_ENTITY", "2")

    audit = client.post(
        "/api/v1/audits",
        headers=admin_hdrs,
        json={"factory_id": ids["f1_id"], "department_id": ids["d1_id"], "audit_number": "IA-P5-FILES"},
    ).json()
    aid = str(audit["id"])

    # 1. Path traversal / quote injection filename is sanitized
    up1 = client.post(
        "/api/v1/files/upload",
        headers=admin_hdrs,
        data={"factory_id": str(ids["f1_id"]), "department_id": str(ids["d1_id"]), "entity_type": "audit", "entity_id": aid},
        files={"file": ('../../evil"\r\n_evidence.png', VALID_PNG, "image/png")},
    )
    assert up1.status_code == 201, up1.text
    f1_id = up1.json()["id"]
    assert ".." not in up1.json()["original_name"]
    assert '"' not in up1.json()["original_name"]

    dl = client.get(f"/api/v1/files/{f1_id}/download", headers=admin_hdrs)
    assert dl.status_code == 200
    assert dl.headers.get("x-content-type-options") == "nosniff"
    assert dl.content == VALID_PNG

    # 2. Second upload succeeds, third exceeds MAX_FILES_PER_ENTITY=2 -> 400
    up2 = client.post(
        "/api/v1/files/upload",
        headers=admin_hdrs,
        data={"factory_id": str(ids["f1_id"]), "department_id": str(ids["d1_id"]), "entity_type": "audit", "entity_id": aid},
        files={"file": ("evidence2.png", VALID_PNG, "image/png")},
    )
    assert up2.status_code == 201

    up3 = client.post(
        "/api/v1/files/upload",
        headers=admin_hdrs,
        data={"factory_id": str(ids["f1_id"]), "department_id": str(ids["d1_id"]), "entity_type": "audit", "entity_id": aid},
        files={"file": ("evidence3.png", VALID_PNG, "image/png")},
    )
    assert up3.status_code == 400
    assert "limit" in up3.json()["detail"].lower()

    # 3. Corrupted checksum detected on download (500 instead of serving tampered bytes)
    db = SessionFactory()
    try:
        rec = db.get(StoredFile, f1_id)
        rec.sha256_checksum = "0" * 64
        db.commit()
    finally:
        db.close()

    corrupt_dl = client.get(f"/api/v1/files/{f1_id}/download", headers=admin_hdrs)
    assert corrupt_dl.status_code == 500


def test_capa_service_lifecycle_history_preservation_and_outbox_visibility(api_ctx, monkeypatch):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    admin1_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    auditee1_hdrs = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")
    admin2_hdrs = _login(client, ids["org2_id"], "admin2", "AdminPass2!")

    # Create template + audit + NON_COMPLIANT response + CAPA
    tpl = client.post(
        "/api/v1/checklist-templates",
        headers=admin1_hdrs,
        json={
            "factory_id": ids["f1_id"],
            "department_id": ids["d1_id"],
            "title": "P5 CAPA Checklist",
            "items": [{"clause_ref": "10.2", "question": "NC tracked?", "sort_order": 1}],
        },
    ).json()
    item_id = tpl["items"][0]["id"]

    audit = client.post(
        "/api/v1/audits",
        headers=admin1_hdrs,
        json={"factory_id": ids["f1_id"], "department_id": ids["d1_id"], "audit_number": "IA-P5-CAPA"},
    ).json()
    aid = audit["id"]

    assert (
        client.post(
            f"/api/v1/audits/{aid}/checklist-responses",
            headers=admin1_hdrs,
            json={"checklist_item_id": item_id, "result": "NON_COMPLIANT", "evidence_note": "Gap", "action_number": "CAPA-P5-1"},
        ).status_code
        == 201
    )

    c1 = client.post(
        "/api/v1/capa-actions",
        headers=admin1_hdrs,
        json={"audit_id": aid, "action_number": "CAPA-P5-1", "description": "Missing calibration log"},
    ).json()
    c2 = client.post(
        "/api/v1/capa-actions",
        headers=admin1_hdrs,
        json={"audit_id": aid, "action_number": "CAPA-P5-2", "description": "Duplicate observation"},
    ).json()

    # Changing checklist response to COMPLIANT does NOT delete CAPA history
    assert (
        client.post(
            f"/api/v1/audits/{aid}/checklist-responses",
            headers=admin1_hdrs,
            json={"checklist_item_id": item_id, "result": "COMPLIANT", "evidence_note": "Updated", "action_number": ""},
        ).status_code
        == 201
    )
    capas_now = client.get("/api/v1/capa-actions", headers=admin1_hdrs).json()
    assert {c["id"] for c in capas_now} >= {c1["id"], c2["id"]}

    # Closing CAPA without root_cause/corrective_action -> 422
    assert (
        client.patch(f"/api/v1/capa-actions/{c1['id']}", headers=admin1_hdrs, json={"status": "CLOSED"}).status_code
        == 422
    )

    # Auditee cannot cancel CAPA (403); admin cancels c2 -> terminal (409 on further edits)
    assert (
        client.patch(f"/api/v1/capa-actions/{c2['id']}", headers=auditee1_hdrs, json={"status": "CANCELLED"}).status_code
        == 403
    )
    cancelled = client.patch(f"/api/v1/capa-actions/{c2['id']}", headers=admin1_hdrs, json={"status": "CANCELLED"})
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "CANCELLED"
    assert (
        client.patch(f"/api/v1/capa-actions/{c2['id']}", headers=admin1_hdrs, json={"status": "OPEN"}).status_code
        == 409
    )

    # Explicitly verify VoE before closing c1; closing succeeds and enqueues CAPA_CLOSED in outbox
    ver = client.post(
        f"/api/v1/capa-actions/{c1['id']}/verify",
        headers=admin1_hdrs,
        json={"voe_status": "EFFECTIVE", "voe_notes": "Automated schedule verified"},
    )
    assert ver.status_code == 200 and ver.json()["voe_status"] == "EFFECTIVE"
    closed = client.patch(
        f"/api/v1/capa-actions/{c1['id']}",
        headers=admin1_hdrs,
        json={"root_cause": "Missing reminder", "corrective_action": "Automated schedule", "status": "CLOSED"},
    )
    assert closed.status_code == 200 and closed.json()["status"] == "CLOSED"

    # Outbox endpoint: RBAC (auditee -> 403) + Org isolation (admin2 sees 0 Org1 items)
    assert client.get("/api/v1/audit-events/outbox", headers=auditee1_hdrs).status_code == 403
    org1_outbox = client.get("/api/v1/audit-events/outbox", headers=admin1_hdrs).json()
    event_types = {row["event_type"] for row in org1_outbox}
    assert {"CAPA_CREATED", "CAPA_CLOSED"}.issubset(event_types)
    assert client.get("/api/v1/audit-events/outbox", headers=admin2_hdrs).json() == []

    # Env-only SMTP sender refuses to run without SMTP_HOST
    monkeypatch.delenv("SMTP_HOST", raising=False)
    with pytest.raises(RuntimeError):
        build_env_smtp_sender()
