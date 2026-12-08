"""Tests for Step 5 (CAPA v2 SLA Escalation): overdue PENDING_VERIFICATION VoE alerts without mutating state."""

from datetime import date, timedelta

from sqlalchemy import select

from backend.app.core.security import hash_secret
from backend.app.models.entities import CapaAction, NotificationOutbox, User


def _login(client, org_id: int, username: str, password: str) -> dict[str, str]:
    r = client.post(
        "/api/v1/auth/login",
        json={"organization_id": org_id, "username": username, "password": password},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _make_pending_verification_capa(client, admin_hdrs, factory_id, department_id, code, voe_due_date) -> int:
    audit = client.post(
        "/api/v1/audits",
        headers=admin_hdrs,
        json={"factory_id": factory_id, "department_id": department_id, "audit_number": f"IA-{code}"},
    ).json()
    capa = client.post(
        "/api/v1/capa-actions",
        headers=admin_hdrs,
        json={"audit_id": audit["id"], "action_number": f"CAPA-{code}", "description": f"Finding {code}"},
    ).json()
    cid = capa["id"]
    client.patch(f"/api/v1/capa-actions/{cid}", headers=admin_hdrs, json={"root_cause": "Synthetic root cause"})
    it = client.post(f"/api/v1/capa-actions/{cid}/items", headers=admin_hdrs, json={"title": "Implement fix"}).json()
    assert client.post(f"/api/v1/capa-actions/{cid}/approve-plan", headers=admin_hdrs).status_code == 200
    assert client.patch(f"/api/v1/capa-actions/{cid}/items/{it['id']}", headers=admin_hdrs, json={"status": "DONE"}).status_code == 200
    r = client.post(
        f"/api/v1/capa-actions/{cid}/complete-execution",
        headers=admin_hdrs,
        json={"voe_due_date": voe_due_date},
    )
    assert r.status_code == 200, r.text
    return cid


def test_overdue_pending_verification_escalates_to_qm_idempotently_without_mutating_state(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    sf = api_ctx["session_factory"]

    # Create active quality_manager in Org 1
    db = sf()
    try:
        db.add(
            User(
                organization_id=ids["org1_id"],
                username="qm_sla",
                display_name="QM SLA",
                email="qm_sla@example.local",
                role_key="quality_manager",
                scope_mode="all",
                password_hash=hash_secret("QmPass1!"),
            )
        )
        db.commit()
    finally:
        db.close()

    admin_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    future_due = (date.today() + timedelta(days=20)).isoformat()
    overdue_due = (date.today() - timedelta(days=5)).isoformat()

    c_overdue = _make_pending_verification_capa(client, admin_hdrs, ids["f1_id"], ids["d1_id"], "SLA-OVER", future_due)
    c_ontime = _make_pending_verification_capa(client, admin_hdrs, ids["f1_id"], ids["d1_id"], "SLA-OK", future_due)

    # Simulate passage of time: c_overdue's voe_due_date is now 5 days past due
    db = sf()
    try:
        rec = db.get(CapaAction, c_overdue)
        rec.voe_due_date = overdue_due
        db.commit()
    finally:
        db.close()

    # Trigger SLA escalation
    r1 = client.post("/api/v1/capa-actions/escalate-overdue-voe", headers=admin_hdrs)
    assert r1.status_code == 200, r1.text
    body = r1.json()
    assert body["overdue_count"] == 1
    assert len(body["escalated"]) == 1
    assert body["escalated"][0]["capa_id"] == c_overdue
    assert body["escalated"][0]["days_overdue"] == 5
    assert "qm_sla@example.local" in body["escalated"][0]["notified_emails"]

    # Hard invariant: CAPA status & voe_status are NOT altered and CAPA is NOT closed
    db = sf()
    try:
        rec = db.get(CapaAction, c_overdue)
        assert rec.status == "PENDING_VERIFICATION"
        assert rec.voe_status == "PENDING"
        assert rec.closed_at is None

        outbox_rows = (
            db.execute(select(NotificationOutbox).where(NotificationOutbox.event_type == "CAPA_VOE_OVERDUE"))
            .scalars()
            .all()
        )
        assert len(outbox_rows) == 1
        assert outbox_rows[0].recipient_email == "qm_sla@example.local"
    finally:
        db.close()

    # Running again same day is idempotent (no duplicate outbox rows)
    r2 = client.post("/api/v1/capa-actions/escalate-overdue-voe", headers=admin_hdrs)
    assert r2.status_code == 200
    db = sf()
    try:
        outbox_rows = (
            db.execute(select(NotificationOutbox).where(NotificationOutbox.event_type == "CAPA_VOE_OVERDUE"))
            .scalars()
            .all()
        )
        assert len(outbox_rows) == 1
    finally:
        db.close()


def test_sla_escalation_enforces_rbac_and_org_isolation(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    sf = api_ctx["session_factory"]

    admin1_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    auditee1_hdrs = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")
    admin2_hdrs = _login(client, ids["org2_id"], "admin2", "AdminPass2!")

    future_due = (date.today() + timedelta(days=10)).isoformat()
    overdue_due = (date.today() - timedelta(days=3)).isoformat()
    c_over = _make_pending_verification_capa(client, admin1_hdrs, ids["f1_id"], ids["d1_id"], "SLA-ISO", future_due)

    db = sf()
    try:
        rec = db.get(CapaAction, c_over)
        rec.voe_due_date = overdue_due
        db.commit()
    finally:
        db.close()

    # Auditee lacks capa.close -> 403
    assert client.post("/api/v1/capa-actions/escalate-overdue-voe", headers=auditee1_hdrs).status_code == 403

    # Org 2 admin sees 0 overdue CAPAs from Org 1
    org2_r = client.post("/api/v1/capa-actions/escalate-overdue-voe", headers=admin2_hdrs)
    assert org2_r.status_code == 200
    assert org2_r.json()["overdue_count"] == 0
