"""Tests for Task 1: strict signature slot eligibility, no double-slot signing, no silent overwrite, and SIGN_DENIED auditing."""

import json
from sqlalchemy import select

from backend.app.core.security import hash_secret
from backend.app.models.entities import AuditEvent, AuditSignature, User, UserScopeAssignment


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


def _create_audit(client, admin_hdrs: dict[str, str], factory_id: int, department_id: int, number: str) -> int:
    r = client.post(
        "/api/v1/audits",
        headers=admin_hdrs,
        json={"factory_id": factory_id, "department_id": department_id, "audit_number": number},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_role_slot_eligibility_enforced(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    sf = api_ctx["session_factory"]

    _create_user(
        sf,
        org_id=ids["org1_id"],
        username="auditor1",
        password="AuditorPass1!",
        role_key="auditor",
        scope_mode="factories",
        scopes=[(ids["f1_id"], None)],
    )
    _create_user(
        sf,
        org_id=ids["org1_id"],
        username="qm1",
        password="QmPass1!",
        role_key="quality_manager",
        scope_mode="all",
    )
    _create_user(
        sf,
        org_id=ids["org1_id"],
        username="viewer1",
        password="ViewerPass1!",
        role_key="viewer",
        scope_mode="all",
    )

    admin_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    auditor_hdrs = _login(client, ids["org1_id"], "auditor1", "AuditorPass1!")
    auditee_hdrs = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")
    qm_hdrs = _login(client, ids["org1_id"], "qm1", "QmPass1!")
    viewer_hdrs = _login(client, ids["org1_id"], "viewer1", "ViewerPass1!")

    aid = _create_audit(client, admin_hdrs, ids["f1_id"], ids["d1_id"], "IA-SIG-ROLE-1")

    # Auditee cannot sign auditor slot
    r = client.post(
        f"/api/v1/audits/{aid}/signatures",
        headers=auditee_hdrs,
        json={"form_code": "IMP-IA-F04", "role_key": "auditor"},
    )
    assert r.status_code == 403, r.text

    # Auditor cannot sign qa_manager slot
    r = client.post(
        f"/api/v1/audits/{aid}/signatures",
        headers=auditor_hdrs,
        json={"form_code": "IMP-IA-F04", "role_key": "qa_manager"},
    )
    assert r.status_code == 403, r.text

    # Admin cannot sign qa_manager or auditor slot (strict separation of duties)
    for slot in ("auditor", "qa_manager", "auditee"):
        r = client.post(
            f"/api/v1/audits/{aid}/signatures",
            headers=admin_hdrs,
            json={"form_code": "IMP-IA-F04", "role_key": slot},
        )
        assert r.status_code == 403, f"admin should not sign {slot}: {r.text}"

    # Viewer cannot sign any slot
    r = client.post(
        f"/api/v1/audits/{aid}/signatures",
        headers=viewer_hdrs,
        json={"form_code": "IMP-IA-F04", "role_key": "auditee"},
    )
    assert r.status_code == 403, r.text

    # Eligible distinct signers succeed for their own slots
    assert (
        client.post(
            f"/api/v1/audits/{aid}/signatures",
            headers=auditor_hdrs,
            json={"form_code": "IMP-IA-F04", "role_key": "auditor"},
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/audits/{aid}/signatures",
            headers=auditee_hdrs,
            json={"form_code": "IMP-IA-F04", "role_key": "auditee"},
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/audits/{aid}/signatures",
            headers=qm_hdrs,
            json={"form_code": "IMP-IA-F04", "role_key": "qa_manager"},
        ).status_code
        == 201
    )


def test_eligible_signer_outside_scope_gets_403_and_logs_event(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    sf = api_ctx["session_factory"]

    auditor_f2_id = _create_user(
        sf,
        org_id=ids["org1_id"],
        username="auditor_f2",
        password="AuditorPass2!",
        role_key="auditor",
        scope_mode="factories",
        scopes=[(ids["f2_id"], None)],
    )
    auditee_f2_id = _create_user(
        sf,
        org_id=ids["org1_id"],
        username="auditee_f2",
        password="AuditeePass2!",
        role_key="auditee",
        scope_mode="factory_dept",
        scopes=[(ids["f2_id"], ids["d2_id"])],
    )

    admin_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    auditor_f2_hdrs = _login(client, ids["org1_id"], "auditor_f2", "AuditorPass2!")
    auditee_f2_hdrs = _login(client, ids["org1_id"], "auditee_f2", "AuditeePass2!")

    aid = _create_audit(client, admin_hdrs, ids["f1_id"], ids["d1_id"], "IA-SIG-SCOPE-1")

    r1 = client.post(
        f"/api/v1/audits/{aid}/signatures",
        headers=auditor_f2_hdrs,
        json={"form_code": "IMP-IA-F04", "role_key": "auditor"},
    )
    assert r1.status_code == 403, r1.text

    r2 = client.post(
        f"/api/v1/audits/{aid}/signatures",
        headers=auditee_f2_hdrs,
        json={"form_code": "IMP-IA-F04", "role_key": "auditee"},
    )
    assert r2.status_code == 403, r2.text

    db = sf()
    try:
        events = (
            db.execute(
                select(AuditEvent)
                .where(AuditEvent.action == "SIGN_DENIED", AuditEvent.entity_id == str(aid))
                .order_by(AuditEvent.id.asc())
            )
            .scalars()
            .all()
        )
        assert len(events) >= 2
        actor_ids = {e.actor_user_id for e in events}
        assert auditor_f2_id in actor_ids
        assert auditee_f2_id in actor_ids
    finally:
        db.close()


def test_same_user_cannot_sign_two_slots_on_same_form(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    sf = api_ctx["session_factory"]

    user_id = _create_user(
        sf,
        org_id=ids["org1_id"],
        username="promoted_user",
        password="UserPass1!",
        role_key="auditor",
        scope_mode="all",
    )
    admin_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    user_hdrs = _login(client, ids["org1_id"], "promoted_user", "UserPass1!")

    aid = _create_audit(client, admin_hdrs, ids["f1_id"], ids["d1_id"], "IA-SIG-DOUBLE-1")

    # User signs the auditor slot first
    r1 = client.post(
        f"/api/v1/audits/{aid}/signatures",
        headers=user_hdrs,
        json={"form_code": "IMP-IA-F04", "role_key": "auditor"},
    )
    assert r1.status_code == 201, r1.text

    # Simulate user's role changing to quality_manager before attempting a second slot on the same form
    db = sf()
    try:
        u = db.get(User, user_id)
        u.role_key = "quality_manager"
        db.commit()
    finally:
        db.close()

    r2 = client.post(
        f"/api/v1/audits/{aid}/signatures",
        headers=user_hdrs,
        json={"form_code": "IMP-IA-F04", "role_key": "qa_manager"},
    )
    assert r2.status_code in (403, 409), r2.text

    # Ensure only the first signature exists
    db = sf()
    try:
        sigs = (
            db.execute(select(AuditSignature).where(AuditSignature.audit_id == aid))
            .scalars()
            .all()
        )
        assert len(sigs) == 1
        assert sigs[0].role_key == "auditor"
    finally:
        db.close()


def test_second_sign_on_occupied_slot_returns_409_and_preserves_original_row(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    sf = api_ctx["session_factory"]

    auditor1_id = _create_user(
        sf,
        org_id=ids["org1_id"],
        username="auditor_a",
        password="AuditorPassA!",
        role_key="auditor",
        scope_mode="all",
    )
    _create_user(
        sf,
        org_id=ids["org1_id"],
        username="auditor_b",
        password="AuditorPassB!",
        role_key="auditor",
        scope_mode="all",
    )

    admin_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    auditor_a_hdrs = _login(client, ids["org1_id"], "auditor_a", "AuditorPassA!")
    auditor_b_hdrs = _login(client, ids["org1_id"], "auditor_b", "AuditorPassB!")

    aid = _create_audit(client, admin_hdrs, ids["f1_id"], ids["d1_id"], "IA-SIG-OVERWRITE-1")

    r1 = client.post(
        f"/api/v1/audits/{aid}/signatures",
        headers=auditor_a_hdrs,
        json={"form_code": "IMP-IA-F04", "role_key": "auditor"},
    )
    assert r1.status_code == 201, r1.text

    db = sf()
    try:
        orig = db.execute(
            select(AuditSignature).where(
                AuditSignature.audit_id == aid,
                AuditSignature.form_code == "IMP-IA-F04",
                AuditSignature.role_key == "auditor",
            )
        ).scalar_one()
        orig_signer_id = orig.signer_user_id
        orig_payload_hash = orig.payload_hash
        orig_signed_at = orig.signed_at
    finally:
        db.close()

    assert orig_signer_id == auditor1_id

    # Another eligible auditor attempts to overwrite the already-signed slot
    r2 = client.post(
        f"/api/v1/audits/{aid}/signatures",
        headers=auditor_b_hdrs,
        json={"form_code": "IMP-IA-F04", "role_key": "auditor"},
    )
    assert r2.status_code == 409, r2.text

    # Original signer attempts to re-sign the same occupied slot
    r3 = client.post(
        f"/api/v1/audits/{aid}/signatures",
        headers=auditor_a_hdrs,
        json={"form_code": "IMP-IA-F04", "role_key": "auditor"},
    )
    assert r3.status_code == 409, r3.text

    # Verify original row is completely unchanged
    db = sf()
    try:
        after = db.execute(
            select(AuditSignature).where(
                AuditSignature.audit_id == aid,
                AuditSignature.form_code == "IMP-IA-F04",
                AuditSignature.role_key == "auditor",
            )
        ).scalar_one()
        assert after.signer_user_id == orig_signer_id
        assert after.payload_hash == orig_payload_hash
        assert after.signed_at == orig_signed_at
    finally:
        db.close()


def test_denied_attempt_writes_sign_denied_audit_event_without_leaking_details(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    sf = api_ctx["session_factory"]

    admin_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    auditee_hdrs = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")

    aid = _create_audit(client, admin_hdrs, ids["f1_id"], ids["d1_id"], "IA-SIG-EVENT-1")

    r = client.post(
        f"/api/v1/audits/{aid}/signatures",
        headers=auditee_hdrs,
        json={"form_code": "IMP-IA-F04", "role_key": "qa_manager"},
    )
    assert r.status_code == 403, r.text
    # Error response must not leak internal implementation details or other users' data
    detail_lower = r.json().get("detail", "").lower()
    assert "traceback" not in detail_lower
    assert "password" not in detail_lower
    assert "select " not in detail_lower

    db = sf()
    try:
        evts = (
            db.execute(
                select(AuditEvent).where(
                    AuditEvent.action == "SIGN_DENIED",
                    AuditEvent.entity_type == "audit",
                    AuditEvent.entity_id == str(aid),
                )
            )
            .scalars()
            .all()
        )
        assert len(evts) == 1
        evt = evts[0]
        assert evt.actor_user_id == ids["auditee1_id"]
        details = json.loads(evt.details_json)
        assert details.get("form_code") == "IMP-IA-F04"
        assert details.get("role_key") == "qa_manager"
        assert "reason" in details
        # Must not leak secrets or raw tokens
        raw_text = evt.details_json.lower()
        assert "bearer" not in raw_text
        assert "password" not in raw_text
    finally:
        db.close()
