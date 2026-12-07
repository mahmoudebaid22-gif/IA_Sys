import io
import sqlite3
from datetime import datetime, timedelta, timezone

from openpyxl import load_workbook

from scripts.migrate_sqlite_to_backend import run_migration

VALID_PDF = b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n%%EOF\n"


def _login(client, org_id: int, username: str, password: str) -> dict[str, str]:
    resp = client.post(
        "/api/v1/auth/login",
        json={"organization_id": org_id, "username": username, "password": password},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_auditors_certificates_expiry_alerts_and_isolation(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    admin1 = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    auditee1 = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")
    admin2 = _login(client, ids["org2_id"], "admin2", "AdminPass2!")

    # Create auditor
    r = client.post(
        "/api/v1/auditors",
        headers=admin1,
        json={
            "factory_id": ids["f1_id"],
            "full_name": "م/ كريم حسن",
            "emp_code": "EMP-105",
            "job_title": "مهندس توكيد جودة",
            "auditor_dept": "توكيد الجودة",
            "team_role": "رئيس فريق",
            "qualification_degree": "Lead Auditor ISO 9001",
            "qualification_status": "مؤهل",
        },
    )
    assert r.status_code == 201, r.text
    aud = r.json()

    # Duplicate auditor full_name -> 409
    assert client.post("/api/v1/auditors", headers=admin1, json={"full_name": "م/ كريم حسن"}).status_code == 409

    # RBAC & Cross-org isolation
    assert client.get("/api/v1/auditors", headers=auditee1).status_code == 403
    assert client.get("/api/v1/auditors", headers=admin2).json() == []
    assert client.patch(f"/api/v1/auditors/{aud['id']}", headers=admin2, json={"job_title": "Hack"}).status_code == 403

    # Upload 3 certificates: EXPIRED, EXPIRING_SOON, VALID
    today = datetime.now(timezone.utc).date()
    exp_past = (today - timedelta(days=10)).isoformat()
    exp_soon = (today + timedelta(days=20)).isoformat()
    exp_valid = (today + timedelta(days=200)).isoformat()

    c1 = client.post(
        f"/api/v1/auditors/{aud['id']}/certificates",
        headers=admin1,
        data={"cert_title": "ISO 9001 Old Cert", "issuer": "SGS", "issue_date": "2023-01-01", "expiry_date": exp_past},
        files={"file": ("cert_old.pdf", VALID_PDF, "application/pdf")},
    )
    assert c1.status_code == 201, c1.text
    assert c1.json()["expiry_state"] == "EXPIRED"
    assert c1.json()["stored_file_id"] is not None

    # Download attached certificate file
    dl = client.get(f"/api/v1/files/{c1.json()['stored_file_id']}/download", headers=admin1)
    assert dl.status_code == 200 and dl.content == VALID_PDF

    c2 = client.post(
        f"/api/v1/auditors/{aud['id']}/certificates",
        headers=admin1,
        data={"cert_title": "ISO 19011 Renewal", "issuer": "IRCA", "issue_date": "2024-01-01", "expiry_date": exp_soon},
    )
    assert c2.status_code == 201 and c2.json()["expiry_state"] == "EXPIRING_SOON"

    c3 = client.post(
        f"/api/v1/auditors/{aud['id']}/certificates",
        headers=admin1,
        data={"cert_title": "ISO 45001 Lead", "issuer": "TUV", "issue_date": "2026-01-01", "expiry_date": exp_valid},
    )
    assert c3.status_code == 201 and c3.json()["expiry_state"] == "VALID"

    # Alerts endpoint returns ONLY EXPIRED + EXPIRING_SOON (2 alerts), sorted by days_remaining
    alerts = client.get("/api/v1/auditor-certificates/alerts", headers=admin1).json()
    assert len(alerts) == 2
    assert alerts[0]["expiry_state"] == "EXPIRED"
    assert alerts[1]["expiry_state"] == "EXPIRING_SOON"

    # Cross-org alerts isolation
    assert client.get("/api/v1/auditor-certificates/alerts", headers=admin2).json() == []

    # Delete cert & delete auditor
    assert client.delete(f"/api/v1/auditors/{aud['id']}/certificates/{c3.json()['id']}", headers=admin1).status_code == 204
    assert client.delete(f"/api/v1/auditors/{aud['id']}", headers=admin1).status_code == 204


def test_excel_multisheet_export_with_scope(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    admin1 = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    auditee1 = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")

    # Create 1 audit in F1/D1 and 1 audit in F2/D2 + 1 auditor
    a1 = client.post(
        "/api/v1/audits",
        headers=admin1,
        json={"factory_id": ids["f1_id"], "department_id": ids["d1_id"], "audit_number": "IA-XLSX-01"},
    ).json()
    client.post(
        "/api/v1/audits",
        headers=admin1,
        json={"factory_id": ids["f2_id"], "department_id": ids["d2_id"], "audit_number": "IA-XLSX-02"},
    )
    client.post(
        "/api/v1/capa-actions",
        headers=admin1,
        json={"audit_id": a1["id"], "action_number": "CAPA-X-01", "description": "Excel Test CAPA"},
    )
    client.post("/api/v1/auditors", headers=admin1, json={"full_name": "م/ خالد سمير", "emp_code": "E-77"})

    # Admin1 gets both audits in Excel
    resp_admin = client.get("/api/v1/reports/export.xlsx", headers=admin1)
    assert resp_admin.status_code == 200
    assert "spreadsheetml" in resp_admin.headers["content-type"]
    wb = load_workbook(io.BytesIO(resp_admin.content))
    assert wb.sheetnames == ["Audits", "CAPA", "Checklist_Responses", "Auditors"]
    audit_nums = [row[1] for row in wb["Audits"].iter_rows(min_row=2, values_only=True)]
    assert audit_nums == ["IA-XLSX-01", "IA-XLSX-02"]
    assert wb["CAPA"].max_row == 2
    assert wb["Auditors"].max_row == 2

    # Auditee1 gets ONLY scoped F1/D1 audit in Excel
    resp_auditee = client.get("/api/v1/reports/export.xlsx", headers=auditee1)
    assert resp_auditee.status_code == 200
    wb2 = load_workbook(io.BytesIO(resp_auditee.content))
    audit_nums_2 = [row[1] for row in wb2["Audits"].iter_rows(min_row=2, values_only=True)]
    assert audit_nums_2 == ["IA-XLSX-01"]


def test_full_legacy_sqlite_migration_all_tables_idempotent(tmp_path):
    src_db = tmp_path / "legacy_full.db"
    tgt_db = tmp_path / "enterprise_full.db"
    conn = sqlite3.connect(src_db)
    conn.executescript(
        """
        CREATE TABLE factories_master (id INTEGER PRIMARY KEY, factory_code TEXT, factory_name TEXT, factory_name_en TEXT, is_active INTEGER, notes TEXT);
        CREATE TABLE departments_master (id INTEGER PRIMARY KEY, factory TEXT, department TEXT, manager_name TEXT, email TEXT);
        CREATE TABLE audit_plans_master (plan_key TEXT, factory TEXT, plan_year INTEGER, plan_quarter TEXT, plan_status TEXT);
        CREATE TABLE audit_headers (unique_key TEXT, factory TEXT, department TEXT, audit_number TEXT, audit_date TEXT, workflow_status TEXT, checklist_notes TEXT);
        CREATE TABLE dept_documents (id INTEGER PRIMARY KEY, factory TEXT, department TEXT, doc_title TEXT, doc_code TEXT, issue_no TEXT, rev_no TEXT);
        CREATE TABLE dept_checklist (id INTEGER PRIMARY KEY, factory TEXT, department TEXT, doc_code TEXT, question_text TEXT, default_evidence TEXT);
        CREATE TABLE auditors_team (id INTEGER PRIMARY KEY, factory TEXT, full_name TEXT, emp_code TEXT, job_title TEXT, auditor_dept TEXT, team_role TEXT, qualification_degree TEXT, approval_date TEXT, audit_scopes TEXT, qualification_status TEXT);
        CREATE TABLE auditor_certificates (id INTEGER PRIMARY KEY, auditor_id INTEGER, cert_title TEXT, issuer TEXT, issue_date TEXT, expiry_date TEXT);
        CREATE TABLE audit_schedule (id INTEGER PRIMARY KEY, factory TEXT, department TEXT, auditor_name TEXT, auditor_dept TEXT, audit_number TEXT, planned_date TEXT, actual_date TEXT, status TEXT, unique_key TEXT, plan_year INTEGER, plan_quarter TEXT);
        CREATE TABLE audit_archive (id INTEGER PRIMARY KEY, factory_name TEXT, department TEXT, audit_number TEXT, clause_ref TEXT, question_text TEXT, verification TEXT, notes TEXT, action_number TEXT, unique_key TEXT);
        CREATE TABLE capa_actions (id INTEGER PRIMARY KEY, action_number TEXT, unique_key TEXT, factory TEXT, department TEXT, clause_ref TEXT, nc_description TEXT, root_cause TEXT, corrective_action TEXT, responsible_person TEXT, due_date TEXT, capa_status TEXT, voe_status TEXT, voe_notes TEXT);

        INSERT INTO factories_master VALUES (1, 'F1', 'مصنع 1', 'Plant 1', 1, 'Main');
        INSERT INTO departments_master VALUES (1, 'مصنع 1', 'الإنتاج', 'م/ علي', 'prod@local');
        INSERT INTO audit_plans_master VALUES ('F1_2026_Q1', 'مصنع 1', 2026, 'الربع الأول (Q1)', 'APPROVED');
        INSERT INTO audit_headers VALUES ('UK1', 'مصنع 1', 'الإنتاج', '1/2026', '2026-03-10', 'CLOSE', 'ملخص');
        INSERT INTO dept_documents VALUES (1, 'مصنع 1', 'الإنتاج', 'إجراء الإنتاج', 'SOP-01', '1', '0');
        INSERT INTO dept_checklist VALUES (1, 'مصنع 1', 'الإنتاج', 'SOP-01', 'هل الأجهزة معايرة؟', 'سجل المعايرة');
        INSERT INTO auditors_team VALUES (1, 'مصنع 1', 'م/ محمود', 'E1', 'مدير جودة', 'الجودة', 'رئيس فريق', 'ISO 9001', '2025-01-01', 'الكل', 'مؤهل');
        INSERT INTO auditor_certificates VALUES (1, 1, 'Lead Auditor', 'IRCA', '2025-01-01', '2028-01-01');
        INSERT INTO audit_schedule VALUES (1, 'مصنع 1', 'الإنتاج', 'م/ محمود', 'الجودة', '1/2026', '2026-03-01', '2026-03-10', 'منفذ', 'UK1', 2026, 'الربع الأول (Q1)');
        INSERT INTO audit_archive VALUES (1, 'مصنع 1', 'الإنتاج', '1/2026', 'SOP-01', 'هل الأجهزة معايرة؟', 'غير مطابق', 'نقص شهادة', 'CAPA-1', 'UK1');
        INSERT INTO capa_actions VALUES (1, 'CAPA-1', 'UK1', 'مصنع 1', 'الإنتاج', 'SOP-01', 'نقص شهادة معايرة', 'تأخر إرسال', 'معايرة فورية', 'م/ علي', '2026-04-01', 'مغلق', 'فعال', 'تم التحقق');
        """
    )
    conn.commit()
    conn.close()

    tgt_url = f"sqlite:///{tgt_db.as_posix()}"
    dry = run_migration(str(src_db), tgt_url, org_name="Test Org", dry_run=True)
    assert dry.dry_run is True and dry.ref_docs_read == 1 and dry.capas_read == 1 and dry.ref_docs_inserted == 0

    app1 = run_migration(str(src_db), tgt_url, org_name="Test Org", dry_run=False)
    assert app1.ref_docs_inserted == 1
    assert app1.checklist_items_inserted == 1
    assert app1.auditors_inserted == 1
    assert app1.certificates_inserted == 1
    assert app1.plan_items_inserted == 1
    assert app1.responses_inserted == 1
    assert app1.capas_inserted == 1
    assert app1.skipped_rows == 0

    app2 = run_migration(str(src_db), tgt_url, org_name="Test Org", dry_run=False)
    assert app2.ref_docs_inserted == 0
    assert app2.checklist_items_inserted == 0
    assert app2.auditors_inserted == 0
    assert app2.certificates_inserted == 0
    assert app2.plan_items_inserted == 0
    assert app2.responses_inserted == 0
    assert app2.capas_inserted == 0


def test_portal_includes_qualifications_tab_and_excel_export(api_ctx):
    client = api_ctx["client"]
    html = client.get("/portal/").text
    js = client.get("/portal/app.js").text
    assert 'id="panel-qualifications"' in html
    assert 'id="qual-alerts-box"' in html
    assert 'id="export-xlsx-btn"' in html
    assert "/api/v1/auditors" in js
    assert "/api/v1/auditor-certificates/alerts" in js
    assert "/api/v1/reports/export.xlsx" in js
    assert "/api/v1/reports/auditors/" in js


def test_official_iso_a4_print_templates_and_auditor_dossier(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    admin1 = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    admin2 = _login(client, ids["org2_id"], "admin2", "AdminPass2!")

    # Add a reference document for F1/D1 and an open audit (DRAFT -> watermark)
    client.post(
        "/api/v1/reference-documents",
        headers=admin1,
        json={"factory_id": ids["f1_id"], "department_id": ids["d1_id"], "doc_code": "SOP-A4-01", "doc_title": "إجراء الطباعة"},
    )
    audit = client.post(
        "/api/v1/audits",
        headers=admin1,
        json={"factory_id": ids["f1_id"], "department_id": ids["d1_id"], "audit_number": "IA-A4-01"},
    ).json()

    f02 = client.get(f"/api/v1/reports/audits/{audit['id']}/print?form=F02", headers=admin1)
    assert f02.status_code == 200
    assert "iso-header" in f02.text
    assert "draft-watermark" in f02.text
    assert "SOP-A4-01" in f02.text and "إجراء الطباعة" in f02.text

    # Auditor Dossier A4 + cross-org 403
    aud = client.post("/api/v1/auditors", headers=admin1, json={"full_name": "م/ حسام نبيل", "emp_code": "E-90"}).json()
    dossier = client.get(f"/api/v1/reports/auditors/{aud['id']}/print", headers=admin1)
    assert dossier.status_code == 200
    assert "IMS-AUD-QUAL" in dossier.text and "م/ حسام نبيل" in dossier.text
    assert client.get(f"/api/v1/reports/auditors/{aud['id']}/print", headers=admin2).status_code == 403
