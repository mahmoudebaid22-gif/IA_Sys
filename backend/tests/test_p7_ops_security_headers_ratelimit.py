from backend.app.core.rate_limit import login_rate_limiter


def test_security_headers_and_request_id_present(api_ctx):
    client = api_ctx["client"]
    resp = client.get("/health/live", headers={"X-Request-ID": "trace-p7-001"})
    assert resp.status_code == 200
    assert resp.headers.get("x-request-id") == "trace-p7-001"
    assert resp.headers.get("x-content-type-options") == "nosniff"
    assert resp.headers.get("x-frame-options") == "DENY"
    assert resp.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
    assert "geolocation=()" in (resp.headers.get("permissions-policy") or "")


def test_oversized_content_length_rejected_with_413(api_ctx):
    client = api_ctx["client"]
    resp = client.post(
        "/api/v1/auth/login",
        headers={"Content-Length": str(25 * 1024 * 1024), "Content-Type": "application/json"},
        content=b"{}",
    )
    assert resp.status_code == 413


def test_login_rate_limiter_enforces_429_with_retry_after(api_ctx, monkeypatch):
    client = api_ctx["client"]
    ids = api_ctx["ids"]
    monkeypatch.setenv("LOGIN_RATE_LIMIT_MAX", "3")
    monkeypatch.setenv("LOGIN_RATE_LIMIT_WINDOW_SEC", "60")
    login_rate_limiter.reset()

    payload = {"organization_id": ids["org1_id"], "username": "admin1", "password": "WrongPassword!"}
    for _ in range(3):
        r = client.post("/api/v1/auth/login", json=payload)
        assert r.status_code == 401

    blocked = client.post("/api/v1/auth/login", json=payload)
    assert blocked.status_code == 429
    assert int(blocked.headers.get("retry-after", "0")) >= 1
