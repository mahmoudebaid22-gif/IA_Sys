from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, select

from backend.app.models.entities import AuditReopenLog, NotificationOutbox, User
from backend.app.services.outbox import dispatch_pending_outbox


def _login(client, org_id: int, username: str, password: str) -> dict[str, str]:
    resp = client.post(
        "/api/v1/auth/login",
        json={"organization_id": org_id, "username": username, "password": password},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_session_logout_revokes_token_immediately(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]

    hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    assert client.get("/api/v1/me", headers=hdrs).status_code == 200

    out = client.post("/api/v1/auth/logout", headers=hdrs)
    assert out.status_code == 200 and out.json()["status"] == "revoked"

    # Same token is immediately rejected on the next request
    assert client.get("/api/v1/me", headers=hdrs).status_code == 401


def test_deactivating_user_blocks_existing_token_immediately(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    SessionFactory = api_ctx["session_factory"]

    hdrs = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")
    assert client.get("/api/v1/me", headers=hdrs).status_code == 200

    db = SessionFactory()
    try:
        u = db.get(User, ids["auditee1_id"])
        u.is_active = False
        db.commit()
    finally:
        db.close()

    assert client.get("/api/v1/me", headers=hdrs).status_code == 401


def test_controlled_reopen_requires_permission_reason_and_clears_signatures(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    SessionFactory = api_ctx["session_factory"]

    admin_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    auditee_hdrs = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")

    audit = client.post(
        "/api/v1/audits",
        headers=admin_hdrs,
        json={"factory_id": ids["f1_id"], "department_id": ids["d1_id"], "audit_number": "IA-REOPEN-1"},
    ).json()
    aid = audit["id"]

    # Sign & close
    assert client.post(f"/api/v1/audits/{aid}/signatures", headers=auditee_hdrs, json={"form_code": "IMP-IA-F04", "role_key": "auditee"}).status_code == 201
    assert client.post(f"/api/v1/audits/{aid}/close", headers=admin_hdrs).status_code == 200

    # Auditee cannot reopen (403)
    assert client.post(f"/api/v1/audits/{aid}/reopen", headers=auditee_hdrs, json={"reason": "Need correction"}).status_code == 403

    # Admin with too-short reason rejected (422)
    assert client.post(f"/api/v1/audits/{aid}/reopen", headers=admin_hdrs, json={"reason": "no"}).status_code == 422

    # Admin with valid reason reopens cleanly
    reopened = client.post(
        f"/api/v1/audits/{aid}/reopen",
        headers=admin_hdrs,
        json={"reason": "Clause 8.5 evidence correction approved by QA"},
    )
    assert reopened.status_code == 200
    assert reopened.json()["status"] == "REOPENED"

    # Re-closing without a fresh signature is blocked (proving old signatures were invalidated)
    assert client.post(f"/api/v1/audits/{aid}/close", headers=admin_hdrs).status_code == 422

    # Verify AuditReopenLog persisted
    db = SessionFactory()
    try:
        logs = db.execute(select(AuditReopenLog).where(AuditReopenLog.audit_id == aid)).scalars().all()
        assert len(logs) == 1
        assert "Clause 8.5" in logs[0].reason
    finally:
        db.close()


def test_transactional_outbox_retry_and_idempotency(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    SessionFactory = api_ctx["session_factory"]

    admin_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    audit = client.post(
        "/api/v1/audits",
        headers=admin_hdrs,
        json={"factory_id": ids["f1_id"], "department_id": ids["d1_id"], "audit_number": "IA-OUTBOX-1"},
    ).json()

    capa = client.post(
        "/api/v1/capa-actions",
        headers=admin_hdrs,
        json={"audit_id": audit["id"], "action_number": "CAPA-OUT-1", "description": "Missing logbook"},
    )
    assert capa.status_code == 201

    db = SessionFactory()
    try:
        # 1. Failing SMTP does NOT roll back the CAPA; marks outbox FAILED with attempts=1
        def _failing_sender(to_addr, subj, body):
            raise RuntimeError("SMTP timeout")

        res1 = dispatch_pending_outbox(db, _failing_sender)
        assert res1 == {"sent": 0, "failed": 1}

        # 2. Retry with working sender marks SENT
        delivered = []

        def _ok_sender(to_addr, subj, body):
            delivered.append((to_addr, subj))

        res2 = dispatch_pending_outbox(db, _ok_sender)
        assert res2 == {"sent": 1, "failed": 0}
        assert len(delivered) == 1

        # 3. Third run sends 0 (idempotent)
        res3 = dispatch_pending_outbox(db, _ok_sender)
        assert res3 == {"sent": 0, "failed": 0}

        row = db.execute(select(NotificationOutbox)).scalar_one()
        assert row.status == "SENT" and row.attempts == 2
    finally:
        db.close()


def test_alembic_0002_migration_upgrade_downgrade(monkeypatch, tmp_path):
    db_file = tmp_path / "alembic_0002.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", db_url)

    repo_root = Path(__file__).resolve().parents[2]
    cfg = Config(str(repo_root / "backend" / "alembic.ini"))
    cfg.set_main_option("script_location", str(repo_root / "backend" / "app" / "db" / "migrations"))

    command.upgrade(cfg, "head")
    eng = create_engine(db_url, future=True)
    assert {"revoked_tokens", "audit_reopen_logs", "notification_outbox"}.issubset(set(inspect(eng).get_table_names()))
    eng.dispose()

    command.downgrade(cfg, "0001_initial_schema")
    eng2 = create_engine(db_url, future=True)
    assert "notification_outbox" not in set(inspect(eng2).get_table_names())
    eng2.dispose()

    command.upgrade(cfg, "head")
    eng3 = create_engine(db_url, future=True)
    assert "notification_outbox" in set(inspect(eng3).get_table_names())
    eng3.dispose()
