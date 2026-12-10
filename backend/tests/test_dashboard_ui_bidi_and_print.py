from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
INDEX_HTML = REPO_ROOT / "frontend" / "index.html"
STYLES_CSS = REPO_ROOT / "frontend" / "styles.css"
APP_JS = REPO_ROOT / "frontend" / "app.js"


def test_dashboard_html_has_include_drafts_toggle_and_matrix_print_wrapper() -> None:
    html = INDEX_HTML.read_text(encoding="utf-8")
    assert 'id="dash-filter-include-drafts"' in html
    assert 'id="dash-draft-badge"' in html
    assert 'class="matrix-section"' in html
    # Checkbox must be unchecked by default
    idx = html.index('id="dash-filter-include-drafts"')
    snippet = html[max(0, idx - 80) : idx + 120]
    assert "checked" not in snippet.lower()


def test_styles_css_has_bidi_ltr_neutral_na_compact_empty_and_print_guards() -> None:
    css = STYLES_CSS.read_text(encoding="utf-8")
    assert ".bidi-ltr" in css
    assert "unicode-bidi: isolate" in css
    assert ".kpi-val-na" in css
    assert ".chart-empty" in css
    assert ".td-nowrap" in css
    assert "@media print" in css
    print_block = css[css.index("@media print") :]
    assert "break-inside: avoid" in print_block
    assert "page-break-inside: avoid" in print_block
    assert "break-after: avoid" in print_block
    assert "page-break-after: avoid" in print_block
    assert ".chart-card" in print_block
    assert ".synth-card" in print_block
    # Grid containers must switch to block in print so break-inside works reliably
    assert ".charts-grid" in print_block
    assert "display: block" in print_block


def test_app_js_uses_bidi_helpers_null_safe_pct_and_clean_summary_and_alerts() -> None:
    js = APP_JS.read_text(encoding="utf-8")
    assert "function bidiEl(" in js
    assert "function fmtFraction(" in js
    assert "function fmtPct(" in js
    assert "include_drafts" in js
    assert "open_manual_capas" in js
    assert "chart-empty" in js
    assert "td-nowrap" in js
    # Ensure Chart.js has layout padding so Arabic month labels never clip
    assert "layout:" in js and "padding:" in js
    # Ensure SLA alert uses isolated BiDi date and properly closed parenthesis
    assert "تم فحص تأخر التحقق" in js
    assert "showMsgParts(" in js
