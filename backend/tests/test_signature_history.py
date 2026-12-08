"""Tests for Task 3: archive signatures into audit_signature_history on reopen, atomicity, RBAC/scope, and Alembic 0006."""

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, select

from backend.app.models.entities import Audit, AuditSignature
from backend.app.services.audit_workflow import transition_reopen_atomic
from backend.tests.conftest import complete_required_signatures


def _login(client, org_id: int, username: str, password: str) -> dict[str, str]:
    r = client.post(
        "/api/v1/auth/login",
        json={"organization_id": org_id, "username": username, "password": password},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _create_signed_and_closed_audit(client, ids, admin_hdrs, auditee_hdrs, number: str) -> tuple[int, list[dict]]:
    audit = client.post(
        "/api/v1/audits",
        headers=admin_hdrs,
        json={"factory_id": ids["f1_id"], "department_id": ids["d1_id"], "audit_number": number},
    )
    assert audit.status_code == 201, audit.text
    aid = audit.json()["id"]

    complete_required_signatures(client, ids["org1_id"], aid, admin_hdrs, auditee_hdrs)
    live_before = client.get(f"/api/v1/audits/{aid}/signatures", headers=admin_hdrs)
    assert live_before.status_code == 200
    sigs_before = live_before.json()
    assert len(sigs_before) == 3

    closed = client.post(f"/api/v1/audits/{aid}/close", headers=admin_hdrs)
    assert closed.status_code == 200, closed.text
    return aid, sigs_before


def test_reopen_archives_live_signatures_into_history_with_reopen_log_id(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    admin_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    auditee_hdrs = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")

    aid, sigs_before = _create_signed_and_closed_audit(client, ids, admin_hdrs, auditee_hdrs, "IA-ARCH-01")

    reopen = client.post(
        f"/api/v1/audits/{aid}/reopen",
        headers=admin_hdrs,
        json={"reason": "Archive signature evidence test reopen"},
    )
    assert reopen.status_code == 200, reopen.text

    # Live signatures must now be empty
    live_after = client.get(f"/api/v1/audits/{aid}/signatures", headers=admin_hdrs)
    assert live_after.status_code == 200
    assert live_after.json() == []

    # Reopen log exists
    logs = client.get(f"/api/v1/audits/{aid}/reopen-logs", headers=admin_hdrs).json()
    assert len(logs) == 1
    reopen_log_id = logs[0]["id"]

    # History endpoint contains all 3 archived rows with identical payload_hash and reopen_log_id
    hist_resp = client.get(f"/api/v1/audits/{aid}/signature-history", headers=admin_hdrs)
    assert hist_resp.status_code == 200, hist_resp.text
    hist = hist_resp.json()
    assert len(hist) == 3

    expected_by_slot = {
        (s["form_code"], s["role_key"]): (s["signer_user_id"], s["payload_hash"])
        for s in sigs_before
    }
    actual_by_slot = {
        (h["form_code"], h["role_key"]): (h["signer_user_id"], h["payload_hash"])
        for h in hist
    }
    assert actual_by_slot == expected_by_slot
    for row in hist:
        assert row["audit_id"] == aid
        assert row["reopen_log_id"] == reopen_log_id
        assert row["signed_at"]
        assert row["archived_at"]


def test_two_reopen_cycles_preserve_both_sets_separated_by_reopen_log_id(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    admin_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    auditee_hdrs = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")

    # Cycle 1: sign all 3 -> close -> reopen
    aid, cycle1_sigs = _create_signed_and_closed_audit(client, ids, admin_hdrs, auditee_hdrs, "IA-ARCH-2CYC-1")
    assert (
        client.post(
            f"/api/v1/audits/{aid}/reopen",
            headers=admin_hdrs,
            json={"reason": "First reopen cycle for addendum"},
        ).status_code
        == 200
    )

    # Cycle 2: edit draft (produces new payload hashes) -> re-sign all 3 -> close -> reopen again
    audit_v = client.get(f"/api/v1/audits/{aid}", headers=admin_hdrs).json()["version"]
    assert (
        client.put(
            f"/api/v1/audits/{aid}/draft",
            headers=admin_hdrs,
            json={"summary_notes": "Updated notes in cycle 2", "expected_version": audit_v},
        ).status_code
        == 200
    )
    complete_required_signatures(client, ids["org1_id"], aid, admin_hdrs, auditee_hdrs)
    cycle2_sigs = client.get(f"/api/v1/audits/{aid}/signatures", headers=admin_hdrs).json()
    assert len(cycle2_sigs) == 3
    assert client.post(f"/api/v1/audits/{aid}/close", headers=admin_hdrs).status_code == 200
    assert (
        client.post(
            f"/api/v1/audits/{aid}/reopen",
            headers=admin_hdrs,
            json={"reason": "Second reopen cycle for verification"},
        ).status_code
        == 200
    )

    logs = client.get(f"/api/v1/audits/{aid}/reopen-logs", headers=admin_hdrs).json()
    assert len(logs) == 2
    reopen1_id, reopen2_id = logs[0]["id"], logs[1]["id"]
    assert reopen1_id != reopen2_id

    hist = client.get(f"/api/v1/audits/{aid}/signature-history", headers=admin_hdrs).json()
    assert len(hist) == 6

    hist_cycle1 = [h for h in hist if h["reopen_log_id"] == reopen1_id]
    hist_cycle2 = [h for h in hist if h["reopen_log_id"] == reopen2_id]
    assert len(hist_cycle1) == 3
    assert len(hist_cycle2) == 3

    assert {(h["form_code"], h["role_key"]): h["payload_hash"] for h in hist_cycle1} == {
        (s["form_code"], s["role_key"]): s["payload_hash"] for s in cycle1_sigs
    }
    assert {(h["form_code"], h["role_key"]): h["payload_hash"] for h in hist_cycle2} == {
        (s["form_code"], s["role_key"]): s["payload_hash"] for s in cycle2_sigs
    }
    # Hashes from cycle 1 and cycle 2 differ because summary_notes/version changed, and both sets are preserved
    assert {h["payload_hash"] for h in hist_cycle1} != {h["payload_hash"] for h in hist_cycle2}


def test_reopen_atomicity_preserves_live_signatures_if_archive_insert_fails(api_ctx, monkeypatch):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    sf = api_ctx["session_factory"]
    admin_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    auditee_hdrs = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")

    aid, _ = _create_signed_and_closed_audit(client, ids, admin_hdrs, auditee_hdrs, "IA-ARCH-ATOMIC-1")

    db = sf()
    try:
        audit = db.get(Audit, aid)
        assert audit is not None
        orig_execute = db.execute

        def _failing_execute(stmt, *args, **kwargs):
            if "audit_signature_history" in str(stmt):
                raise RuntimeError("Simulated archive insert failure")
            return orig_execute(stmt, *args, **kwargs)

        monkeypatch.setattr(db, "execute", _failing_execute)

        with pytest.raises(RuntimeError, match="Simulated archive insert failure"):
            transition_reopen_atomic(db, audit, actor_user_id=ids["admin1_id"], reason="Atomicity rollback test")
        db.rollback()
    finally:
        db.close()

    # Verify live signatures are NOT deleted and audit remains CLOSED
    db_check = sf()
    try:
        audit_after = db_check.get(Audit, aid)
        assert audit_after is not None and audit_after.status == "CLOSED"
        live_sigs = db_check.execute(select(AuditSignature).where(AuditSignature.audit_id == aid)).scalars().all()
        assert len(live_sigs) == 3
    finally:
        db_check.close()


def test_signature_history_rbac_and_cross_org_isolation(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    admin1_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    auditee1_hdrs = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")
    admin2_hdrs = _login(client, ids["org2_id"], "admin2", "AdminPass2!")

    aid, _ = _create_signed_and_closed_audit(client, ids, admin1_hdrs, auditee1_hdrs, "IA-ARCH-RBAC-1")
    assert (
        client.post(
            f"/api/v1/audits/{aid}/reopen",
            headers=admin1_hdrs,
            json={"reason": "RBAC and org isolation check"},
        ).status_code
        == 200
    )

    # Another organization's admin (even though they have audit_log.view) is denied (403)
    assert client.get(f"/api/v1/audits/{aid}/signature-history", headers=admin2_hdrs).status_code == 403

    # Unauthorized roles in same org (auditee, auditor, quality_manager, viewer) are denied (403)
    assert client.get(f"/api/v1/audits/{aid}/signature-history", headers=auditee1_hdrs).status_code == 403
    for uname, role_key, pwd in (
        ("hist_auditor", "auditor", "HistAud!1"),
        ("hist_qm", "quality_manager", "HistQm!1"),
        ("hist_viewer", "viewer", "HistView!1"),
    ):
        assert (
            client.post(
                "/api/v1/users",
                headers=admin1_hdrs,
                json={
                    "username": uname,
                    "display_name": f"Synthetic {uname}",
                    "email": f"{uname}@example.local",
                    "role_key": role_key,
                    "scope_mode": "all",
                    "password": pwd,
                    "scopes": [],
                },
            ).status_code
            == 201
        )
        hdrs = _login(client, ids["org1_id"], uname, pwd)
        assert client.get(f"/api/v1/audits/{aid}/signature-history", headers=hdrs).status_code == 403

    # Authorized in-scope admin succeeds
    ok = client.get(f"/api/v1/audits/{aid}/signature-history", headers=admin1_hdrs)
    assert ok.status_code == 200
    assert len(ok.json()) == 3


def test_alembic_0006_upgrade_and_downgrade_drops_only_history_table(monkeypatch, tmp_path):
    db_file = tmp_path / "alembic_0006.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", db_url)

    repo_root = Path(__file__).resolve().parents[2]
    cfg = Config(str(repo_root / "backend" / "alembic.ini"))
    cfg.set_main_option("script_location", str(repo_root / "backend" / "app" / "db" / "migrations"))

    command.upgrade(cfg, "0006_audit_signature_history")
    eng = create_engine(db_url, future=True)
    tables_at_head = set(inspect(eng).get_table_names())
    assert "audit_signature_history" in tables_at_head
    cols = {c["name"] for c in inspect(eng).get_columns("audit_signature_history")}
    assert {
        "id",
        "organization_id",
        "audit_id",
        "reopen_log_id",
        "form_code",
        "role_key",
        "signer_user_id",
        "payload_hash",
        "signed_at",
        "archived_at",
    }.issubset(cols)
    eng.dispose()

    # Downgrade one revision to 0005 -> ONLY audit_signature_history is dropped
    command.downgrade(cfg, "0005_auditors_and_certificates")
    eng2 = create_engine(db_url, future=True)
    tables_at_0005 = set(inspect(eng2).get_table_names())
    assert "audit_signature_history" not in tables_at_0005
    assert tables_at_head - tables_at_0005 == {"audit_signature_history"}
    eng2.dispose()

    # Clean upgrade back to 0006
    command.upgrade(cfg, "0006_audit_signature_history")
    eng3 = create_engine(db_url, future=True)
    assert "audit_signature_history" in set(inspect(eng3).get_table_names())
    eng3.dispose()
