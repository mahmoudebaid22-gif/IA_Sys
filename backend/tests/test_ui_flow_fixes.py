"""Tests for Priority 1 UI flow fixes: CAPA items viewer/DONE, owner_user_id selection, and audit/capa file upload."""


def test_portal_capa_items_panel_lists_and_marks_items_done(api_ctx):
    client = api_ctx["client"]
    html = client.get("/portal/").text
    js = client.get("/portal/app.js").text

    assert 'id="capa-items-section"' in html
    assert 'id="capa-items-tbody"' in html
    assert 'id="capa-items-close-btn"' in html

    assert "async function openCapaItems(" in js
    assert "async function loadCapaItems(" in js
    assert "/api/v1/capa-actions/${activeCapaForItems.id}/items" in js
    assert "/api/v1/capa-actions/${activeCapaForItems.id}/items/${it.id}" in js
    assert 'status: "DONE"' in js


def test_portal_capa_supports_owner_user_id_and_initial_status(api_ctx):
    client = api_ctx["client"]
    html = client.get("/portal/").text
    js = client.get("/portal/app.js").text

    assert 'id="capa-owner-user-id"' in html
    assert 'id="capa-initial-status"' in html
    assert "owner_user_id" in js
    assert "initial_status" in js


def test_portal_file_upload_supports_audit_and_capa_entities_with_scope_sync(api_ctx):
    client = api_ctx["client"]
    html = client.get("/portal/").text
    js = client.get("/portal/app.js").text

    assert 'id="file-entity-type"' in html
    assert 'value="audit"' in html
    assert 'value="capa"' in html
    assert '<select id="file-entity-id"' in html

    assert 'fd.append("entity_type", "capa")' not in js
    assert "function populateFileEntitySelect(" in js
