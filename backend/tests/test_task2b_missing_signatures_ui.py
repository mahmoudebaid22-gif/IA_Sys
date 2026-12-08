"""Minimal UI tests for Task 2b: missing signatures banner, mandatory F04 default, Close disable, and 403/409/422 messages."""

import re


def test_portal_calls_signature_status_and_defaults_to_mandatory_f04(api_ctx):
    client = api_ctx["client"]
    js = client.get("/portal/app.js").text

    # Calls GET /api/v1/audits/{id}/signature-status
    assert "/signature-status" in js
    # Defaults exec-sig-form-code to IMP-IA-F04 and labels F04 as mandatory, F02/F03 as optional
    assert "initSigFormSelectLabels" in js
    assert "إلزامي" in js
    assert "اختياري" in js
    assert '$("exec-sig-form-code").value = "IMP-IA-F04"' in js


def test_portal_renders_missing_slots_in_arabic_and_disables_close_until_complete(api_ctx):
    client = api_ctx["client"]
    js = client.get("/portal/app.js").text

    assert "SIGN_SLOT_LABELS_AR" in js
    assert "renderSignatureStatusBanner" in js
    assert "exec-sig-status-line" in js

    # Disables Close button while is_complete is false and sets explanatory title
    m = re.search(r"function\s+renderSignatureStatusBanner\s*\([^)]*\)\s*\{([\s\S]*?)\n  \}", js)
    assert m is not None, "renderSignatureStatusBanner not found in frontend/app.js"
    fn_body = m.group(1)
    assert "is_complete" in fn_body
    assert 'exec-close-audit-btn' in fn_body
    assert ".disabled" in fn_body
    assert "SIGN_SLOT_LABELS_AR" in fn_body
    # Must never render raw "IMP-IA-F04:auditor" codes in the banner
    assert "IMP-IA-F04:auditor" not in fn_body


def test_portal_handles_403_409_422_errors_readably(api_ctx):
    client = api_ctx["client"]
    js = client.get("/portal/app.js").text

    assert "formatSignError" in js
    m = re.search(r"function\s+formatSignError\s*\([^)]*\)\s*\{([\s\S]*?)\n  \}", js)
    assert m is not None
    fn_body = m.group(1)
    assert "403" in fn_body
    assert "409" in fn_body
    assert "422" in fn_body
