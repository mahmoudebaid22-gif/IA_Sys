"""Tests for replacing all native window.prompt/window.confirm dialogs with unified in-page modals."""

import re


def test_frontend_contains_zero_native_prompt_confirm_or_alert_calls(api_ctx):
    client = api_ctx["client"]
    js = client.get("/portal/app.js").text

    assert "window.prompt" not in js
    assert "window.confirm" not in js
    assert "window.alert" not in js
    assert not re.search(r"(?<![.\w])(prompt|confirm|alert)\s*\(", js)


def test_frontend_includes_accessible_modal_markup_styles_and_helpers(api_ctx):
    client = api_ctx["client"]
    html = client.get("/portal/").text
    css = client.get("/portal/styles.css").text
    js = client.get("/portal/app.js").text

    assert 'id="app-modal-backdrop"' in html
    assert 'role="dialog"' in html
    assert 'aria-modal="true"' in html
    assert 'id="app-modal-form"' in html
    assert 'id="app-modal-fields"' in html
    assert 'id="app-modal-error"' in html

    assert ".modal-backdrop" in css
    assert ".modal-dialog" in css
    assert ".modal-footer" in css

    assert "function openFormModal(" in js
    assert "function openConfirmModal(" in js
