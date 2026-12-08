def _login(client, org_id: int, username: str, password: str) -> dict[str, str]:
    resp = client.post(
        "/api/v1/auth/login",
        json={"organization_id": org_id, "username": username, "password": password},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_management_review_pack_kpis_and_strict_scope(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    admin1_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    auditee1_hdrs = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")
    admin2_hdrs = _login(client, ids["org2_id"], "admin2", "AdminPass2!")

    # Create audits in F1/D1 and F2/D2
    a1 = client.post(
        "/api/v1/audits",
        headers=admin1_hdrs,
        json={"factory_id": ids["f1_id"], "department_id": ids["d1_id"], "audit_number": "IA-MR-1", "summary_notes": "مراجعة الإنتاج"},
    ).json()
    client.post(
        "/api/v1/audits",
        headers=admin1_hdrs,
        json={"factory_id": ids["f2_id"], "department_id": ids["d2_id"], "audit_number": "IA-MR-2"},
    )

    # Create 2 CAPAs on a1: close 1, cancel 1 -> active_capas=1, closed_capas=1 => capa_closure_pct=100.0
    c1 = client.post(
        "/api/v1/capa-actions",
        headers=admin1_hdrs,
        json={"audit_id": a1["id"], "action_number": "CAPA-MR-1", "description": "Finding 1"},
    ).json()
    c2 = client.post(
        "/api/v1/capa-actions",
        headers=admin1_hdrs,
        json={"audit_id": a1["id"], "action_number": "CAPA-MR-2", "description": "Duplicate"},
    ).json()
    assert (
        client.post(
            f"/api/v1/capa-actions/{c1['id']}/verify",
            headers=admin1_hdrs,
            json={"voe_status": "EFFECTIVE", "voe_notes": "Verified effective for management review"},
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/v1/capa-actions/{c1['id']}",
            headers=admin1_hdrs,
            json={"root_cause": "RC1", "corrective_action": "CA1", "status": "CLOSED"},
        ).status_code
        == 200
    )
    assert client.patch(f"/api/v1/capa-actions/{c2['id']}", headers=admin1_hdrs, json={"status": "CANCELLED"}).status_code == 200

    # Admin1 sees both factories in management review
    mr_admin1 = client.get("/api/v1/reports/management-review", headers=admin1_hdrs)
    assert mr_admin1.status_code == 200
    body = mr_admin1.json()
    assert len(body["by_factory"]) == 2
    assert body["kpis"]["closed_capas"] == 1
    assert body["kpis"]["cancelled_capas"] == 1
    assert body["kpis"]["open_capas"] == 0
    assert body["kpis"]["capa_closure_pct"] == 100.0

    # Auditee1 scoped to F1/D1 sees ONLY F1 (never F2)
    mr_auditee1 = client.get("/api/v1/reports/management-review", headers=auditee1_hdrs).json()
    assert [f["factory_id"] for f in mr_auditee1["by_factory"]] == [ids["f1_id"]]

    # Printable A4 Management Review HTML is RTL and strictly scoped
    pr_auditee = client.get("/api/v1/reports/management-review/print", headers=auditee1_hdrs)
    assert pr_auditee.status_code == 200
    assert 'dir="rtl"' in pr_auditee.text
    assert "Alpha Plant" in pr_auditee.text
    assert "Beta Plant" not in pr_auditee.text

    # Org2 admin sees 0 Org1 factories
    mr_admin2 = client.get("/api/v1/reports/management-review", headers=admin2_hdrs).json()
    assert all(f["factory_id"] == ids["f_org2_id"] for f in mr_admin2["by_factory"])


def test_csv_export_neutralizes_formula_injection_and_preserves_arabic(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    admin1_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")

    client.post(
        "/api/v1/audits",
        headers=admin1_hdrs,
        json={
            "factory_id": ids["f1_id"],
            "department_id": ids["d1_id"],
            "audit_number": "=CMD|'/C calc'!A0",
            "summary_notes": "+SUM(A1:A5) ملاحظة عربية",
        },
    )

    resp = client.get("/api/v1/reports/audits-export.csv", headers=admin1_hdrs)
    assert resp.status_code == 200
    assert resp.content.startswith(b"\xef\xbb\xbf")
    text = resp.content.decode("utf-8-sig")
    assert "'=CMD" in text
    assert "'+SUM(A1:A5)" in text
    assert "ملاحظة عربية" in text


def test_portal_accessibility_and_management_review_wiring(api_ctx):
    client = api_ctx["client"]
    html = client.get("/portal/").text
    js = client.get("/portal/app.js").text
    assert 'role="tablist"' in html
    assert 'aria-live="polite"' in html
    assert 'id="mgmt-review-btn"' in html
    assert "/api/v1/reports/management-review/print" in js
    assert "root_cause" in js and "corrective_action" in js
