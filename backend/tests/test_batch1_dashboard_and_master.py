from backend.tests.conftest import complete_required_signatures


def _login(client, org_id: int, username: str, password: str) -> dict[str, str]:
    resp = client.post(
        "/api/v1/auth/login",
        json={"organization_id": org_id, "username": username, "password": password},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_master_data_factories_departments_documents_crud_and_isolation(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    admin1 = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    auditee1 = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")
    admin2 = _login(client, ids["org2_id"], "admin2", "AdminPass2!")

    # 1. Factory create, duplicate 409, update, status toggle
    f_resp = client.post(
        "/api/v1/factories",
        headers=admin1,
        json={"code": "FAC-09", "name": "مصنع التغليف", "name_en": "Packaging Plant", "notes": "New line"},
    )
    assert f_resp.status_code == 201, f_resp.text
    fac = f_resp.json()
    assert fac["name_en"] == "Packaging Plant"
    assert fac["status"] == "active"

    # Duplicate factory code -> 409
    assert (
        client.post(
            "/api/v1/factories",
            headers=admin1,
            json={"code": "FAC-09", "name": "Duplicate"},
        ).status_code
        == 409
    )

    # Update factory
    f_upd = client.patch(
        f"/api/v1/factories/{fac['id']}",
        headers=admin1,
        json={"name": "مصنع التغليف الحديث", "status": "inactive"},
    )
    assert f_upd.status_code == 200
    assert f_upd.json()["name"] == "مصنع التغليف الحديث"
    assert f_upd.json()["status"] == "inactive"

    # RBAC & Cross-org isolation on factory update
    assert client.patch(f"/api/v1/factories/{fac['id']}", headers=auditee1, json={"name": "Hack"}).status_code == 403
    assert client.patch(f"/api/v1/factories/{fac['id']}", headers=admin2, json={"name": "Hack"}).status_code == 403

    # 2. Department create with manager fields, filter, update, duplicate 409
    d_resp = client.post(
        "/api/v1/departments",
        headers=admin1,
        json={
            "factory_id": fac["id"],
            "name": "التخطيط والمتابعة",
            "manager_name": "م/ طارق حسن",
            "manager_email": "planning@example.local",
        },
    )
    assert d_resp.status_code == 201, d_resp.text
    dept = d_resp.json()
    assert dept["manager_name"] == "م/ طارق حسن"

    assert (
        client.post(
            "/api/v1/departments",
            headers=admin1,
            json={"factory_id": fac["id"], "name": "التخطيط والمتابعة"},
        ).status_code
        == 409
    )

    d_upd = client.patch(
        f"/api/v1/departments/{dept['id']}",
        headers=admin1,
        json={"manager_name": "م/ سارة علي", "status": "inactive"},
    )
    assert d_upd.status_code == 200
    assert d_upd.json()["manager_name"] == "م/ سارة علي"
    assert d_upd.json()["status"] == "inactive"

    # Filter departments by factory_id
    d_list = client.get(f"/api/v1/departments?factory_id={fac['id']}", headers=admin1)
    assert d_list.status_code == 200
    assert [x["id"] for x in d_list.json()] == [dept["id"]]

    # 3. Reference Documents CRUD + Scope Isolation
    doc1_resp = client.post(
        "/api/v1/reference-documents",
        headers=admin1,
        json={
            "factory_id": ids["f1_id"],
            "department_id": ids["d1_id"],
            "doc_code": "SOP-PRD-01",
            "doc_title": "إجراء التشغيل القياسي للإنتاج",
            "issue_no": "2",
            "rev_no": "1",
        },
    )
    assert doc1_resp.status_code == 201, doc1_resp.text
    doc1 = doc1_resp.json()

    doc2_resp = client.post(
        "/api/v1/reference-documents",
        headers=admin1,
        json={
            "factory_id": ids["f2_id"],
            "department_id": ids["d2_id"],
            "doc_code": "SOP-MNT-01",
            "doc_title": "إجراء الصيانة الوقائية",
        },
    )
    assert doc2_resp.status_code == 201
    doc2 = doc2_resp.json()

    # Duplicate doc_code in same dept -> 409
    assert (
        client.post(
            "/api/v1/reference-documents",
            headers=admin1,
            json={
                "factory_id": ids["f1_id"],
                "department_id": ids["d1_id"],
                "doc_code": "SOP-PRD-01",
                "doc_title": "Duplicate",
            },
        ).status_code
        == 409
    )

    # Auditee1 (scoped to F1/D1) sees ONLY doc1, not doc2
    auditee_docs = client.get("/api/v1/reference-documents", headers=auditee1).json()
    assert [x["id"] for x in auditee_docs] == [doc1["id"]]

    # Admin2 (Org2) sees zero Org1 docs and cannot mutate doc1
    assert client.get("/api/v1/reference-documents", headers=admin2).json() == []
    assert client.patch(f"/api/v1/reference-documents/{doc1['id']}", headers=admin2, json={"rev_no": "9"}).status_code == 403
    assert client.delete(f"/api/v1/reference-documents/{doc1['id']}", headers=admin2).status_code == 403
    assert client.delete(f"/api/v1/reference-documents/{doc1['id']}", headers=auditee1).status_code == 403

    # Admin1 updates and deletes doc2
    upd_doc = client.patch(
        f"/api/v1/reference-documents/{doc2['id']}",
        headers=admin1,
        json={"doc_title": "إجراء الصيانة الوقائية المحدث", "rev_no": "3"},
    )
    assert upd_doc.status_code == 200
    assert upd_doc.json()["rev_no"] == "3"

    del_doc = client.delete(f"/api/v1/reference-documents/{doc2['id']}", headers=admin1)
    assert del_doc.status_code == 204
    remaining_ids = [x["id"] for x in client.get("/api/v1/reference-documents", headers=admin1).json()]
    assert doc2["id"] not in remaining_ids and doc1["id"] in remaining_ids


def test_executive_dashboard_analytics_filters_and_scope(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    admin1 = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    auditee1 = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")
    admin2 = _login(client, ids["org2_id"], "admin2", "AdminPass2!")

    # Setup Plan Q1 on F1 and Plan Q2 on F2
    p1 = client.post(
        "/api/v1/audit-plans",
        headers=admin1,
        json={"factory_id": ids["f1_id"], "year": 2026, "quarter": "Q1"},
    ).json()
    assert client.post(f"/api/v1/audit-plans/{p1['id']}/approve", headers=admin1).status_code == 200

    p2 = client.post(
        "/api/v1/audit-plans",
        headers=admin1,
        json={"factory_id": ids["f2_id"], "year": 2026, "quarter": "Q2"},
    ).json()

    # Checklist template & items for F1/D1
    tpl = client.post(
        "/api/v1/checklist-templates",
        headers=admin1,
        json={
            "factory_id": ids["f1_id"],
            "department_id": ids["d1_id"],
            "title": "ISO 9001 Dashboard Test",
            "items": [
                {"clause_ref": "7.1.5", "question": "Calibration records valid?", "sort_order": 1},
                {"clause_ref": "8.5.1", "question": "Work instructions controlled?", "sort_order": 2},
            ],
        },
    ).json()
    it1, it2 = tpl["items"][0]["id"], tpl["items"][1]["id"]

    # Audit 1 (F1/D1, Q1, CLOSED, 1 compliant + 1 non-compliant + 1 signature + 1 open CAPA)
    a1 = client.post(
        "/api/v1/audits",
        headers=admin1,
        json={
            "factory_id": ids["f1_id"],
            "department_id": ids["d1_id"],
            "plan_id": p1["id"],
            "audit_number": "IA-DASH-01",
            "summary_notes": "F1 Audit",
        },
    ).json()
    client.post(
        f"/api/v1/audits/{a1['id']}/checklist-responses",
        headers=admin1,
        json={"checklist_item_id": it1, "result": "COMPLIANT", "evidence_note": "OK"},
    )
    client.post(
        f"/api/v1/audits/{a1['id']}/checklist-responses",
        headers=admin1,
        json={
            "checklist_item_id": it2,
            "result": "NON_COMPLIANT",
            "evidence_note": "Outdated WI",
            "action_number": "CAPA-D-01",
        },
    )
    complete_required_signatures(client, ids["org1_id"], a1["id"], admin1, auditee1)
    assert client.post(f"/api/v1/audits/{a1['id']}/close", headers=admin1).status_code == 200
    client.post(
        "/api/v1/capa-actions",
        headers=admin1,
        json={"audit_id": a1["id"], "action_number": "CAPA-D-01", "description": "Update WI"},
    )

    # Audit 2 (F2/D2, Q2, DRAFT)
    client.post(
        "/api/v1/audits",
        headers=admin1,
        json={
            "factory_id": ids["f2_id"],
            "department_id": ids["d2_id"],
            "plan_id": p2["id"],
            "audit_number": "IA-DASH-02",
            "summary_notes": "F2 Audit",
        },
    )

    # Default Org1 Dashboard excludes DRAFT audits (1 closed / 1 active = 100.0%, draft_audits=1)
    dash_default = client.get("/api/v1/reports/dashboard", headers=admin1)
    assert dash_default.status_code == 200, dash_default.text
    default_body = dash_default.json()
    assert default_body["kpis"]["total_audits"] == 1
    assert default_body["kpis"]["draft_audits"] == 1
    assert default_body["kpis"]["audit_closure_pct"] == 100.0
    assert len(default_body["audit_matrix"]) == 1

    # Full Org1 Dashboard with include_drafts=true includes both audits
    dash = client.get("/api/v1/reports/dashboard?include_drafts=true", headers=admin1)
    assert dash.status_code == 200, dash.text
    body = dash.json()
    assert body["kpis"]["total_plans"] == 2
    assert body["kpis"]["approved_plans"] == 1
    assert body["kpis"]["total_audits"] == 2
    assert body["kpis"]["draft_audits"] == 1
    assert body["kpis"]["closed_audits"] == 1
    assert body["kpis"]["audit_closure_pct"] == 50.0
    assert body["kpis"]["compliant_responses"] == 1
    assert body["kpis"]["non_compliant_responses"] == 1
    assert body["kpis"]["compliance_pct"] == 50.0
    assert body["kpis"]["open_capas"] == 1
    assert body["kpis"]["total_signatures"] == 3
    assert len(body["monthly_trend"]) == 12
    assert body["top_nc_clauses"] == [{"clause_ref": "8.5.1", "nc_count": 1}]
    assert len(body["audit_matrix"]) == 2

    # Filter by quarter=Q1 -> only Audit 1
    dash_q1 = client.get("/api/v1/reports/dashboard?year=2026&quarter=Q1", headers=admin1).json()
    assert dash_q1["kpis"]["total_audits"] == 1
    assert dash_q1["kpis"]["closed_audits"] == 1
    assert dash_q1["kpis"]["audit_closure_pct"] == 100.0
    assert [r["audit_number"] for r in dash_q1["audit_matrix"]] == ["IA-DASH-01"]

    # Filter by audit_status=DRAFT -> only Audit 2
    dash_draft = client.get("/api/v1/reports/dashboard?audit_status=DRAFT", headers=admin1).json()
    assert [r["audit_number"] for r in dash_draft["audit_matrix"]] == ["IA-DASH-02"]

    # Scope isolation: auditee1 only sees F1/D1
    dash_auditee = client.get("/api/v1/reports/dashboard", headers=auditee1).json()
    assert dash_auditee["kpis"]["total_audits"] == 1
    assert [r["audit_number"] for r in dash_auditee["audit_matrix"]] == ["IA-DASH-01"]

    # Cross-org isolation: admin2 sees 0 Org1 audits
    dash_org2 = client.get("/api/v1/reports/dashboard", headers=admin2).json()
    assert dash_org2["kpis"]["total_audits"] == 0
    assert dash_org2["audit_matrix"] == []


def test_portal_serves_dashboard_master_tabs_and_offline_chartjs(api_ctx):
    client = api_ctx["client"]
    html = client.get("/portal/").text
    js = client.get("/portal/app.js").text
    chart_js = client.get("/assets/vendor/chart.umd.min.js")

    assert chart_js.status_code == 200
    assert len(chart_js.content) > 50_000
    assert 'id="panel-dashboard"' in html
    assert 'id="panel-master"' in html
    assert 'id="chart-monthly-trend"' in html
    assert 'id="master-docs-tbody"' in html
    assert "/api/v1/reports/dashboard" in js
    assert "/api/v1/reference-documents" in js
