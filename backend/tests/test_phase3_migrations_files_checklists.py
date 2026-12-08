import os
import sqlite3
import tempfile
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from backend.app.db.session import Base
from backend.app.services.storage import LocalFilesystemStorage, get_storage_adapter
from scripts.migrate_sqlite_to_backend import run_migration

VALID_PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
VALID_PDF_BYTES = b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n%%EOF\n"


from backend.tests.conftest import complete_required_signatures


def _login(client, org_id: int, username: str, password: str) -> dict[str, str]:
    resp = client.post(
        "/api/v1/auth/login",
        json={"organization_id": org_id, "username": username, "password": password},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_alembic_upgrade_downgrade_roundtrip(monkeypatch, tmp_path):
    test_pg_url = os.environ.get("TEST_DATABASE_URL", "").strip()
    if test_pg_url:
        db_url = test_pg_url
        prep_eng = create_engine(db_url, future=True)
        Base.metadata.drop_all(bind=prep_eng)
        with prep_eng.begin() as conn:
            conn.execute(text("DROP TABLE IF EXISTS alembic_version"))
        prep_eng.dispose()
    else:
        db_file = tmp_path / "alembic_test.db"
        db_url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", db_url)

    repo_root = Path(__file__).resolve().parents[2]
    alembic_ini = repo_root / "backend" / "alembic.ini"
    cfg = Config(str(alembic_ini))
    cfg.set_main_option("script_location", str(repo_root / "backend" / "app" / "db" / "migrations"))

    command.upgrade(cfg, "head")
    eng = create_engine(db_url, future=True)
    tables_up = set(inspect(eng).get_table_names())
    assert {"organizations", "factories", "departments", "users", "audits", "checklist_templates", "audit_responses", "stored_files"}.issubset(tables_up)
    eng.dispose()

    command.downgrade(cfg, "base")
    eng2 = create_engine(db_url, future=True)
    tables_down = set(inspect(eng2).get_table_names())
    assert "audits" not in tables_down
    eng2.dispose()

    command.upgrade(cfg, "head")
    eng3 = create_engine(db_url, future=True)
    assert "stored_files" in set(inspect(eng3).get_table_names())
    eng3.dispose()


def test_checklist_templates_and_frozen_responses_after_close(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    admin_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")

    tpl_resp = client.post(
        "/api/v1/checklist-templates",
        headers=admin_hdrs,
        json={
            "factory_id": ids["f1_id"],
            "department_id": ids["d1_id"],
            "title": "ISO 9001 Production Checklist",
            "items": [
                {"clause_ref": "7.1.5", "question": "Are gauges calibrated?", "sort_order": 1},
                {"clause_ref": "8.5.1", "question": "Are work instructions controlled?", "sort_order": 2},
            ],
        },
    )
    assert tpl_resp.status_code == 201
    item_id = tpl_resp.json()["items"][0]["id"]

    audit = client.post(
        "/api/v1/audits",
        headers=admin_hdrs,
        json={"factory_id": ids["f1_id"], "department_id": ids["d1_id"], "audit_number": "IA-CHK-1"},
    ).json()
    aid = audit["id"]

    r1 = client.post(
        f"/api/v1/audits/{aid}/checklist-responses",
        headers=admin_hdrs,
        json={"checklist_item_id": item_id, "result": "NON_COMPLIANT", "evidence_note": "Gauge overdue", "action_number": "NC-01"},
    )
    assert r1.status_code == 201 and r1.json()["result"] == "NON_COMPLIANT"

    # Sign & close audit
    auditee_hdrs = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")
    assert client.post(f"/api/v1/audits/{aid}/signatures", headers=auditee_hdrs, json={"form_code": "IMP-IA-F03", "role_key": "auditee"}).status_code == 201
    complete_required_signatures(client, ids["org1_id"], aid, admin_hdrs, auditee_hdrs)
    assert client.post(f"/api/v1/audits/{aid}/close", headers=admin_hdrs).status_code == 200

    # Post-close response modification is rejected
    r_after = client.post(
        f"/api/v1/audits/{aid}/checklist-responses",
        headers=admin_hdrs,
        json={"checklist_item_id": item_id, "result": "COMPLIANT", "evidence_note": "Attempted tamper"},
    )
    assert r_after.status_code == 409


def test_file_upload_magic_bytes_and_scoped_download(api_ctx, tmp_path):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    storage = LocalFilesystemStorage(root_dir=str(tmp_path / "objects"))
    client.app.dependency_overrides[get_storage_adapter] = lambda: storage

    admin1_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    auditee1_hdrs = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")
    admin2_hdrs = _login(client, ids["org2_id"], "admin2", "AdminPass2!")

    a1 = client.post(
        "/api/v1/audits",
        headers=admin1_hdrs,
        json={"factory_id": ids["f1_id"], "department_id": ids["d1_id"], "audit_number": "IA-P3-F1"},
    ).json()
    a2 = client.post(
        "/api/v1/audits",
        headers=admin1_hdrs,
        json={"factory_id": ids["f2_id"], "department_id": ids["d2_id"], "audit_number": "IA-P3-F2"},
    ).json()

    # Spoofed .png with invalid magic bytes must be rejected
    bad = client.post(
        "/api/v1/files/upload",
        headers=admin1_hdrs,
        data={"factory_id": str(ids["f1_id"]), "department_id": str(ids["d1_id"]), "entity_type": "audit", "entity_id": str(a1["id"])},
        files={"file": ("malware.png", b"MZ-NOT-A-PNG", "image/png")},
    )
    assert bad.status_code == 400

    # Valid PNG upload succeeds
    up = client.post(
        "/api/v1/files/upload",
        headers=admin1_hdrs,
        data={"factory_id": str(ids["f1_id"]), "department_id": str(ids["d1_id"]), "entity_type": "audit", "entity_id": str(a1["id"])},
        files={"file": ("evidence.png", VALID_PNG_BYTES, "image/png")},
    )
    assert up.status_code == 201
    fid = up.json()["id"]
    assert len(up.json()["sha256_checksum"]) == 64

    # In-scope auditee can download
    dl_ok = client.get(f"/api/v1/files/{fid}/download", headers=auditee1_hdrs)
    assert dl_ok.status_code == 200 and dl_ok.content == VALID_PNG_BYTES

    # Cross-org admin is blocked (IDOR prevented)
    dl_idor = client.get(f"/api/v1/files/{fid}/download", headers=admin2_hdrs)
    assert dl_idor.status_code == 403

    # Upload in F2/D2 is blocked for auditee1 (scoped only to F1/D1)
    up_f2 = client.post(
        "/api/v1/files/upload",
        headers=admin1_hdrs,
        data={"factory_id": str(ids["f2_id"]), "department_id": str(ids["d2_id"]), "entity_type": "audit", "entity_id": str(a2["id"])},
        files={"file": ("cert.pdf", VALID_PDF_BYTES, "application/pdf")},
    )
    assert up_f2.status_code == 201
    assert client.get(f"/api/v1/files/{up_f2.json()['id']}/download", headers=auditee1_hdrs).status_code == 403


def test_legacy_migration_dry_run_and_idempotent_apply(tmp_path):
    src_db = tmp_path / "legacy_synthetic.db"
    dst_db = tmp_path / "target_enterprise.db"

    conn = sqlite3.connect(str(src_db))
    conn.executescript(
        """
        CREATE TABLE factories_master (factory_code TEXT, factory_name TEXT, is_active INTEGER);
        CREATE TABLE departments_master (factory TEXT, department TEXT);
        CREATE TABLE audit_plans_master (factory TEXT, plan_year INTEGER, plan_quarter TEXT, plan_status TEXT);
        CREATE TABLE audit_headers (unique_key TEXT, factory TEXT, department TEXT, audit_number TEXT, workflow_status TEXT, checklist_notes TEXT);

        INSERT INTO factories_master VALUES ('SYN-1', 'Alpha Site', 1);
        INSERT INTO departments_master VALUES ('Alpha Site', 'Quality');
        INSERT INTO audit_plans_master VALUES ('Alpha Site', 2026, 'الربع الثالث (Q3)', 'APPROVED');
        INSERT INTO audit_headers VALUES ('UK-1', 'Alpha Site', 'Quality', 'IA-101', 'CLOSE', 'Synthetic closed note');
        """
    )
    conn.commit()
    conn.close()

    target_url = f"sqlite:///{dst_db.as_posix()}"

    # 1. Dry-run reads counts but inserts nothing
    dry = run_migration(str(src_db), target_url, org_name="Synthetic Corp", dry_run=True)
    assert dry.dry_run is True
    assert dry.factories_read == 1 and dry.factories_inserted == 0
    assert dry.audits_read == 1 and dry.audits_inserted == 0

    # 2. Apply writes records
    applied = run_migration(str(src_db), target_url, org_name="Synthetic Corp", dry_run=False)
    assert applied.factories_inserted == 1
    assert applied.departments_inserted == 1
    assert applied.plans_inserted == 1
    assert applied.audits_inserted == 1

    # 3. Re-running apply is idempotent (0 duplicate inserts)
    rerun = run_migration(str(src_db), target_url, org_name="Synthetic Corp", dry_run=False)
    assert rerun.factories_inserted == 0
    assert rerun.departments_inserted == 0
    assert rerun.plans_inserted == 0
    assert rerun.audits_inserted == 0
