"""Tests for Task 4: file upload hardening (entity allowlist, server-side binding, immutability, chunked size enforcement)."""

import os
from pathlib import Path

from sqlalchemy import func, select

from backend.app.core.security import hash_secret
from backend.app.models.entities import StoredFile, User, UserScopeAssignment
from backend.app.services.storage import LocalFilesystemStorage, MAX_UPLOAD_BYTES, get_storage_adapter

VALID_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def _login(client, org_id: int, username: str, password: str) -> dict[str, str]:
    r = client.post(
        "/api/v1/auth/login",
        json={"organization_id": org_id, "username": username, "password": password},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _create_user(
    session_factory,
    *,
    org_id: int,
    username: str,
    password: str,
    role_key: str,
    scope_mode: str,
    scopes: list[tuple[int | None, int | None]] | None = None,
) -> int:
    db = session_factory()
    try:
        u = User(
            organization_id=org_id,
            username=username,
            display_name=f"Synthetic {username}",
            email=f"{username}@example.local",
            role_key=role_key,
            scope_mode=scope_mode,
            password_hash=hash_secret(password),
        )
        db.add(u)
        db.flush()
        for fac_id, dept_id in (scopes or []):
            db.add(UserScopeAssignment(user_id=u.id, factory_id=fac_id, department_id=dept_id))
        db.commit()
        return u.id
    finally:
        db.close()


def _create_audit(client, headers: dict[str, str], factory_id: int, department_id: int, number: str) -> int:
    r = client.post(
        "/api/v1/audits",
        headers=headers,
        json={"factory_id": factory_id, "department_id": department_id, "audit_number": number},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _count_db_files(session_factory) -> int:
    db = session_factory()
    try:
        return int(db.execute(select(func.count(StoredFile.id))).scalar_one())
    finally:
        db.close()


def _count_disk_files(root_dir: Path) -> int:
    if not root_dir.exists():
        return 0
    return sum(1 for p in root_dir.rglob("*") if p.is_file())


def _build_multipart_body(
    *,
    boundary: str,
    fields: dict[str, str],
    filename: str,
    content_type: str,
    file_bytes: bytes,
) -> bytes:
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


def test_upload_unknown_entity_type_returns_422_and_stores_nothing(api_ctx, tmp_path):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    sf = api_ctx["session_factory"]
    obj_root = tmp_path / "objects"
    client.app.dependency_overrides[get_storage_adapter] = lambda: LocalFilesystemStorage(root_dir=str(obj_root))

    admin_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    r = client.post(
        "/api/v1/files/upload",
        headers=admin_hdrs,
        data={
            "factory_id": str(ids["f1_id"]),
            "department_id": str(ids["d1_id"]),
            "entity_type": "unknown_widget",
            "entity_id": "1",
        },
        files={"file": ("ev.png", VALID_PNG, "image/png")},
    )
    assert r.status_code == 422, r.text
    assert _count_db_files(sf) == 0
    assert _count_disk_files(obj_root) == 0


def test_upload_nonexistent_entity_returns_404_and_stores_nothing(api_ctx, tmp_path):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    sf = api_ctx["session_factory"]
    obj_root = tmp_path / "objects"
    client.app.dependency_overrides[get_storage_adapter] = lambda: LocalFilesystemStorage(root_dir=str(obj_root))

    admin_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")

    for etype, eid in [("audit", "999999"), ("capa", "999999"), ("audit", "not-an-id")]:
        r = client.post(
            "/api/v1/files/upload",
            headers=admin_hdrs,
            data={
                "factory_id": str(ids["f1_id"]),
                "department_id": str(ids["d1_id"]),
                "entity_type": etype,
                "entity_id": eid,
            },
            files={"file": ("ev.png", VALID_PNG, "image/png")},
        )
        assert r.status_code == 404, (etype, eid, r.status_code, r.text)

    assert _count_db_files(sf) == 0
    assert _count_disk_files(obj_root) == 0


def test_upload_to_audit_in_another_factory_returns_403_and_stores_nothing(api_ctx, tmp_path):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    sf = api_ctx["session_factory"]
    obj_root = tmp_path / "objects"
    client.app.dependency_overrides[get_storage_adapter] = lambda: LocalFilesystemStorage(root_dir=str(obj_root))

    admin1_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    auditee1_hdrs = _login(client, ids["org1_id"], "auditee1", "AuditeePass1!")
    admin2_hdrs = _login(client, ids["org2_id"], "admin2", "AdminPass2!")

    # Audit belongs to Factory 2 / Dept 2
    audit_f2_id = _create_audit(client, admin1_hdrs, ids["f2_id"], ids["d2_id"], "IA-UPLOAD-F2")

    # auditee1 (scoped only to F1/D1) tries to upload by spoofing their own F1/D1 -> 403
    r_spoof = client.post(
        "/api/v1/files/upload",
        headers=auditee1_hdrs,
        data={
            "factory_id": str(ids["f1_id"]),
            "department_id": str(ids["d1_id"]),
            "entity_type": "audit",
            "entity_id": str(audit_f2_id),
        },
        files={"file": ("spoof.png", VALID_PNG, "image/png")},
    )
    assert r_spoof.status_code == 403, r_spoof.text

    # auditee1 declares F2/D2 directly -> 403
    r_other = client.post(
        "/api/v1/files/upload",
        headers=auditee1_hdrs,
        data={
            "factory_id": str(ids["f2_id"]),
            "department_id": str(ids["d2_id"]),
            "entity_type": "audit",
            "entity_id": str(audit_f2_id),
        },
        files={"file": ("other.png", VALID_PNG, "image/png")},
    )
    assert r_other.status_code == 403, r_other.text

    # Cross-org admin2 tries to upload to org1's audit -> 403
    r_cross_org = client.post(
        "/api/v1/files/upload",
        headers=admin2_hdrs,
        data={
            "factory_id": str(ids["f_org2_id"]),
            "department_id": str(ids["d_org2_id"]),
            "entity_type": "audit",
            "entity_id": str(audit_f2_id),
        },
        files={"file": ("cross_org.png", VALID_PNG, "image/png")},
    )
    assert r_cross_org.status_code == 403, r_cross_org.text

    # In-scope admin1 declaring mismatched factory_id/department_id -> rejected (422)
    r_mismatch = client.post(
        "/api/v1/files/upload",
        headers=admin1_hdrs,
        data={
            "factory_id": str(ids["f1_id"]),
            "department_id": str(ids["d1_id"]),
            "entity_type": "audit",
            "entity_id": str(audit_f2_id),
        },
        files={"file": ("mismatch.png", VALID_PNG, "image/png")},
    )
    assert r_mismatch.status_code == 422, r_mismatch.text

    assert _count_db_files(sf) == 0
    assert _count_disk_files(obj_root) == 0


def test_upload_to_signed_audit_returns_409_and_stores_nothing(api_ctx, tmp_path):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    sf = api_ctx["session_factory"]
    obj_root = tmp_path / "objects"
    client.app.dependency_overrides[get_storage_adapter] = lambda: LocalFilesystemStorage(root_dir=str(obj_root))

    _create_user(
        sf,
        org_id=ids["org1_id"],
        username="auditor_up",
        password="AuditorPass1!",
        role_key="auditor",
        scope_mode="factories",
        scopes=[(ids["f1_id"], None)],
    )

    admin_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    auditor_hdrs = _login(client, ids["org1_id"], "auditor_up", "AuditorPass1!")

    aid = _create_audit(client, admin_hdrs, ids["f1_id"], ids["d1_id"], "IA-UPLOAD-SIGNED")

    # Sign the audit via the real API using an eligible auditor
    sign_r = client.post(
        f"/api/v1/audits/{aid}/signatures",
        headers=auditor_hdrs,
        json={"form_code": "IMP-IA-F04", "role_key": "auditor"},
    )
    assert sign_r.status_code == 201, sign_r.text

    # Uploading to a signed audit must be rejected with 409
    up_r = client.post(
        "/api/v1/files/upload",
        headers=admin_hdrs,
        data={
            "factory_id": str(ids["f1_id"]),
            "department_id": str(ids["d1_id"]),
            "entity_type": "audit",
            "entity_id": str(aid),
        },
        files={"file": ("after_sign.png", VALID_PNG, "image/png")},
    )
    assert up_r.status_code == 409, up_r.text
    assert _count_db_files(sf) == 0
    assert _count_disk_files(obj_root) == 0


def test_upload_oversized_body_missing_or_false_content_length_returns_413_and_stores_nothing(api_ctx, tmp_path):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    sf = api_ctx["session_factory"]
    obj_root = tmp_path / "objects"
    client.app.dependency_overrides[get_storage_adapter] = lambda: LocalFilesystemStorage(root_dir=str(obj_root))

    admin_hdrs = _login(client, ids["org1_id"], "admin1", "AdminPass1!")
    aid = _create_audit(client, admin_hdrs, ids["f1_id"], ids["d1_id"], "IA-UPLOAD-BIG")

    oversized_png = b"\x89PNG\r\n\x1a\n" + (b"\x00" * (MAX_UPLOAD_BYTES + 1024))
    boundary = "----IASysTestBoundary413"
    body = _build_multipart_body(
        boundary=boundary,
        fields={
            "factory_id": str(ids["f1_id"]),
            "department_id": str(ids["d1_id"]),
            "entity_type": "audit",
            "entity_id": str(aid),
        },
        filename="huge.png",
        content_type="image/png",
        file_bytes=oversized_png,
    )

    # Case 1: Missing Content-Length (streamed chunks)
    def _chunk_iter(data: bytes, step: int = 512 * 1024):
        for i in range(0, len(data), step):
            yield data[i : i + step]

    r_missing_cl = client.post(
        "/api/v1/files/upload",
        headers={
            **admin_hdrs,
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
        content=_chunk_iter(body),
    )
    assert r_missing_cl.status_code == 413, r_missing_cl.text
    assert _count_db_files(sf) == 0
    assert _count_disk_files(obj_root) == 0

    # Case 2: False (small) Content-Length header
    r_false_cl = client.post(
        "/api/v1/files/upload",
        headers={
            **admin_hdrs,
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Content-Length": "100",
        },
        content=body,
    )
    assert r_false_cl.status_code == 413, r_false_cl.text
    assert _count_db_files(sf) == 0
    assert _count_disk_files(obj_root) == 0
