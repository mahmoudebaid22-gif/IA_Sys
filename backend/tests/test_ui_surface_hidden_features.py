"""Tests for Priority 2 UI features: Pending VoE KPI card, signature history/reopen logs, SLA button, plan item & auditor edit."""


def test_portal_displays_pending_verification_capas_kpi_card(api_ctx):
    client = api_ctx["client"]
    js = client.get("/portal/app.js").text

    assert "kpis.pending_verification_capas" in js
    assert "بانتظار التحقق (VoE)" in js
    assert "Pending VoE" in js


def test_portal_audit_workspace_displays_signature_history_and_reopen_logs(api_ctx):
    client = api_ctx["client"]
    html = client.get("/portal/").text
    js = client.get("/portal/app.js").text

    assert 'id="exec-sig-history-box"' in html
    assert 'id="exec-sig-history-tbody"' in html
    assert 'id="exec-reopen-logs-tbody"' in html

    assert "/api/v1/audits/${auditId}/signature-history" in js
    assert "/api/v1/audits/${auditId}/reopen-logs" in js


def test_portal_capa_includes_sla_escalation_button(api_ctx):
    client = api_ctx["client"]
    html = client.get("/portal/").text
    js = client.get("/portal/app.js").text

    assert 'id="capa-sla-escalate-btn"' in html
    assert "/api/v1/capa-actions/escalate-overdue-voe" in js


import re


def test_portal_supports_editing_plan_items_and_auditors(api_ctx):
    client = api_ctx["client"]
    js = client.get("/portal/app.js").text

    assert re.search(r"apiFetch\(`/api/v1/audit-plans/\$\{activePlanForItems\.id\}/items/\$\{it\.id\}`,\s*\{\s*method:\s*\"PATCH\"", js)
    assert re.search(r"apiFetch\(`/api/v1/auditors/\$\{au\.id\}`,\s*\{\s*method:\s*\"PATCH\"", js)
