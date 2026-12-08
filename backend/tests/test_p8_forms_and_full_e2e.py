from backend.tests.conftest import complete_required_signatures

VALID_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def _login(client, org_id: int, username: str, password: str) -> dict[str, str]:
    resp = client.post(
        "/api/v1/auth/login",
        json={"organization_id": org_id, "username": username, "password": password},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_full_end_to_end_pilot_journey_with_f01_f02_f03_f04_and_scope(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    admin1_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    auditee1_hdrs = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")
    admin2_hdrs = _login(client, ids["org2_id"], "admin2", "AdminPass2!")

    # 1. Create & Approve Quarterly Plan + Print F01
    plan = client.post(
        "/api/v1/audit-plans",
        headers=admin1_hdrs,
        json={"factory_id": ids["f1_id"], "year": 2026, "quarter": "Q4"},
    ).json()
    assert client.post(f"/api/v1/audit-plans/{plan['id']}/approve", headers=admin1_hdrs).status_code == 200

    # 2. Create Checklist Template & Audit linked to Plan
    tpl = client.post(
        "/api/v1/checklist-templates",
        headers=admin1_hdrs,
        json={
            "factory_id": ids["f1_id"],
            "department_id": ids["d1_id"],
            "title": "ISO 9001 Full E2E",
            "items": [
                {"clause_ref": "7.1.5", "question": "هل أجهزة القياس معايرة؟", "sort_order": 1},
                {"clause_ref": "8.5.1", "question": "هل تعليمات التشغيل محدثة؟", "sort_order": 2},
            ],
        },
    ).json()
    item1_id, item2_id = tpl["items"][0]["id"], tpl["items"][1]["id"]

    audit = client.post(
        "/api/v1/audits",
        headers=admin1_hdrs,
        json={
            "factory_id": ids["f1_id"],
            "department_id": ids["d1_id"],
            "plan_id": plan["id"],
            "audit_number": "IA-E2E-2026-01",
            "summary_notes": "مراجعة شاملة لخط الإنتاج",
        },
    ).json()
    aid = audit["id"]

    # 3. Record Checklist Responses
    assert (
        client.post(
            f"/api/v1/audits/{aid}/checklist-responses",
            headers=admin1_hdrs,
            json={"checklist_item_id": item1_id, "result": "COMPLIANT", "evidence_note": "شهادات المعايرة سارية"},
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/audits/{aid}/checklist-responses",
            headers=admin1_hdrs,
            json={
                "checklist_item_id": item2_id,
                "result": "NON_COMPLIANT",
                "evidence_note": "إصدار قديم على خط 2",
                "action_number": "CAPA-E2E-01",
            },
        ).status_code
        == 201
    )

    # 4. Upload Evidence File, Sign, and Close Audit
    up = client.post(
        "/api/v1/files/upload",
        headers=admin1_hdrs,
        data={"factory_id": str(ids["f1_id"]), "department_id": str(ids["d1_id"]), "entity_type": "audit", "entity_id": str(aid)},
        files={"file": ("evidence_line2.png", VALID_PNG, "image/png")},
    )
    assert up.status_code == 201

    complete_required_signatures(client, ids["org1_id"], aid, admin1_hdrs, auditee1_hdrs)
    assert client.post(f"/api/v1/audits/{aid}/close", headers=admin1_hdrs).status_code == 200

    # 5. Create, Verify VoE, & Close CAPA
    capa = client.post(
        "/api/v1/capa-actions",
        headers=admin1_hdrs,
        json={"audit_id": aid, "action_number": "CAPA-E2E-01", "description": "تحديث تعليمات خط 2"},
    ).json()
    assert (
        client.post(
            f"/api/v1/capa-actions/{capa['id']}/verify",
            headers=admin1_hdrs,
            json={"voe_status": "EFFECTIVE", "voe_notes": "تم التحقق الميداني من فعالية الإجراء"},
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/v1/capa-actions/{capa['id']}",
            headers=admin1_hdrs,
            json={"root_cause": "تأخر التوزيع", "corrective_action": "استبدال النسخة وتدريب المشغلين", "status": "CLOSED"},
        ).status_code
        == 200
    )

    # 6. Verify Official A4 Forms F01, F02, F03, F04 + Cross-Org Isolation
    f01 = client.get(f"/api/v1/reports/plans/{plan['id']}/print", headers=auditee1_hdrs)
    assert f01.status_code == 200 and "IMP-IA-F01" in f01.text and "IA-E2E-2026-01" in f01.text
    assert client.get(f"/api/v1/reports/plans/{plan['id']}/print", headers=admin2_hdrs).status_code == 403

    for form_code in ("F02", "F03", "F04"):
        resp = client.get(f"/api/v1/reports/audits/{aid}/print?form={form_code}", headers=auditee1_hdrs)
        assert resp.status_code == 200
        assert f"IMP-IA-{form_code}" in resp.text
        assert "IA-E2E-2026-01" in resp.text
        assert client.get(f"/api/v1/reports/audits/{aid}/print?form={form_code}", headers=admin2_hdrs).status_code == 403

    # F03 & F04 include clause_ref & question from checklist items
    f03_text = client.get(f"/api/v1/reports/audits/{aid}/print?form=F03", headers=auditee1_hdrs).text
    assert "7.1.5" in f03_text and "هل أجهزة القياس معايرة؟" in f03_text


def test_portal_includes_checklists_users_outbox_and_f01_f04_controls(api_ctx):
    client = api_ctx["client"]
    html = client.get("/portal/").text
    js = client.get("/portal/app.js").text
    assert 'id="panel-checklists"' in html
    assert 'id="panel-users"' in html
    assert 'id="outbox-tbody"' in html
    assert "/api/v1/checklist-templates" in js
    assert "/api/v1/users" in js
    assert "/api/v1/audit-events/outbox" in js
    assert "/api/v1/reports/plans/" in js
