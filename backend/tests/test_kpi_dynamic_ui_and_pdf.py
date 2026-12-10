"""Step B tests: Dynamic KPI Cards in Dashboard UI, Customization Modal, and A4 Management Review PDF."""

from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
INDEX_HTML = REPO_ROOT / "frontend" / "index.html"
STYLES_CSS = REPO_ROOT / "frontend" / "styles.css"
APP_JS = REPO_ROOT / "frontend" / "app.js"


def _login(client, org_id: int, username: str, password: str) -> dict[str, str]:
    resp = client.post(
        "/api/v1/auth/login",
        json={"organization_id": org_id, "username": username, "password": password},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_management_review_pdf_reads_dynamic_kpi_cards_and_custom_saved_cards(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    admin1 = _login(client, ids["org1_id"], "admin1", "AdminPass1!")

    # Create a custom Saved Filter KPI Card
    created = client.post(
        "/api/v1/dashboard-kpis/configs",
        headers=admin1,
        json={
            "metric_key": "overdue_capa_rate",
            "custom_title_ar": "مؤشر تأخير مخصص للطباعة",
            "custom_title_en": "Custom Print Overdue Card",
            "is_visible": True,
            "display_order": 1,
            "green_threshold": 0.0,
            "yellow_threshold": 5.0,
            "filters": {"factory_id": ids["f1_id"]},
        },
    )
    assert created.status_code == 201, created.text

    pr = client.get("/api/v1/reports/management-review/print", headers=admin1)
    assert pr.status_code == 200
    assert "مؤشر تأخير مخصص للطباعة" in pr.text
    assert "kpi-pill-neutral" in pr.text
    assert "—" in pr.text


def test_portal_has_customize_kpis_modal_dynamic_rendering_and_status_colors() -> None:
    html = INDEX_HTML.read_text(encoding="utf-8")
    css = STYLES_CSS.read_text(encoding="utf-8")
    js = APP_JS.read_text(encoding="utf-8")

    assert 'id="dash-customize-kpis-btn"' in html
    assert 'id="kpi-config-modal"' in html
    assert 'id="kpi-add-filtered-btn"' in html
    assert 'id="kpi-config-save-btn"' in html

    for cls in (".kpi-status-green", ".kpi-status-yellow", ".kpi-status-red", ".kpi-status-neutral"):
        assert cls in css

    assert "dynamic_kpi_cards" in js
    assert "/api/v1/dashboard-kpis/catalog" in js
    assert "/api/v1/dashboard-kpis/configs" in js
