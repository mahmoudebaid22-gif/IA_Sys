"""Tests for Step 3 (CAPA v2 lifecycle): 6 states, action items, guards, RBAC, segregation of duties, and reopen."""

from datetime import date, timedelta

from sqlalchemy import select

from backend.app.core.security import hash_secret
from backend.app.models.entities import AuditEvent, User, UserScopeAssignment


def _login(client, org_id: int, username: str, password: str) -> dict[str, str]:
    r = client.post(
        "/api/v1/auth/login",
        json={"organization_id": org_id, "username": username, "password": password},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _create_user(session_factory, *, org_id: int, username: str, password: str, role_key: str, scope_mode: str = "all", scopes=None) -> int:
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
        for fid, did in (scopes or []):
            db.add(UserScopeAssignment(user_id=u.id, factory_id=fid, department_id=did))
        db.commit()
        return u.id
    finally:
        db.close()


def _create_audit(client, headers: dict[str, str], factory_id: int, department_id: int, number: str) -> int:
    r = client.post(
        "/api/v1/audits",
        headers=headers,
        json={"factory_id": factory_id, "department_id": department_id, "audit_number": number},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_full_capa_v2_six_state_lifecycle_with_reopen_and_close(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    sf = api_ctx["session_factory"]

    qm_id = _create_user(sf, org_id=ids["org1_id"], username="qm_capa", password="QmPass1!", role_key="quality_manager")
    auditor_id = _create_user(
        sf,
        org_id=ids["org1_id"],
        username="aud_capa",
        password="AudPass1!",
        role_key="auditor",
        scope_mode="factories",
        scopes=[(ids["f1_id"], None)],
    )

    admin_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    qm_hdrs = _login(client, ids["org1_id"], "qm_capa", "QmPass1!")
    auditor_hdrs = _login(client, ids["org1_id"], "aud_capa", "AudPass1!")
    auditee_hdrs = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")

    aid = _create_audit(client, admin_hdrs, ids["f1_id"], ids["d1_id"], "IA-V2-FULL")

    # 1. Create DRAFT CAPA (no owner yet)
    draft = client.post(
        "/api/v1/capa-actions",
        headers=auditor_hdrs,
        json={
            "audit_id": aid,
            "action_number": "CAPA-V2-FULL-1",
            "description": "Torque wrench calibration overdue",
            "initial_status": "DRAFT",
        },
    )
    assert draft.status_code == 201, draft.text
    cid = draft.json()["id"]
    assert draft.json()["status"] == "DRAFT"
    assert draft.json()["voe_status"] == "NOT_APPLICABLE"

    # Submit without owner_user_id -> 422
    assert client.post(f"/api/v1/capa-actions/{cid}/submit", headers=auditor_hdrs).status_code == 422

    # Assign owner (auditee1) and submit -> OPEN (auditee cannot submit: 403)
    assert (
        client.patch(f"/api/v1/capa-actions/{cid}", headers=admin_hdrs, json={"owner_user_id": ids["auditee1_id"]}).status_code
        == 200
    )
    assert client.post(f"/api/v1/capa-actions/{cid}/submit", headers=auditee_hdrs).status_code == 403
    submitted = client.post(f"/api/v1/capa-actions/{cid}/submit", headers=auditor_hdrs)
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()["status"] == "OPEN"

    # 2. approve-plan guards: requires root_cause AND >= 1 action item; auditor lacks capa.approve_plan -> 403
    assert client.post(f"/api/v1/capa-actions/{cid}/approve-plan", headers=auditor_hdrs).status_code == 403
    assert client.post(f"/api/v1/capa-actions/{cid}/approve-plan", headers=qm_hdrs).status_code == 422

    # Add root_cause only (still no action item) -> 422
    client.patch(f"/api/v1/capa-actions/{cid}", headers=auditee_hdrs, json={"root_cause": "Missing calibration reminder"})
    assert client.post(f"/api/v1/capa-actions/{cid}/approve-plan", headers=qm_hdrs).status_code == 422

    # Add 1 action item -> approve-plan succeeds -> IN_PROGRESS
    item = client.post(
        f"/api/v1/capa-actions/{cid}/items",
        headers=auditee_hdrs,
        json={"title": "Calibrate torque wrench and attach sticker", "assignee_user_id": ids["auditee1_id"], "due_date": "2026-12-20"},
    )
    assert item.status_code == 201, item.text
    item_id = item.json()["id"]

    approved = client.post(f"/api/v1/capa-actions/{cid}/approve-plan", headers=qm_hdrs)
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "IN_PROGRESS"

    # 3. complete-execution guards: all items DONE + future voe_due_date
    future_date = (date.today() + timedelta(days=30)).isoformat()
    past_date = (date.today() - timedelta(days=1)).isoformat()

    # Item not DONE yet -> 422
    assert (
        client.post(
            f"/api/v1/capa-actions/{cid}/complete-execution",
            headers=auditee_hdrs,
            json={"voe_due_date": future_date},
        ).status_code
        == 422
    )

    # Mark item DONE
    done_item = client.patch(
        f"/api/v1/capa-actions/{cid}/items/{item_id}",
        headers=auditee_hdrs,
        json={"status": "DONE"},
    )
    assert done_item.status_code == 200 and done_item.json()["completed_at"] is not None

    # Past voe_due_date -> 422
    assert (
        client.post(
            f"/api/v1/capa-actions/{cid}/complete-execution",
            headers=auditee_hdrs,
            json={"voe_due_date": past_date},
        ).status_code
        == 422
    )

    # Valid complete-execution -> PENDING_VERIFICATION, voe_status=PENDING, implemented_at set
    completed = client.post(
        f"/api/v1/capa-actions/{cid}/complete-execution",
        headers=auditee_hdrs,
        json={"voe_due_date": future_date},
    )
    assert completed.status_code == 200, completed.text
    assert completed.json()["status"] == "PENDING_VERIFICATION"
    assert completed.json()["voe_status"] == "PENDING"
    assert completed.json()["voe_due_date"] == future_date
    assert completed.json()["implemented_at"] is not None

    # 4. Verify: notes < 20 chars -> 422
    short_notes = client.post(
        f"/api/v1/capa-actions/{cid}/verify",
        headers=auditor_hdrs,
        json={"voe_status": "EFFECTIVE", "voe_notes": "Too short"},
    )
    assert short_notes.status_code == 422, short_notes.text

    # Verify NOT_EFFECTIVE -> auto REOPENED + reopen_count == 1
    ineff = client.post(
        f"/api/v1/capa-actions/{cid}/verify",
        headers=auditor_hdrs,
        json={"voe_status": "NOT_EFFECTIVE", "voe_notes": "Calibration sticker missing again on line 2 spot check"},
    )
    assert ineff.status_code == 200, ineff.text
    assert ineff.json()["status"] == "REOPENED"
    assert ineff.json()["voe_status"] == "NOT_EFFECTIVE"
    assert ineff.json()["reopen_count"] == 1
    assert ineff.json()["voe_verified_by_user_id"] == auditor_id

    # Cannot close while REOPENED
    assert client.post(f"/api/v1/capa-actions/{cid}/close", headers=qm_hdrs).status_code == 409

    # 5. Re-approve plan from REOPENED -> IN_PROGRESS -> complete-execution -> verify EFFECTIVE -> close
    assert client.post(f"/api/v1/capa-actions/{cid}/approve-plan", headers=qm_hdrs).status_code == 200
    assert (
        client.post(
            f"/api/v1/capa-actions/{cid}/complete-execution",
            headers=auditee_hdrs,
            json={"voe_due_date": future_date},
        ).status_code
        == 200
    )
    eff = client.post(
        f"/api/v1/capa-actions/{cid}/verify",
        headers=qm_hdrs,
        json={"voe_status": "EFFECTIVE", "voe_notes": "Verified calibration logs and shop floor tags across 30 days"},
    )
    assert eff.status_code == 200, eff.text
    assert eff.json()["status"] == "PENDING_VERIFICATION"
    assert eff.json()["voe_status"] == "EFFECTIVE"
    assert eff.json()["voe_verified_by_user_id"] == qm_id

    # Auditor lacks capa.close -> 403
    assert client.post(f"/api/v1/capa-actions/{cid}/close", headers=auditor_hdrs).status_code == 403

    # QM closes -> CLOSED + immutable (409 on edits/items)
    closed = client.post(f"/api/v1/capa-actions/{cid}/close", headers=qm_hdrs)
    assert closed.status_code == 200, closed.text
    assert closed.json()["status"] == "CLOSED"
    assert closed.json()["closed_at"] is not None

    assert client.patch(f"/api/v1/capa-actions/{cid}", headers=admin_hdrs, json={"root_cause": "Tamper"}).status_code == 409
    assert (
        client.post(f"/api/v1/capa-actions/{cid}/items", headers=admin_hdrs, json={"title": "Late item"}).status_code
        == 409
    )

    # Audit trail recorded all transitions
    db = sf()
    try:
        actions = {
            e.action
            for e in db.execute(
                select(AuditEvent).where(AuditEvent.entity_type == "capa", AuditEvent.entity_id == str(cid))
            )
            .scalars()
            .all()
        }
        assert {
            "CREATE_CAPA",
            "SUBMIT_CAPA",
            "CREATE_CAPA_ITEM",
            "APPROVE_CAPA_PLAN",
            "UPDATE_CAPA_ITEM",
            "COMPLETE_CAPA_EXECUTION",
            "VERIFY_CAPA_VOE",
            "CLOSE_CAPA",
        }.issubset(actions)
    finally:
        db.close()


def test_capa_owner_cannot_verify_own_capa_segregation_of_duties(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    sf = api_ctx["session_factory"]

    auditor_id = _create_user(
        sf,
        org_id=ids["org1_id"],
        username="aud_owner",
        password="AudPass1!",
        role_key="auditor",
        scope_mode="factories",
        scopes=[(ids["f1_id"], None)],
    )
    admin_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    auditor_hdrs = _login(client, ids["org1_id"], "aud_owner", "AudPass1!")

    aid = _create_audit(client, admin_hdrs, ids["f1_id"], ids["d1_id"], "IA-V2-SOD")
    capa = client.post(
        "/api/v1/capa-actions",
        headers=admin_hdrs,
        json={
            "audit_id": aid,
            "action_number": "CAPA-V2-SOD-1",
            "description": "Self-verification test",
            "owner_user_id": auditor_id,
        },
    ).json()
    cid = capa["id"]

    # Even though auditor has capa.verify, they own this CAPA -> 403!
    self_ver = client.post(
        f"/api/v1/capa-actions/{cid}/verify",
        headers=auditor_hdrs,
        json={"voe_status": "EFFECTIVE", "voe_notes": "Owner attempting to verify their own CAPA action"},
    )
    assert self_ver.status_code == 403, self_ver.text

    # Independent verifier (admin1 != auditor_id) succeeds
    indep_ver = client.post(
        f"/api/v1/capa-actions/{cid}/verify",
        headers=admin_hdrs,
        json={"voe_status": "EFFECTIVE", "voe_notes": "Independent verification completed with evidence review"},
    )
    assert indep_ver.status_code == 200, indep_ver.text
