import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.api.deps import get_db
from backend.app.core.rate_limit import login_rate_limiter
from backend.app.core.security import hash_secret
from backend.app.db.session import Base
from backend.app.main import create_app
from backend.app.models.entities import Department, Factory, Organization, User, UserScopeAssignment


@pytest.fixture()
def api_ctx():
    """Isolated synthetic database (PostgreSQL when TEST_DATABASE_URL is set, else SQLite in-memory)."""
    login_rate_limiter.reset()
    test_db_url = os.environ.get("TEST_DATABASE_URL", "").strip()
    if test_db_url:
        engine = create_engine(test_db_url, future=True, pool_pre_ping=True)
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)
    else:
        engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
            future=True,
        )
        Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    db = TestingSession()
    org1 = Organization(name="Synthetic Org 1")
    org2 = Organization(name="Synthetic Org 2")
    db.add_all([org1, org2])
    db.flush()

    f1 = Factory(organization_id=org1.id, code="F-01", name="Alpha Plant")
    f2 = Factory(organization_id=org1.id, code="F-02", name="Beta Plant")
    f_org2 = Factory(organization_id=org2.id, code="O2-01", name="Other Org Plant")
    db.add_all([f1, f2, f_org2])
    db.flush()

    d1 = Department(organization_id=org1.id, factory_id=f1.id, name="Production")
    d2 = Department(organization_id=org1.id, factory_id=f2.id, name="Maintenance")
    d_org2 = Department(organization_id=org2.id, factory_id=f_org2.id, name="Quality")
    db.add_all([d1, d2, d_org2])
    db.flush()

    admin1 = User(
        organization_id=org1.id,
        username="admin1",
        display_name="Org1 Admin",
        email="admin1@example.local",
        role_key="admin",
        scope_mode="all",
        password_hash=hash_secret("AdminPass1!"),
    )
    auditee_f1_d1 = User(
        organization_id=org1.id,
        username="auditee1",
        display_name="Alpha Prod Auditee",
        email="auditee1@example.local",
        role_key="auditee",
        scope_mode="factory_dept",
        password_hash=hash_secret("AuditeePass1!"),
    )
    empty_scope_user = User(
        organization_id=org1.id,
        username="empty_scope",
        display_name="Empty Scope Auditor",
        email="empty@example.local",
        role_key="auditor",
        scope_mode="factories",
        password_hash=hash_secret("EmptyPass1!"),
    )
    admin2 = User(
        organization_id=org2.id,
        username="admin2",
        display_name="Org2 Admin",
        email="admin2@example.local",
        role_key="admin",
        scope_mode="all",
        password_hash=hash_secret("AdminPass2!"),
    )
    db.add_all([admin1, auditee_f1_d1, empty_scope_user, admin2])
    db.flush()

    db.add(UserScopeAssignment(user_id=auditee_f1_d1.id, factory_id=f1.id, department_id=d1.id))
    db.commit()

    ids = {
        "org1_id": org1.id,
        "org2_id": org2.id,
        "f1_id": f1.id,
        "f2_id": f2.id,
        "f_org2_id": f_org2.id,
        "d1_id": d1.id,
        "d2_id": d2.id,
        "d_org2_id": d_org2.id,
        "admin1_id": admin1.id,
        "auditee1_id": auditee_f1_d1.id,
        "admin2_id": admin2.id,
    }
    db.close()

    app = create_app()

    def _override_get_db():
        s = TestingSession()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override_get_db
    client = TestClient(app)
    try:
        yield {"client": client, "ids": ids, "session_factory": TestingSession}
    finally:
        client.close()
        engine.dispose()


def complete_required_signatures(
    client: TestClient,
    org_id: int,
    audit_id: int,
    admin_hdrs: dict[str, str],
    auditee_hdrs: dict[str, str] | None = None,
) -> None:
    """Helper for tests: sign all missing required slots on an audit using distinct eligible signers."""
    status_resp = client.get(f"/api/v1/audits/{audit_id}/signature-status", headers=admin_hdrs)
    assert status_resp.status_code == 200, status_resp.text
    missing = status_resp.json()["missing"]
    if not missing:
        return

    def _ensure_and_login(username: str, role_key: str, password: str) -> dict[str, str]:
        client.post(
            "/api/v1/users",
            headers=admin_hdrs,
            json={
                "username": username,
                "display_name": f"Helper {role_key}",
                "email": f"{username}@example.local",
                "role_key": role_key,
                "scope_mode": "all",
                "password": password,
                "scopes": [],
            },
        )
        r = client.post(
            "/api/v1/auth/login",
            json={"organization_id": org_id, "username": username, "password": password},
        )
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    role_hdrs: dict[str, dict[str, str]] = {}
    if auditee_hdrs is not None:
        role_hdrs["auditee"] = auditee_hdrs

    for slot in missing:
        rk = slot["role_key"]
        fc = slot["form_code"]
        if rk not in role_hdrs:
            if rk == "auditor":
                role_hdrs[rk] = _ensure_and_login("sig_helper_auditor", "auditor", "HelperAud!1")
            elif rk == "qa_manager":
                role_hdrs[rk] = _ensure_and_login("sig_helper_qm", "quality_manager", "HelperQm!1")
            elif rk == "auditee":
                r = client.post(
                    "/api/v1/auth/login",
                    json={"organization_id": org_id, "username": "auditee1", "password": "AuditeePass1!"},
                )
                assert r.status_code == 200, r.text
                role_hdrs[rk] = {"Authorization": f"Bearer {r.json()['access_token']}"}
        res = client.post(
            f"/api/v1/audits/{audit_id}/signatures",
            headers=role_hdrs[rk],
            json={"form_code": fc, "role_key": rk},
        )
        assert res.status_code == 201, res.text
