from html.parser import HTMLParser
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
INDEX_HTML = REPO_ROOT / "frontend" / "index.html"
STYLES_CSS = REPO_ROOT / "frontend" / "styles.css"


EXPECTED_LABELED_FIELD_IDS = [
    # Master Data — Factories (4)
    "m-fac-code",
    "m-fac-name",
    "m-fac-name-en",
    "m-fac-notes",
    # Master Data — Departments + filter (5)
    "m-dept-factory",
    "m-dept-name",
    "m-dept-manager",
    "m-dept-email",
    "m-dept-filter-fac",
    # Master Data — Documents + filters (8)
    "m-doc-factory",
    "m-doc-dept",
    "m-doc-code",
    "m-doc-title",
    "m-doc-issue",
    "m-doc-rev",
    "m-doc-filter-fac",
    "m-doc-filter-dept",
    # Audits — Create + Draft + Signature Form Code (6)
    "audit-factory",
    "audit-dept",
    "audit-num",
    "audit-notes",
    "exec-summary-notes",
    "exec-sig-form-code",
    # Plans — Create Plan + Plan Item (9)
    "plan-factory",
    "plan-year",
    "plan-quarter",
    "pi-dept",
    "pi-auditor",
    "pi-auditor-dept",
    "pi-audit-num",
    "pi-planned-date",
    "pi-notes",
    # CAPA — Create CAPA (7)
    "capa-audit-id",
    "capa-num",
    "capa-desc",
    "capa-responsible",
    "capa-owner-user-id",
    "capa-initial-status",
    "capa-due-date",
    # Qualifications — Auditor + Certificate (13)
    "aud-factory",
    "aud-name",
    "aud-code",
    "aud-job",
    "aud-dept",
    "aud-role",
    "aud-degree",
    "aud-status",
    "cert-title",
    "cert-issuer",
    "cert-issue",
    "cert-expiry",
    "cert-file",
    # Evidence Files — Upload (5)
    "file-entity-type",
    "file-entity-id",
    "file-factory",
    "file-dept",
    "file-input",
    # Checklists — Create Template + Save Response (10)
    "tpl-factory",
    "tpl-dept",
    "tpl-title",
    "tpl-clause",
    "tpl-question",
    "resp-audit-id",
    "resp-item-id",
    "resp-result",
    "resp-evidence",
    "resp-action",
    # Users — Create User (8)
    "u-username",
    "u-display",
    "u-email",
    "u-role",
    "u-scope-mode",
    "u-factory",
    "u-dept",
    "u-password",
]


class _FormLabelParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.labels_for: dict[str, str] = {}
        self.field_ids: set[str] = set()
        self.fields_in_group: set[str] = set()
        self._current_label_for: str | None = None
        self._current_label_text: list[str] = []
        self._group_depth = 0
        self._div_stack: list[bool] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if tag == "div":
            classes = (attr_map.get("class") or "").split()
            is_group = "field-group" in classes
            self._div_stack.append(is_group)
            if is_group:
                self._group_depth += 1
        elif tag == "label":
            target = attr_map.get("for")
            if target:
                self._current_label_for = target
                self._current_label_text = []
        elif tag in {"input", "select", "textarea"}:
            fid = attr_map.get("id")
            if fid:
                self.field_ids.add(fid)
                if self._group_depth > 0:
                    self.fields_in_group.add(fid)

    def handle_endtag(self, tag: str) -> None:
        if tag == "div" and self._div_stack:
            if self._div_stack.pop():
                self._group_depth -= 1
        elif tag == "label" and self._current_label_for is not None:
            text = "".join(self._current_label_text).strip()
            self.labels_for[self._current_label_for] = text
            self._current_label_for = None
            self._current_label_text = []

    def handle_data(self, data: str) -> None:
        if self._current_label_for is not None:
            self._current_label_text.append(data)


def test_all_75_form_fields_have_explicit_labels_above_them() -> None:
    assert len(EXPECTED_LABELED_FIELD_IDS) == 75
    html = INDEX_HTML.read_text(encoding="utf-8")
    parser = _FormLabelParser()
    parser.feed(html)

    missing_fields = [fid for fid in EXPECTED_LABELED_FIELD_IDS if fid not in parser.field_ids]
    assert not missing_fields, f"Missing expected field IDs in index.html: {missing_fields}"

    missing_labels = [
        fid
        for fid in EXPECTED_LABELED_FIELD_IDS
        if not parser.labels_for.get(fid, "").strip()
    ]
    assert not missing_labels, f"Fields missing visible <label for='...'>: {missing_labels}"

    missing_groups = [
        fid for fid in EXPECTED_LABELED_FIELD_IDS if fid not in parser.fields_in_group
    ]
    assert not missing_groups, f"Fields not wrapped in .field-group: {missing_groups}"


def test_styles_css_defines_form_grid_and_field_group() -> None:
    css = STYLES_CSS.read_text(encoding="utf-8")
    assert ".form-grid" in css
    assert ".field-group" in css
    assert ".form-actions" in css
