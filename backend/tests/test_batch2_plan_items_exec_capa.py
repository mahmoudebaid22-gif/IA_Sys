from backend.tests.conftest import complete_required_signatures


def _login(client, org_id: int, username: str, password: str) -> dict[str, str]:
    resp = client.post(
        "/api/v1/auth/login",
        json={"organization_id": org_id, "username": username, "password": password},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_plan_items_crud_launch_audit_and_auto_complete_on_close(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    admin1 = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    auditee1 = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")
    admin2 = _login(client, ids["org2_id"], "admin2", "AdminPass2!")

    plan = client.post(
        "/api/v1/audit-plans",
        headers=admin1,
        json={"factory_id": ids["f1_id"], "year": 2026, "quarter": "Q4"},
    ).json()

    # Add 2 plan items
    it1 = client.post(
        f"/api/v1/audit-plans/{plan['id']}/items",
        headers=admin1,
        json={
            "department_id": ids["d1_id"],
            "auditor_name": "م/ محمود عبيد",
            "auditor_dept": "توكيد الجودة",
            "audit_number": "IA-2026-Q4-01",
            "planned_date": "2026-10-15",
            "notes": "مراجعة خط الإنتاج",
        },
    )
    assert it1.status_code == 201, it1.text
    item1 = it1.json()
    assert item1["status"] == "PLANNED"

    it2 = client.post(
        f"/api/v1/audit-plans/{plan['id']}/items",
        headers=admin1,
        json={
            "department_id": ids["d1_id"],
            "auditor_name": "م/ سارة علي",
            "audit_number": "IA-2026-Q4-02",
            "planned_date": "2026-10-20",
        },
    ).json()

    # Cross-org & RBAC checks
    assert client.get(f"/api/v1/audit-plans/{plan['id']}/items", headers=admin2).status_code == 403
    assert client.delete(f"/api/v1/audit-plans/{plan['id']}/items/{it2['id']}", headers=auditee1).status_code == 403

    # Update & delete item2 while plan is OPEN
    upd = client.patch(
        f"/api/v1/audit-plans/{plan['id']}/items/{it2['id']}",
        headers=admin1,
        json={"planned_date": "2026-10-25"},
    )
    assert upd.status_code == 200 and upd.json()["planned_date"] == "2026-10-25"
    assert client.delete(f"/api/v1/audit-plans/{plan['id']}/items/{it2['id']}", headers=admin1).status_code == 204

    # Approve plan -> F01 A4 print includes item1 schedule details
    assert client.post(f"/api/v1/audit-plans/{plan['id']}/approve", headers=admin1).status_code == 200
    f01 = client.get(f"/api/v1/reports/plans/{plan['id']}/print", headers=auditee1)
    assert f01.status_code == 200
    assert "IA-2026-Q4-01" in f01.text and "م/ محمود عبيد" in f01.text and "2026-10-15" in f01.text

    # Cannot delete item from APPROVED plan
    assert client.delete(f"/api/v1/audit-plans/{plan['id']}/items/{item1['id']}", headers=admin1).status_code == 409

    # Launch audit directly from plan item
    started = client.post(f"/api/v1/audit-plans/{plan['id']}/items/{item1['id']}/start-audit", headers=admin1)
    assert started.status_code == 201, started.text
    audit = started.json()
    assert audit["audit_number"] == "IA-2026-Q4-01"
    assert audit["plan_id"] == plan["id"]

    # Second launch on same item -> 409
    assert client.post(f"/api/v1/audit-plans/{plan['id']}/items/{item1['id']}/start-audit", headers=admin1).status_code == 409

    # Sign & close audit -> linked plan item auto-completes with actual_date
    complete_required_signatures(client, ids["org1_id"], audit["id"], admin1)
    assert client.post(f"/api/v1/audits/{audit['id']}/close", headers=admin1).status_code == 200

    items_after = client.get(f"/api/v1/audit-plans/{plan['id']}/items", headers=admin1).json()
    assert items_after[0]["status"] == "COMPLETED"
    assert len(items_after[0]["actual_date"]) == 10


def test_unified_execution_bulk_checklist_three_signatures_and_capa_voe(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    admin1 = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    auditee1 = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")

    # Create template with 2 items & audit
    tpl = client.post(
        "/api/v1/checklist-templates",
        headers=admin1,
        json={
            "factory_id": ids["f1_id"],
            "department_id": ids["d1_id"],
            "title": "ISO 9001 Batch 2 Unified",
            "items": [
                {"clause_ref": "7.1.5", "question": "معايرة الأجهزة", "sort_order": 1},
                {"clause_ref": "8.5.1", "question": "تحديث تعليمات التشغيل", "sort_order": 2},
            ],
        },
    ).json()
    i1, i2 = tpl["items"][0]["id"], tpl["items"][1]["id"]

    audit = client.post(
        "/api/v1/audits",
        headers=admin1,
        json={"factory_id": ids["f1_id"], "department_id": ids["d1_id"], "audit_number": "IA-EXEC-01"},
    ).json()
    aid = audit["id"]

    # Bulk save checklist + auto-sync CAPA for NON_COMPLIANT item
    bulk = client.post(
        f"/api/v1/audits/{aid}/checklist-responses/bulk",
        headers=admin1,
        json={
            "auto_sync_capa": True,
            "responses": [
                {"checklist_item_id": i1, "result": "COMPLIANT", "evidence_note": "شهادات سارية", "action_number": ""},
                {
                    "checklist_item_id": i2,
                    "result": "NON_COMPLIANT",
                    "evidence_note": "نسخة قديمة على خط 1",
                    "action_number": "CAPA-B2-01",
                },
            ],
        },
    )
    assert bulk.status_code == 201, bulk.text
    assert len(bulk.json()) == 2

    # Re-saving bulk does NOT duplicate the CAPA
    assert (
        client.post(
            f"/api/v1/audits/{aid}/checklist-responses/bulk",
            headers=admin1,
            json={
                "auto_sync_capa": True,
                "responses": [
                    {"checklist_item_id": i2, "result": "NON_COMPLIANT", "evidence_note": "محدث", "action_number": "CAPA-B2-01"},
                ],
            },
        ).status_code
        == 201
    )
    capas = [c for c in client.get("/api/v1/capa-actions", headers=admin1).json() if c["audit_id"] == aid]
    assert len(capas) == 1
    capa_id = capas[0]["id"]
    assert capas[0]["action_number"] == "CAPA-B2-01"
    assert capas[0]["voe_status"] == "PENDING"

    # 3-Role Signatures (auditor, auditee, qa_manager) using distinct eligible signers
    assert (
        client.post(
            "/api/v1/users",
            headers=admin1,
            json={
                "username": "auditor_b2",
                "display_name": "Auditor B2",
                "email": "auditor_b2@example.local",
                "role_key": "auditor",
                "scope_mode": "all",
                "password": "AuditorPass1!",
                "scopes": [],
            },
        ).status_code
        == 201
    )
    assert (
        client.post(
            "/api/v1/users",
            headers=admin1,
            json={
                "username": "qm_b2",
                "display_name": "QA Manager B2",
                "email": "qm_b2@example.local",
                "role_key": "quality_manager",
                "scope_mode": "all",
                "password": "QmPassword1!",
                "scopes": [],
            },
        ).status_code
        == 201
    )
    auditor_b2 = _login(client, ids["org1_id"], "auditor_b2", "AuditorPass1!")
    qm_b2 = _login(client, ids["org1_id"], "qm_b2", "QmPassword1!")
    for role_key, hdrs in (("auditor", auditor_b2), ("auditee", auditee1), ("qa_manager", qm_b2)):
        s = client.post(
            f"/api/v1/audits/{aid}/signatures",
            headers=hdrs,
            json={"form_code": "IMP-IA-F04", "role_key": role_key},
        )
        assert s.status_code == 201, s.text

    sigs = client.get(f"/api/v1/audits/{aid}/signatures", headers=admin1).json()
    assert {s["role_key"] for s in sigs} == {"auditor", "auditee", "qa_manager"}
    assert client.post(f"/api/v1/audits/{aid}/close", headers=admin1).status_code == 200

    # Auditee can fill root_cause, corrective_action, responsible_person, due_date
    resp_auditee = client.patch(
        f"/api/v1/capa-actions/{capa_id}",
        headers=auditee1,
        json={
            "root_cause": "تأخر سحب النسخة القديمة",
            "corrective_action": "استبدال النسخة وتدريب الفريق",
            "responsible_person": "م/ أحمد طارق",
            "due_date": "2026-11-30",
        },
    )
    assert resp_auditee.status_code == 200, resp_auditee.text
    assert resp_auditee.json()["due_date"] == "2026-11-30"
    assert resp_auditee.json()["responsible_person"] == "م/ أحمد طارق"

    # Auditee CANNOT verify VoE (missing capa.verify -> 403)
    assert (
        client.post(
            f"/api/v1/capa-actions/{capa_id}/verify",
            headers=auditee1,
            json={"voe_status": "EFFECTIVE", "voe_notes": "Attempt"},
        ).status_code
        == 403
    )

    # Admin explicitly verifies VoE via /verify, then closes CAPA
    verified_capa = client.post(
        f"/api/v1/capa-actions/{capa_id}/verify",
        headers=admin1,
        json={"voe_status": "EFFECTIVE", "voe_notes": "تم التحقق ميدانياً من فعالية الإجراء"},
    )
    assert verified_capa.status_code == 200, verified_capa.text
    closed_capa = client.patch(
        f"/api/v1/capa-actions/{capa_id}",
        headers=admin1,
        json={"status": "CLOSED"},
    )
    assert closed_capa.status_code == 200, closed_capa.text
    body = closed_capa.json()
    assert body["status"] == "CLOSED"
    assert body["voe_status"] == "EFFECTIVE"
    assert body["voe_verified_by_user_id"] == ids["admin1_id"]
    assert body["voe_verified_at"] is not None
    assert body["closed_at"] is not None


def test_portal_includes_batch2_plan_items_exec_workspace_and_capa_voe(api_ctx):
    client = api_ctx["client"]
    html = client.get("/portal/").text
    js = client.get("/portal/app.js").text
    assert 'id="audit-execution-workspace"' in html
    assert 'id="exec-signatures-grid"' in html
    assert 'id="plan-items-section"' in html
    assert 'id="capa-due-date"' in html
    assert "/checklist-responses/bulk" in js
    assert "/start-audit" in js
    assert "voe_status" in js
