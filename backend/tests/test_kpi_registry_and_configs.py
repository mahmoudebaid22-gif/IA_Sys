"""Step A tests for Dynamic KPI Catalog, Metric Registry, Saved Filter Cards & Alembic 0008."""

from datetime import date, timedelta
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect

from backend.tests.conftest import complete_required_signatures


def _alembic_config() -> Config:
    repo_root = Path(__file__).resolve().parents[2]
    cfg = Config(str(repo_root / "backend" / "alembic.ini"))
    cfg.set_main_option("script_location", str(repo_root / "backend" / "app" / "db" / "migrations"))
    return cfg


def _login(client, org_id: int, username: str, password: str) -> dict[str, str]:
    resp = client.post(
        "/api/v1/auth/login",
        json={"organization_id": org_id, "username": username, "password": password},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_alembic_0008_single_head_and_upgrade_downgrade(monkeypatch, tmp_path):
    cfg = _alembic_config()
    heads = ScriptDirectory.from_config(cfg).get_heads()
    assert heads == ["0008_dashboard_kpi_configs"]

    db_file = tmp_path / "alembic_0008.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", db_url)

    command.upgrade(cfg, "head")
    eng = create_engine(db_url, future=True)
    tables = set(inspect(eng).get_table_names())
    assert "dashboard_kpi_configs" in tables
    cols = {c["name"] for c in inspect(eng).get_columns("dashboard_kpi_configs")}
    assert {
        "id",
        "organization_id",
        "metric_key",
        "custom_title_ar",
        "custom_title_en",
        "is_visible",
        "display_order",
        "green_threshold",
        "yellow_threshold",
        "filters_json",
        "updated_by_user_id",
        "updated_at",
    }.issubset(cols)
    eng.dispose()

    command.downgrade(cfg, "0007_capa_v2_schema")
    eng2 = create_engine(db_url, future=True)
    assert "dashboard_kpi_configs" not in set(inspect(eng2).get_table_names())
    eng2.dispose()

    command.upgrade(cfg, "head")
    eng3 = create_engine(db_url, future=True)
    assert "dashboard_kpi_configs" in set(inspect(eng3).get_table_names())
    eng3.dispose()


def test_kpi_catalog_default_seeding_and_zero_denominator_neutral_cards(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    admin1 = _login(client, ids["org1_id"], "admin1", "AdminPass1!")

    cat = client.get("/api/v1/dashboard-kpis/catalog", headers=admin1)
    assert cat.status_code == 200, cat.text
    metrics = cat.json()
    assert len(metrics) == 13
    assert sum(1 for m in metrics if m["default_visible"]) == 8
    assert sum(1 for m in metrics if not m["default_visible"]) == 5

    # Default seeding creates 13 configs (8 visible, 5 hidden)
    cfgs = client.get("/api/v1/dashboard-kpis/configs", headers=admin1)
    assert cfgs.status_code == 200, cfgs.text
    rows = cfgs.json()
    assert len(rows) == 13
    assert sum(1 for r in rows if r["is_visible"]) == 8

    # Fresh org dashboard returns the 8 visible dynamic KPI cards — all null & neutral
    dash = client.get("/api/v1/reports/dashboard", headers=admin1).json()
    cards = dash["dynamic_kpi_cards"]
    assert len(cards) == 8
    for c in cards:
        assert c["value"] is None, f"Expected None on empty org for {c['metric_key']}, got {c['value']}"
        assert c["status_color"] == "neutral", f"Expected neutral on empty org for {c['metric_key']}"


def test_kpi_metrics_accuracy_clause_trim_repeat_findings_and_saved_filter_cards(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    admin1 = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    auditee1 = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")

    # 1. Create a plan on F1 and add 2 plan items (1 on-time COMPLETED, 1 PLANNED)
    plan = client.post(
        "/api/v1/audit-plans",
        headers=admin1,
        json={"factory_id": ids["f1_id"], "year": 2026, "quarter": "Q1"},
    ).json()
    pi1 = client.post(
        f"/api/v1/audit-plans/{plan['id']}/items",
        headers=admin1,
        json={
            "department_id": ids["d1_id"],
            "auditor_name": "Auditor A",
            "audit_number": "IA-REG-01",
            "planned_date": "2026-03-10",
        },
    )
    assert pi1.status_code == 201, pi1.text
    pi1_patch = client.patch(
        f"/api/v1/audit-plans/{plan['id']}/items/{pi1.json()['id']}",
        headers=admin1,
        json={"status": "COMPLETED", "actual_date": "2026-03-09"},
    )
    assert pi1_patch.status_code == 200, pi1_patch.text
    pi2 = client.post(
        f"/api/v1/audit-plans/{plan['id']}/items",
        headers=admin1,
        json={
            "department_id": ids["d1_id"],
            "auditor_name": "Auditor A",
            "audit_number": "IA-REG-02",
            "planned_date": "2026-03-20",
            "status": "PLANNED",
        },
    )
    assert pi2.status_code == 201, pi2.text

    # 2. Checklist template with clause 7.1.5 (with trailing space to test TRIM), 8.5.1, and blank clause
    tpl = client.post(
        "/api/v1/checklist-templates",
        headers=admin1,
        json={
            "factory_id": ids["f1_id"],
            "department_id": ids["d1_id"],
            "title": "ISO 9001 Coverage",
            "items": [
                {"clause_ref": " 7.1.5 ", "question": "Calibration?", "sort_order": 1},
                {"clause_ref": "8.5.1", "question": "Production control?", "sort_order": 2},
                {"clause_ref": "   ", "question": "Blank clause ignored", "sort_order": 3},
            ],
        },
    ).json()
    it_715, it_851, it_blank = tpl["items"][0]["id"], tpl["items"][1]["id"], tpl["items"][2]["id"]

    # 3. Create 2 closed audits in F1/D1 so clause 7.1.5 repeats as NON_COMPLIANT across 2 audits!
    a1 = client.post(
        "/api/v1/audits",
        headers=admin1,
        json={"factory_id": ids["f1_id"], "department_id": ids["d1_id"], "plan_id": plan["id"], "audit_number": "IA-REG-01"},
    ).json()
    a2 = client.post(
        "/api/v1/audits",
        headers=admin1,
        json={"factory_id": ids["f1_id"], "department_id": ids["d1_id"], "plan_id": plan["id"], "audit_number": "IA-REG-02"},
    ).json()
    for aid, act_num in [(a1["id"], "CAPA-R1"), (a2["id"], "CAPA-R2")]:
        client.post(
            f"/api/v1/audits/{aid}/checklist-responses",
            headers=admin1,
            json={"checklist_item_id": it_715, "result": "NON_COMPLIANT", "evidence_note": "Out of cal", "action_number": act_num},
        )
        client.post(
            f"/api/v1/audits/{aid}/checklist-responses",
            headers=admin1,
            json={"checklist_item_id": it_blank, "result": "NON_COMPLIANT", "evidence_note": "Blank", "action_number": "X"},
        )
        complete_required_signatures(client, ids["org1_id"], aid, admin1, auditee1)
        assert client.post(f"/api/v1/audits/{aid}/close", headers=admin1).status_code == 200
    # Mark 8.5.1 as NOT_APPLICABLE on a1 (excluded from compliance denominator)
    # Create 1 overdue CAPA on F1 and 1 non-overdue CAPA on F2 (closed audit on F2)
    a_f2 = client.post(
        "/api/v1/audits",
        headers=admin1,
        json={"factory_id": ids["f2_id"], "department_id": ids["d2_id"], "audit_number": "IA-F2-01"},
    ).json()
    past_due = (date.today() - timedelta(days=5)).isoformat()
    future_due = (date.today() + timedelta(days=15)).isoformat()
    client.post(
        "/api/v1/capa-actions",
        headers=admin1,
        json={"audit_id": a1["id"], "action_number": "CAPA-R1", "description": "Overdue on F1", "due_date": past_due},
    )
    client.post(
        "/api/v1/capa-actions",
        headers=admin1,
        json={"audit_id": a_f2["id"], "action_number": "CAPA-F2-1", "description": "On track F2", "due_date": future_due},
    )

    # 4. Create 2 auditors (1 valid cert, 1 expired cert -> 50% qualification validity)
    aud_ok = client.post(
        "/api/v1/auditors",
        headers=admin1,
        json={"factory_id": ids["f1_id"], "full_name": "Valid Auditor", "qualification_status": "مؤهل"},
    ).json()
    aud_exp = client.post(
        "/api/v1/auditors",
        headers=admin1,
        json={"factory_id": ids["f1_id"], "full_name": "Expired Auditor", "qualification_status": "مؤهل"},
    ).json()
    client.post(
        f"/api/v1/auditors/{aud_ok['id']}/certificates",
        headers=admin1,
        data={"cert_title": "ISO 9001", "expiry_date": future_due},
    )
    client.post(
        f"/api/v1/auditors/{aud_exp['id']}/certificates",
        headers=admin1,
        data={"cert_title": "ISO 9001", "expiry_date": past_due},
    )

    # Enable all 13 metrics so we can inspect them on dashboard
    cfgs = client.get("/api/v1/dashboard-kpis/configs", headers=admin1).json()
    for c in cfgs:
        c["is_visible"] = True
    upd = client.put("/api/v1/dashboard-kpis/configs", headers=admin1, json={"configs": cfgs})
    assert upd.status_code == 200, upd.text

    dash = client.get("/api/v1/reports/dashboard", headers=admin1).json()
    by_key = {c["metric_key"]: c for c in dash["dynamic_kpi_cards"]}

    assert by_key["audit_plan_completion_rate"]["value"] == 50.0  # 1/2
    assert by_key["audit_on_time_rate"]["value"] == 100.0  # 1/1
    assert by_key["iso_clause_coverage_rate"]["value"] == 50.0  # 7.1.5 covered out of {7.1.5, 8.5.1}; blank ignored
    assert by_key["repeat_findings_rate"]["value"] == 100.0  # 7.1.5 repeated across 2 audits in D1; blank ignored
    assert by_key["overdue_capa_rate"]["value"] == 50.0  # 1 overdue out of 2 open active CAPAs
    assert by_key["overdue_capa_rate"]["status_color"] == "red"
    assert by_key["auditor_qualification_validity_rate"]["value"] == 50.0  # 1 valid out of 2

    # 5. Saved Filter KPI Card: clone overdue_capa_rate pinned to F2 (0% overdue -> green!)
    created = client.post(
        "/api/v1/dashboard-kpis/configs",
        headers=admin1,
        json={
            "metric_key": "overdue_capa_rate",
            "custom_title_ar": "تأخير CAPA — مصنع 2",
            "custom_title_en": "Overdue CAPA — F2",
            "is_visible": True,
            "display_order": 99,
            "green_threshold": 0.0,
            "yellow_threshold": 5.0,
            "filters": {"factory_id": ids["f2_id"]},
        },
    )
    assert created.status_code == 201, created.text
    saved_id = created.json()["id"]

    # Even when global filter is factory_id=F1, the saved card's factory_id=F2 takes precedence!
    dash_f1 = client.get(f"/api/v1/reports/dashboard?factory_id={ids['f1_id']}", headers=admin1).json()
    saved_card = next(c for c in dash_f1["dynamic_kpi_cards"] if c["config_id"] == saved_id)
    assert saved_card["title_ar"] == "تأخير CAPA — مصنع 2"
    assert saved_card["value"] == 0.0
    assert saved_card["status_color"] == "green"

    # Auditee1 scoped ONLY to F1/D1 must NOT leak F2 data via the saved F2 card (fail-closed -> None/neutral)
    dash_auditee = client.get("/api/v1/reports/dashboard", headers=auditee1).json()
    saved_for_auditee = next(c for c in dash_auditee["dynamic_kpi_cards"] if c["config_id"] == saved_id)
    assert saved_for_auditee["value"] is None
    assert saved_for_auditee["status_color"] == "neutral"

    # Auditee cannot mutate configs (403)
    assert client.delete(f"/api/v1/dashboard-kpis/configs/{saved_id}", headers=auditee1).status_code == 403
    # Admin can delete saved card
    assert client.delete(f"/api/v1/dashboard-kpis/configs/{saved_id}", headers=admin1).status_code == 200
