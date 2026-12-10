from backend.app.services.print_renderer import (
    build_dual_docs_table_html,
    build_three_signatures_footer_html,
    wrap_a4_document,
)


def _login(client, org_id: int, username: str, password: str) -> dict[str, str]:
    resp = client.post(
        "/api/v1/auth/login",
        json={"organization_id": org_id, "username": username, "password": password},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_zero_denominator_returns_null_percentages_and_neutral_a4_dash(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")

    # Fresh org with zero audits, zero responses, zero CAPAs
    kpis = client.get("/api/v1/reports/kpis", headers=hdrs).json()
    assert kpis["total_audits"] == 0
    assert kpis["draft_audits"] == 0
    assert kpis["audit_completion_pct"] is None
    assert kpis["capa_closure_pct"] is None

    dash = client.get("/api/v1/reports/dashboard", headers=hdrs).json()
    dk = dash["kpis"]
    assert dk["total_audits"] == 0
    assert dk["draft_audits"] == 0
    assert dk["audit_closure_pct"] is None
    assert dk["compliance_pct"] is None
    assert dk["capa_closure_pct"] is None
    assert dk["signature_completion_pct"] is None
    for dept in dash["by_department"]:
        assert dept["compliance_pct"] is None

    # A4 management review print must show neutral dash, NOT 0.0%
    pr = client.get("/api/v1/reports/management-review/print", headers=hdrs)
    assert pr.status_code == 200
    assert "0.0%" not in pr.text
    assert "muted-na" in pr.text
    assert "—" in pr.text


def test_draft_audits_excluded_by_default_and_included_on_opt_in_or_explicit_status(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")

    # Create a single DRAFT audit
    a = client.post(
        "/api/v1/audits",
        headers=hdrs,
        json={
            "factory_id": ids["f1_id"],
            "department_id": ids["d1_id"],
            "audit_number": "IA-DRAFT-ONLY-01",
            "summary_notes": "Draft audit should not drag KPIs to 0%",
        },
    )
    assert a.status_code == 201, a.text

    # Default dashboard excludes DRAFT
    dash_default = client.get("/api/v1/reports/dashboard", headers=hdrs).json()
    assert dash_default["kpis"]["total_audits"] == 0
    assert dash_default["kpis"]["draft_audits"] == 1
    assert dash_default["kpis"]["audit_closure_pct"] is None
    assert dash_default["kpis"]["signature_completion_pct"] is None
    assert dash_default["audit_matrix"] == []

    # Default KPIs also exclude DRAFT
    kpis_default = client.get("/api/v1/reports/kpis", headers=hdrs).json()
    assert kpis_default["total_audits"] == 0
    assert kpis_default["draft_audits"] == 1
    assert kpis_default["audit_completion_pct"] is None

    # Explicit include_drafts=true includes DRAFT
    dash_with_drafts = client.get("/api/v1/reports/dashboard?include_drafts=true", headers=hdrs).json()
    assert dash_with_drafts["kpis"]["total_audits"] == 1
    assert dash_with_drafts["kpis"]["draft_audits"] == 1
    assert dash_with_drafts["kpis"]["audit_closure_pct"] == 0.0
    assert [r["audit_number"] for r in dash_with_drafts["audit_matrix"]] == ["IA-DRAFT-ONLY-01"]

    # Explicit audit_status=DRAFT returns DRAFT even when include_drafts is omitted
    dash_status_draft = client.get("/api/v1/reports/dashboard?audit_status=DRAFT", headers=hdrs).json()
    assert [r["audit_number"] for r in dash_status_draft["audit_matrix"]] == ["IA-DRAFT-ONLY-01"]


def test_capa_source_breakdown_distinguishes_nc_linked_vs_manual_capas(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")

    a = client.post(
        "/api/v1/audits",
        headers=hdrs,
        json={
            "factory_id": ids["f1_id"],
            "department_id": ids["d1_id"],
            "audit_number": "IA-SRC-01",
            "summary_notes": "Source breakdown audit",
        },
    ).json()

    tpl = client.post(
        "/api/v1/checklist-templates",
        headers=hdrs,
        json={
            "factory_id": ids["f1_id"],
            "department_id": ids["d1_id"],
            "title": "ISO 9001 Check",
            "items": [{"clause_ref": "8.5.1", "question": "Control of production?", "sort_order": 1}],
        },
    )
    assert tpl.status_code == 201, tpl.text
    item_id = tpl.json()["items"][0]["id"]

    # Record 1 NON_COMPLIANT response with action_number=CAPA-NC-1
    r = client.post(
        f"/api/v1/audits/{a['id']}/checklist-responses",
        headers=hdrs,
        json={
            "checklist_item_id": item_id,
            "result": "NON_COMPLIANT",
            "evidence_note": "Missing calibration sticker",
            "action_number": "CAPA-NC-1",
        },
    )
    assert r.status_code in (200, 201), r.text

    # Create 1 CAPA matching the NC response + 1 manual/preventive CAPA with no NC response
    c1 = client.post(
        "/api/v1/capa-actions",
        headers=hdrs,
        json={
            "audit_id": a["id"],
            "action_number": "CAPA-NC-1",
            "description": "Linked to NC 8.5.1",
            "due_date": "2026-12-31",
        },
    )
    assert c1.status_code == 201, c1.text
    c2 = client.post(
        "/api/v1/capa-actions",
        headers=hdrs,
        json={
            "audit_id": a["id"],
            "action_number": "CAPA-PREV-1",
            "description": "Preventive improvement action without NC",
            "due_date": "2026-12-31",
        },
    )
    assert c2.status_code == 201, c2.text

    dash = client.get("/api/v1/reports/dashboard?include_drafts=true", headers=hdrs).json()
    dk = dash["kpis"]
    assert dk["non_compliant_responses"] == 1
    assert dk["open_capas"] == 2
    assert dk["nc_linked_capas"] == 1
    assert dk["manual_capas"] == 1
    assert dk["open_nc_linked_capas"] == 1
    assert dk["open_manual_capas"] == 1


def test_print_renderer_includes_bidi_isolation_and_print_page_break_guards():
    doc = wrap_a4_document(title="Test", body_html="<h2>Section</h2><table class='data-tbl'><tr><td>1</td></tr></table>")
    assert ".bidi-ltr" in doc
    assert "unicode-bidi: isolate" in doc
    assert "break-after: avoid" in doc
    assert "break-inside: avoid" in doc

    class _Doc:
        doc_code = "SOP-01"
        doc_title = "Procedure"
        issue_no = "1"
        rev_no = "0"

    tbl = build_dual_docs_table_html([_Doc()])
    assert 'dir="ltr"' in tbl

    class _Sig:
        role_key = "auditor"
        form_code = "IMP-IA-F04"
        signer_user_id = 1
        signed_at = "2026-12-10T12:00:00"
        payload_hash = "abcdef1234567890"

    footer = build_three_signatures_footer_html(signatures=[_Sig()], user_names={1: "Ahmed"}, form_code="IMP-IA-F04")
    assert 'dir="ltr"' in footer
