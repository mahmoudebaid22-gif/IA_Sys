"""Tests for Step 4 (CAPA v2 UI & Reports): pending_verification_capas KPI and frontend v2 controls."""

from datetime import date, timedelta


def _login(client, org_id: int, username: str, password: str) -> dict[str, str]:
    r = client.post(
        "/api/v1/auth/login",
        json={"organization_id": org_id, "username": username, "password": password},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_kpis_and_dashboard_report_pending_verification_capas(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    admin_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")

    audit = client.post(
        "/api/v1/audits",
        headers=admin_hdrs,
        json={"factory_id": ids["f1_id"], "department_id": ids["d1_id"], "audit_number": "IA-V2-KPI"},
    ).json()
    aid = audit["id"]

    # CAPA 1: move through IN_PROGRESS -> PENDING_VERIFICATION
    c1 = client.post(
        "/api/v1/capa-actions",
        headers=admin_hdrs,
        json={"audit_id": aid, "action_number": "CAPA-KPI-1", "description": "Finding 1"},
    ).json()
    client.patch(f"/api/v1/capa-actions/{c1['id']}", headers=admin_hdrs, json={"root_cause": "Root cause 1"})
    it = client.post(
        f"/api/v1/capa-actions/{c1['id']}/items",
        headers=admin_hdrs,
        json={"title": "Fix step 1"},
    ).json()
    assert client.post(f"/api/v1/capa-actions/{c1['id']}/approve-plan", headers=admin_hdrs).status_code == 200
    assert client.patch(f"/api/v1/capa-actions/{c1['id']}/items/{it['id']}", headers=admin_hdrs, json={"status": "DONE"}).status_code == 200
    future_date = (date.today() + timedelta(days=30)).isoformat()
    assert (
        client.post(
            f"/api/v1/capa-actions/{c1['id']}/complete-execution",
            headers=admin_hdrs,
            json={"voe_due_date": future_date},
        ).status_code
        == 200
    )

    # CAPA 2: remains OPEN
    client.post(
        "/api/v1/capa-actions",
        headers=admin_hdrs,
        json={"audit_id": aid, "action_number": "CAPA-KPI-2", "description": "Finding 2"},
    )

    kpis = client.get("/api/v1/reports/kpis", headers=admin_hdrs).json()
    assert kpis["pending_verification_capas"] == 1
    assert kpis["open_capas"] == 2
    assert kpis["closed_capas"] == 0

    dash = client.get("/api/v1/reports/dashboard?include_drafts=true", headers=admin_hdrs).json()
    assert dash["kpis"]["pending_verification_capas"] == 1

    # Verify EFFECTIVE and close CAPA 1 -> pending_verification_capas drops to 0, closed_capas becomes 1
    assert (
        client.post(
            f"/api/v1/capa-actions/{c1['id']}/verify",
            headers=admin_hdrs,
            json={"voe_status": "EFFECTIVE", "voe_notes": "Verified effective during follow-up review"},
        ).status_code
        == 200
    )
    assert client.post(f"/api/v1/capa-actions/{c1['id']}/close", headers=admin_hdrs).status_code == 200

    kpis_after = client.get("/api/v1/reports/kpis", headers=admin_hdrs).json()
    assert kpis_after["pending_verification_capas"] == 0
    assert kpis_after["closed_capas"] == 1
    assert kpis_after["open_capas"] == 1


def test_portal_capa_ui_wired_to_v2_verify_close_and_arabic_states(api_ctx):
    client = api_ctx["client"]
    js = client.get("/portal/app.js").text

    assert "/capa-actions/${c.id}/verify" in js
    assert "/capa-actions/${c.id}/close" in js
    assert "/capa-actions/${c.id}/approve-plan" in js
    assert "/capa-actions/${c.id}/complete-execution" in js
    assert "/capa-actions/${c.id}/items" in js
    assert "تم التنفيذ - بانتظار التحقق" in js
    assert "مغلق - فعّال" in js
    assert "معاد فتحه" in js
    assert 'voe_status: "EFFECTIVE"' not in js
