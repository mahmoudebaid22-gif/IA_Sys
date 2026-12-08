from backend.app.services.storage import LocalFilesystemStorage, get_storage_adapter

VALID_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24


def _login(client, org_id: int, username: str, password: str) -> dict[str, str]:
    resp = client.post(
        "/api/v1/auth/login",
        json={"organization_id": org_id, "username": username, "password": password},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_a4_printable_report_escapes_xss_and_enforces_scope(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]

    admin1_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    auditee1_hdrs = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")
    admin2_hdrs = _login(client, ids["org2_id"], "admin2", "AdminPass2!")

    a1 = client.post(
        "/api/v1/audits",
        headers=admin1_hdrs,
        json={
            "factory_id": ids["f1_id"],
            "department_id": ids["d1_id"],
            "audit_number": "IA-A4-01",
            "summary_notes": "<script>alert('xss')</script> Verified ISO clause",
        },
    ).json()
    assert client.post(f"/api/v1/audits/{a1['id']}/signatures", headers=auditee1_hdrs, json={"form_code": "IMP-IA-F04", "role_key": "auditee"}).status_code == 201
    client.post(
        "/api/v1/capa-actions",
        headers=admin1_hdrs,
        json={"audit_id": a1["id"], "action_number": "CAPA-A4-1", "description": "Minor finding"},
    )

    # In-scope auditee can print A4 report; XSS payload is escaped
    ok_resp = client.get(f"/api/v1/reports/audits/{a1['id']}/print", headers=auditee1_hdrs)
    assert ok_resp.status_code == 200
    assert "IA-A4-01" in ok_resp.text
    assert "CAPA-A4-1" in ok_resp.text
    assert "<script>" not in ok_resp.text
    assert "&lt;script&gt;" in ok_resp.text

    # Cross-org admin is blocked (403)
    assert client.get(f"/api/v1/reports/audits/{a1['id']}/print", headers=admin2_hdrs).status_code == 403


def test_file_listing_enforces_scope_isolation(api_ctx, tmp_path):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    storage = LocalFilesystemStorage(root_dir=str(tmp_path / "objs"))
    client.app.dependency_overrides[get_storage_adapter] = lambda: storage

    admin1_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    auditee1_hdrs = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")
    admin2_hdrs = _login(client, ids["org2_id"], "admin2", "AdminPass2!")

    a1 = client.post(
        "/api/v1/audits",
        headers=admin1_hdrs,
        json={"factory_id": ids["f1_id"], "department_id": ids["d1_id"], "audit_number": "IA-P7-F1"},
    ).json()
    a2 = client.post(
        "/api/v1/audits",
        headers=admin1_hdrs,
        json={"factory_id": ids["f2_id"], "department_id": ids["d2_id"], "audit_number": "IA-P7-F2"},
    ).json()

    f1_up = client.post(
        "/api/v1/files/upload",
        headers=admin1_hdrs,
        data={"factory_id": str(ids["f1_id"]), "department_id": str(ids["d1_id"]), "entity_type": "audit", "entity_id": str(a1["id"])},
        files={"file": ("f1.png", VALID_PNG, "image/png")},
    )
    f2_up = client.post(
        "/api/v1/files/upload",
        headers=admin1_hdrs,
        data={"factory_id": str(ids["f2_id"]), "department_id": str(ids["d2_id"]), "entity_type": "audit", "entity_id": str(a2["id"])},
        files={"file": ("f2.png", VALID_PNG, "image/png")},
    )
    assert f1_up.status_code == 201 and f2_up.status_code == 201

    assert len(client.get("/api/v1/files", headers=admin1_hdrs).json()) == 2
    auditee_files = client.get("/api/v1/files", headers=auditee1_hdrs).json()
    assert len(auditee_files) == 1 and auditee_files[0]["original_name"] == "f1.png"
    assert client.get("/api/v1/files", headers=admin2_hdrs).json() == []
