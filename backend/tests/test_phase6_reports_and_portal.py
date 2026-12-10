from scripts.seed_synthetic_backend import seed_synthetic_data


from backend.tests.conftest import complete_required_signatures


def _login(client, org_id: int, username: str, password: str) -> dict[str, str]:
    resp = client.post(
        "/api/v1/auth/login",
        json={"organization_id": org_id, "username": username, "password": password},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_kpis_and_csv_export_strictly_scoped(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]

    admin1_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    auditee1_hdrs = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")
    admin2_hdrs = _login(client, ids["org2_id"], "admin2", "AdminPass2!")

    # Create 2 audits in Org1 (one in F1/D1, one in F2/D2)
    a1 = client.post(
        "/api/v1/audits",
        headers=admin1_hdrs,
        json={"factory_id": ids["f1_id"], "department_id": ids["d1_id"], "audit_number": "IA-KPI-1"},
    ).json()
    client.post(
        "/api/v1/audits",
        headers=admin1_hdrs,
        json={"factory_id": ids["f2_id"], "department_id": ids["d2_id"], "audit_number": "IA-KPI-2"},
    )
    # Sign & close a1
    complete_required_signatures(client, ids["org1_id"], a1["id"], admin1_hdrs, auditee1_hdrs)
    assert client.post(f"/api/v1/audits/{a1['id']}/close", headers=admin1_hdrs).status_code == 200

    # Default KPIs exclude DRAFT audits (1 closed / 1 active = 100.0%, draft_audits=1)
    k_admin1_default = client.get("/api/v1/reports/kpis", headers=admin1_hdrs).json()
    assert k_admin1_default["total_audits"] == 1
    assert k_admin1_default["draft_audits"] == 1
    assert k_admin1_default["closed_audits"] == 1
    assert k_admin1_default["audit_completion_pct"] == 100.0

    # With include_drafts=true, Org1 admin sees both audits (1 closed / 2 total = 50.0%)
    k_admin1 = client.get("/api/v1/reports/kpis?include_drafts=true", headers=admin1_hdrs).json()
    assert k_admin1["total_audits"] == 2
    assert k_admin1["closed_audits"] == 1
    assert k_admin1["audit_completion_pct"] == 50.0

    # Auditee1 scoped to F1/D1 sees ONLY a1 (1 closed / 1 total = 100.0%)
    k_auditee1 = client.get("/api/v1/reports/kpis", headers=auditee1_hdrs).json()
    assert k_auditee1["total_audits"] == 1
    assert k_auditee1["closed_audits"] == 1
    assert k_auditee1["audit_completion_pct"] == 100.0

    # Org2 admin sees 0 audits from Org1
    k_admin2 = client.get("/api/v1/reports/kpis", headers=admin2_hdrs).json()
    assert k_admin2["total_audits"] == 0

    # CSV export for auditee1 contains ONLY IA-KPI-1 and UTF-8 BOM
    csv_resp = client.get("/api/v1/reports/audits-export.csv", headers=auditee1_hdrs)
    assert csv_resp.status_code == 200
    assert csv_resp.content.startswith(b"\xef\xbb\xbf")
    csv_text = csv_resp.content.decode("utf-8-sig")
    assert "IA-KPI-1" in csv_text
    assert "IA-KPI-2" not in csv_text


def test_portal_static_assets_served(api_ctx):
    client = api_ctx["client"]
    idx = client.get("/portal/")
    js = client.get("/portal/app.js")
    css = client.get("/portal/styles.css")
    assert idx.status_code == 200 and 'dir="rtl"' in idx.text
    assert js.status_code == 200 and "/api/v1/auth/login" in js.text
    assert css.status_code == 200 and "--primary" in css.text


def test_synthetic_seeder_idempotent(tmp_path):
    db_url = f"sqlite:///{(tmp_path / 'seed_demo.db').as_posix()}"
    r1 = seed_synthetic_data(db_url)
    r2 = seed_synthetic_data(db_url)
    assert r1 == r2
