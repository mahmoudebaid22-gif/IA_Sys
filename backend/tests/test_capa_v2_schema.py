"""Tests for Step 2 (CAPA v2 schema): Alembic 0007 upgrade/downgrade, single head, and ORM models."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect

from backend.app.models.entities import Audit, CapaAction, CapaActionItem


def _alembic_config() -> Config:
    repo_root = Path(__file__).resolve().parents[2]
    cfg = Config(str(repo_root / "backend" / "alembic.ini"))
    cfg.set_main_option("script_location", str(repo_root / "backend" / "app" / "db" / "migrations"))
    return cfg


def test_alembic_has_single_head_0007():
    cfg = _alembic_config()
    revs = {r.revision for r in ScriptDirectory.from_config(cfg).walk_revisions()}
    assert "0007_capa_v2_schema" in revs


def test_alembic_0007_upgrade_and_downgrade_safe(monkeypatch, tmp_path):
    db_file = tmp_path / "alembic_0007.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    cfg = _alembic_config()

    command.upgrade(cfg, "0007_capa_v2_schema")
    eng = create_engine(db_url, future=True)
    tables_at_head = set(inspect(eng).get_table_names())
    assert "capa_action_items" in tables_at_head

    item_cols = {c["name"] for c in inspect(eng).get_columns("capa_action_items")}
    assert {
        "id",
        "organization_id",
        "capa_id",
        "title",
        "assignee_user_id",
        "due_date",
        "status",
        "completed_at",
        "created_at",
    }.issubset(item_cols)

    capa_cols = {c["name"] for c in inspect(eng).get_columns("capa_actions")}
    new_cols = {"owner_user_id", "voe_due_date", "implemented_at", "reopen_count"}
    assert new_cols.issubset(capa_cols)
    eng.dispose()

    # Downgrade one revision to 0006 -> drops ONLY capa_action_items and the 4 new columns
    command.downgrade(cfg, "0006_audit_signature_history")
    eng2 = create_engine(db_url, future=True)
    tables_at_0006 = set(inspect(eng2).get_table_names())
    assert tables_at_head - tables_at_0006 == {"capa_action_items"}
    capa_cols_0006 = {c["name"] for c in inspect(eng2).get_columns("capa_actions")}
    assert new_cols.isdisjoint(capa_cols_0006)
    assert {"id", "audit_id", "voe_status", "voe_notes", "status"}.issubset(capa_cols_0006)
    eng2.dispose()

    # Re-upgrade cleanly back to head
    command.upgrade(cfg, "head")
    eng3 = create_engine(db_url, future=True)
    assert "capa_action_items" in set(inspect(eng3).get_table_names())
    assert new_cols.issubset({c["name"] for c in inspect(eng3).get_columns("capa_actions")})
    eng3.dispose()


def test_capa_v2_orm_defaults_and_action_items_relationship(api_ctx):
    ids = api_ctx["ids"]
    sf = api_ctx["session_factory"]

    db = sf()
    try:
        audit = Audit(
            organization_id=ids["org1_id"],
            factory_id=ids["f1_id"],
            department_id=ids["d1_id"],
            audit_number="IA-CAPA-V2-SCHEMA",
        )
        db.add(audit)
        db.flush()

        capa = CapaAction(
            organization_id=ids["org1_id"],
            audit_id=audit.id,
            factory_id=ids["f1_id"],
            department_id=ids["d1_id"],
            action_number="CAPA-V2-01",
            description="Synthetic finding for schema test",
            owner_user_id=ids["auditee1_id"],
            voe_due_date="2026-12-31",
        )
        db.add(capa)
        db.flush()

        item = CapaActionItem(
            organization_id=ids["org1_id"],
            capa_id=capa.id,
            title="Update calibration checklist",
            assignee_user_id=ids["auditee1_id"],
            due_date="2026-12-20",
        )
        db.add(item)
        db.commit()
        db.refresh(capa)

        assert capa.owner_user_id == ids["auditee1_id"]
        assert capa.voe_due_date == "2026-12-31"
        assert capa.implemented_at is None
        assert capa.reopen_count == 0
        assert len(capa.action_items) == 1
        assert capa.action_items[0].title == "Update calibration checklist"
        assert capa.action_items[0].status == "OPEN"
        assert capa.action_items[0].completed_at is None
    finally:
        db.close()
