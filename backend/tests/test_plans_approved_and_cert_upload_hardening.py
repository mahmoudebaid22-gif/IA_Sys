"""Tests for Priority 3 backend hardening: APPROVED plan item immutability and chunked 413 on certificate uploads."""

from pathlib import Path

from sqlalchemy import func, select

from backend.app.models.entities import AuditorCertificate, StoredFile
from backend.app.services.storage import LocalFilesystemStorage, MAX_UPLOAD_BYTES, get_storage_adapter


def _login(client, org_id: int, username: str, password: str) -> dict[str, str]:
    r = client.post(
        "/api/v1/auth/login",
        json={"organization_id": org_id, "username": username, "password": password},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _build_multipart(boundary: str, fields: dict[str, str], filename: str, content_type: str, file_bytes: bytes) -> bytes:
    parts: list[bytes] = []
    for k, v in fields.items():
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{k}"\r\n\r\n'
            f"{v}\r\n".encode("utf-8")
        )
    parts.append(
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        f"Content-Type: {content_type}\r\n\r\n".encode("utf-8")
    )
    parts.append(file_bytes)
    parts.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts)


def test_approved_plan_blocks_add_patch_and_delete_items(api_ctx):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    admin_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")

    plan = client.post(
        "/api/v1/audit-plans",
        headers=admin_hdrs,
        json={"factory_id": ids["f1_id"], "year": 2026, "quarter": "Q2"},
    )
    assert plan.status_code == 201, plan.text
    pid = plan.json()["id"]

    # While OPEN: add and patch succeed
    it = client.post(
        f"/api/v1/audit-plans/{pid}/items",
        headers=admin_hdrs,
        json={
            "department_id": ids["d1_id"],
            "auditor_name": "Auditor A",
            "audit_number": "IA-PLAN-LOCK-1",
            "planned_date": "2026-06-15",
        },
    )
    assert it.status_code == 201, it.text
    iid = it.json()["id"]

    upd = client.patch(
        f"/api/v1/audit-plans/{pid}/items/{iid}",
        headers=admin_hdrs,
        json={"notes": "Updated before approval"},
    )
    assert upd.status_code == 200, upd.text

    # Approve plan
    app_r = client.post(f"/api/v1/audit-plans/{pid}/approve", headers=admin_hdrs)
    assert app_r.status_code == 200 and app_r.json()["status"] == "APPROVED"

    # After APPROVED: add, patch, and delete are all blocked with 409
    add_after = client.post(
        f"/api/v1/audit-plans/{pid}/items",
        headers=admin_hdrs,
        json={
            "department_id": ids["d1_id"],
            "auditor_name": "Auditor B",
            "audit_number": "IA-PLAN-LOCK-2",
            "planned_date": "2026-06-20",
        },
    )
    assert add_after.status_code == 409, add_after.text

    patch_after = client.patch(
        f"/api/v1/audit-plans/{pid}/items/{iid}",
        headers=admin_hdrs,
        json={"notes": "Tamper after approval"},
    )
    assert patch_after.status_code == 409, patch_after.text

    del_after = client.delete(f"/api/v1/audit-plans/{pid}/items/{iid}", headers=admin_hdrs)
    assert del_after.status_code == 409, del_after.text

    # Launching an audit from an APPROVED plan item still succeeds
    start_r = client.post(f"/api/v1/audit-plans/{pid}/items/{iid}/start-audit", headers=admin_hdrs)
    assert start_r.status_code == 201, start_r.text


def test_auditor_certificate_oversized_upload_returns_413_and_stores_nothing(api_ctx, tmp_path):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    sf = api_ctx["session_factory"]
    obj_root = tmp_path / "cert_objects"
    client.app.dependency_overrides[get_storage_adapter] = lambda: LocalFilesystemStorage(root_dir=str(obj_root))

    admin_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    aud = client.post(
        "/api/v1/auditors",
        headers=admin_hdrs,
        json={"factory_id": ids["f1_id"], "full_name": "Synthetic Cert Auditor"},
    )
    assert aud.status_code == 201, aud.text
    aud_id = aud.json()["id"]

    oversized_png = b"\x89PNG\r\n\x1a\n" + (b"\x00" * (MAX_UPLOAD_BYTES + 1024))
    boundary = "----IASysCertBoundary413"
    body = _build_multipart(
        boundary=boundary,
        fields={"cert_title": "Oversized Cert", "issuer": "Test Body"},
        filename="huge_cert.png",
        content_type="image/png",
        file_bytes=oversized_png,
    )

    def _chunks(data: bytes, step: int = 512 * 1024):
        for i in range(0, len(data), step):
            yield data[i : i + step]

    r = client.post(
        f"/api/v1/auditors/{aud_id}/certificates",
        headers={**admin_hdrs, "Content-Type": f"multipart/form-data; boundary={boundary}"},
        content=_chunks(body),
    )
    assert r.status_code == 413, r.text

    db = sf()
    try:
        assert int(db.execute(select(func.count(StoredFile.id))).scalar_one()) == 0
        assert int(db.execute(select(func.count(AuditorCertificate.id))).scalar_one()) == 0
    finally:
        db.close()

    disk_files = [p for p in obj_root.rglob("*") if p.is_file()] if obj_root.exists() else []
    assert disk_files == []
