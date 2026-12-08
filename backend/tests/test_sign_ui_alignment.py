"""Minimal UI alignment tests for Task 1b: frontend/app.js signature slot eligibility and 403/409 handling."""

import re


def test_portal_sign_ui_maps_eligible_slots_and_excludes_admin_viewer(api_ctx):
    client = api_ctx["client"]
    resp = client.get("/portal/app.js")
    assert resp.status_code == 200
    js = resp.text

    # Dedicated server-aligned slot mapping must exist
    assert "ROLE_TO_SIGN_SLOT" in js
    assert "eligibleSignSlotForRole" in js

    # Extract ROLE_TO_SIGN_SLOT object literal and verify exact keys/values
    m = re.search(r"const\s+ROLE_TO_SIGN_SLOT\s*=\s*\{([^}]*)\}", js, re.S)
    assert m is not None, "ROLE_TO_SIGN_SLOT map not found in frontend/app.js"
    body = m.group(1)
    assert re.search(r'auditor\s*:\s*["\']auditor["\']', body)
    assert re.search(r'auditee\s*:\s*["\']auditee["\']', body)
    assert re.search(r'quality_manager\s*:\s*["\']qa_manager["\']', body)
    # Admin and viewer must NOT be mapped to any signature slot
    assert "admin" not in body
    assert "viewer" not in body


def test_portal_sign_ui_removes_unsafe_role_fallback_and_overwrite_button(api_ctx):
    client = api_ctx["client"]
    js = client.get("/portal/app.js").text

    # Old broken quick-sign fallback that sent "auditor" for quality_manager/admin/viewer must be gone
    assert 'currentUser.role_key === "auditee" ? "auditee" : "auditor"' not in js
    # Old overwrite button label on already-signed slots must be gone (409 on backend)
    assert "تحديث التوقيع" not in js


def test_portal_sign_ui_handles_403_and_409_errors_with_status(api_ctx):
    client = api_ctx["client"]
    js = client.get("/portal/app.js").text

    # apiFetch must preserve HTTP status on thrown Error objects
    assert "err.status = resp.status" in js
    # Dedicated sign error formatter handling both 403 and 409 clearly
    assert "formatSignError" in js
    m = re.search(r"function\s+formatSignError\s*\([^)]*\)\s*\{([\s\S]*?)\n  \}", js)
    assert m is not None, "formatSignError helper not found in frontend/app.js"
    fn_body = m.group(1)
    assert "403" in fn_body
    assert "409" in fn_body


def test_portal_sign_ui_form_change_rerenders_slots_without_reopening_workspace(api_ctx):
    client = api_ctx["client"]
    js = client.get("/portal/app.js").text

    m = re.search(
        r'\$\("exec-sig-form-code"\)\.addEventListener\("change",\s*\(\)\s*=>\s*\{([\s\S]*?)\n  \}\);',
        js,
    )
    assert m is not None, "exec-sig-form-code change listener not found"
    listener_body = m.group(1)
    assert "renderExecSignatures" in listener_body
    assert "openAuditWorkspace" not in listener_body

