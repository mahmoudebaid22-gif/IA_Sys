from html.parser import HTMLParser
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
INDEX_HTML = REPO_ROOT / "frontend" / "index.html"


class _DashboardKpiParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._div_stack: list[str] = []
        self.kpi_grid_found = False
        self.kpi_grid_inside_dashboard = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "div":
            return
        attr_map = dict(attrs)
        div_id = attr_map.get("id") or ""
        if div_id == "kpi-grid":
            self.kpi_grid_found = True
            self.kpi_grid_inside_dashboard = "panel-dashboard" in self._div_stack
        self._div_stack.append(div_id)

    def handle_endtag(self, tag: str) -> None:
        if tag == "div" and self._div_stack:
            self._div_stack.pop()


def test_kpi_grid_is_nested_inside_panel_dashboard_only() -> None:
    html = INDEX_HTML.read_text(encoding="utf-8")
    parser = _DashboardKpiParser()
    parser.feed(html)

    assert parser.kpi_grid_found, "#kpi-grid element must exist in frontend/index.html"
    assert parser.kpi_grid_inside_dashboard, (
        "#kpi-grid must be nested inside #panel-dashboard so it only renders on the Dashboard tab"
    )
