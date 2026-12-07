import os
import tempfile
import threading
import pytest

import auth
import database as db
from utils import check_audit_workflow_state


@pytest.fixture()
def synthetic_db(monkeypatch):
    """Create an isolated temporary SQLite DB with synthetic data only."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp_path = tmp.name
    tmp.close()

    monkeypatch.setenv("AUDIT_DB_PATH", tmp_path)
    db.ensure_tables(force=True)
    yield tmp_path

    for ext in ("", "-wal", "-shm"):
        p = tmp_path + ext
        if os.path.exists(p):
            try:
                os.remove(p)
            except OSError:
                pass


def test_schema_pragmas_and_optimistic_lock_columns(synthetic_db):
    conn = db.get_conn()
    try:
        jm = conn.execute("PRAGMA journal_mode").fetchone()[0]
        bt = conn.execute("PRAGMA busy_timeout").fetchone()[0]
        cols = {r[1] for r in conn.execute("PRAGMA table_info(audit_headers)").fetchall()}
        assert str(jm).lower() == "wal"
        assert int(bt) == 30000
        assert "updated_at" in cols
        assert "updated_by" in cols
    finally:
        conn.close()


def test_role_permissions_and_user_overrides(synthetic_db):
    conn = db.get_conn()
    try:
        conn.execute(
            """
            INSERT INTO users_sign (username, full_name, role, is_active, pin_pbkdf2)
            VALUES (?, ?, ?, 1, ?)
            """,
            ("syn_auditor", "Synthetic Auditor", "auditor", db.hash_pin_pbkdf2("1234")),
        )
        conn.commit()
        uid = conn.execute("SELECT id FROM users_sign WHERE username = 'syn_auditor'").fetchone()["id"]

        eff_before, ov_before = auth.get_user_effective_permissions(conn, uid, "auditor")
        assert eff_before["exec_audit"] is True
        assert eff_before["manage_users"] is False
        assert ov_before == {}

        desired = dict(eff_before)
        desired["export_mrm"] = True
        desired["exec_audit"] = False
        ov_count = auth.save_user_permissions(conn, uid, "auditor", desired, updated_by="syn_admin")
        conn.commit()
        assert ov_count == 2

        eff_after, ov_after = auth.get_user_effective_permissions(conn, uid, "auditor")
        assert eff_after["export_mrm"] is True
        assert eff_after["exec_audit"] is False
        assert ov_after == {"export_mrm": True, "exec_audit": False}
    finally:
        conn.close()


def test_pin_lockout_after_max_failed_attempts(synthetic_db):
    conn = db.get_conn()
    try:
        conn.execute(
            """
            INSERT INTO users_sign (username, full_name, role, is_active, pin_pbkdf2, failed_attempts)
            VALUES (?, ?, ?, 1, ?, 0)
            """,
            ("syn_lock_user", "Synthetic Lock User", "auditor", db.hash_pin_pbkdf2("9999")),
        )
        conn.commit()
        uid = conn.execute("SELECT id FROM users_sign WHERE username = 'syn_lock_user'").fetchone()["id"]

        # Valid login works cleanly
        ok, user_dict, err = db.verify_pin_with_lockout(uid, "9999", conn=conn)
        assert ok is True and err == "" and user_dict["username"] == "syn_lock_user"

        # 3 failed attempts trigger lockout
        for _ in range(db.MAX_PIN_ATTEMPTS):
            ok, _, err = db.verify_pin_with_lockout(uid, "0000", conn=conn)
            assert ok is False

        # Even the correct PIN is blocked while locked
        ok, _, err = db.verify_pin_with_lockout(uid, "9999", conn=conn)
        assert ok is False
        assert "قفل" in err
    finally:
        conn.close()


def test_workflow_state_and_concurrent_writes(synthetic_db):
    conn = db.get_conn()
    try:
        assert check_audit_workflow_state(conn, "SYN-UK-1") == "NOT_FOUND"
        conn.execute(
            "INSERT INTO audit_headers (unique_key, factory, department, workflow_status) VALUES (?, ?, ?, ?)",
            ("SYN-UK-1", "Site-Alpha", "QA", "OPEN"),
        )
        conn.commit()
        assert check_audit_workflow_state(conn, "SYN-UK-1") == "OPEN"

        conn.execute("UPDATE audit_headers SET workflow_status = 'CLOSE' WHERE unique_key = ?", ("SYN-UK-1",))
        conn.commit()
        assert check_audit_workflow_state(conn, "SYN-UK-1") == "CLOSE"
    finally:
        conn.close()

    errors = []

    def _worker(idx: int):
        c = db.get_conn()
        try:
            for step in range(4):
                db.run_write_with_retry(
                    lambda: (
                        c.execute(
                            "INSERT OR REPLACE INTO app_config (cfg_key, cfg_value) VALUES (?, ?)",
                            (f"syn_k_{idx}_{step}", str(idx)),
                        ),
                        c.commit(),
                    )
                )
        except Exception as ex:
            errors.append(str(ex))
        finally:
            c.close()

    threads = [threading.Thread(target=_worker, args=(i,)) for i in range(15)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
