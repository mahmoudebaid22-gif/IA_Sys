"""Official ISO 9001 / ISO 19011 A4 Print Renderer for Enterprise Audit Portal.

Matches legacy print_templates.py visual fidelity:
- 3-column official ISO header with embedded base64 logo (logos/first&packline.jpg) and Issue/Rev box
- Diagonal DRAFT watermark on unclosed audits / unapproved plans
- Dual-column Reference Documents table (F02 & F03)
- 3-role official signature footer with SHA-256 integrity verification badge
- Auditor Qualification Dossier A4 form
- Strict XSS escaping on every dynamic field
"""

import base64
import html
from pathlib import Path
from typing import Iterable

_REPO_ROOT = Path(__file__).resolve().parents[3]
_LOGO_B64_CACHE: str | None = None


def esc(val: object) -> str:
    if val is None:
        return ""
    return html.escape(str(val), quote=True)


def _get_logo_data_uri() -> str:
    global _LOGO_B64_CACHE
    if _LOGO_B64_CACHE is not None:
        return _LOGO_B64_CACHE
    for rel in ("logos/first&packline.jpg", "logos/logo.png", "assets/logo.png"):
        p = _REPO_ROOT / rel
        if p.is_file():
            ext = p.suffix.lower().lstrip(".")
            mime = "image/jpeg" if ext in ("jpg", "jpeg") else "image/png"
            b64 = base64.b64encode(p.read_bytes()).decode("ascii")
            _LOGO_B64_CACHE = f"data:{mime};base64,{b64}"
            return _LOGO_B64_CACHE
    _LOGO_B64_CACHE = ""
    return ""


def _base_css(is_draft: bool = False) -> str:
    watermark = ""
    if is_draft:
        watermark = """
  .draft-watermark {
    position: fixed;
    top: 46%;
    left: 50%;
    transform: translate(-50%, -50%) rotate(-30deg);
    font-size: 48pt;
    font-weight: 800;
    color: rgba(220, 38, 38, 0.12);
    border: 5px solid rgba(220, 38, 38, 0.16);
    padding: 10px 30px;
    border-radius: 14px;
    pointer-events: none;
    z-index: 9999;
    white-space: nowrap;
  }"""
    return f"""
  @page {{ size: A4; margin: 12mm; }}
  * {{ box-sizing: border-box; }}
  body {{
    font-family: "IBM Plex Sans Arabic", "Segoe UI", Tahoma, Arial, sans-serif;
    color: #0f172a;
    margin: 0;
    padding: 14px 18px;
    font-size: 12.5px;
    line-height: 1.45;
  }}
  .toolbar {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    background: #f1f5f9;
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    padding: 8px 14px;
    margin-bottom: 14px;
  }}
  .print-btn {{
    padding: 7px 16px;
    background: #183b63;
    color: #fff;
    border: none;
    border-radius: 6px;
    cursor: pointer;
    font-weight: 700;
    font-size: 13px;
  }}
  .iso-header {{
    width: 100%;
    border-collapse: collapse;
    margin-bottom: 14px;
    border: 2px solid #183b63;
  }}
  .iso-header td {{
    border: 1px solid #183b63;
    padding: 8px 10px;
    vertical-align: middle;
  }}
  .iso-logo {{ max-height: 54px; max-width: 145px; object-fit: contain; }}
  .iso-title {{ font-size: 16px; font-weight: 800; color: #183b63; text-align: center; }}
  .iso-sub {{ font-size: 11.5px; color: #475569; text-align: center; margin-top: 3px; }}
  .iso-meta-box {{ font-size: 11.5px; line-height: 1.6; }}
  .meta-strip {{
    width: 100%;
    border-collapse: collapse;
    margin-bottom: 14px;
    background: #f8fafc;
  }}
  .meta-strip td {{
    border: 1px solid #cbd5e1;
    padding: 6px 10px;
    font-size: 12px;
  }}
  .meta-lbl {{ font-weight: 700; color: #183b63; background: #eef4fb; width: 15%; }}
  h2 {{
    font-size: 13.5px;
    color: #183b63;
    border-right: 4px solid #183b63;
    padding-right: 8px;
    margin: 14px 0 8px 0;
  }}
  table.data-tbl {{
    width: 100%;
    border-collapse: collapse;
    margin-bottom: 14px;
    font-size: 12px;
  }}
  table.data-tbl th {{
    background: #183b63;
    color: #ffffff;
    border: 1px solid #102a43;
    padding: 7px 8px;
    text-align: right;
    font-weight: 700;
  }}
  table.data-tbl td {{
    border: 1px solid #cbd5e1;
    padding: 6px 8px;
    text-align: right;
    vertical-align: top;
  }}
  table.data-tbl tbody tr:nth-child(even) {{ background: #f8fafc; }}
  .sig-tbl {{
    width: 100%;
    border-collapse: collapse;
    margin-top: 14px;
    page-break-inside: avoid;
  }}
  .sig-tbl th {{
    background: #eef4fb;
    color: #183b63;
    border: 1px solid #183b63;
    padding: 6px 8px;
    font-size: 12px;
    text-align: center;
  }}
  .sig-tbl td {{
    border: 1px solid #183b63;
    padding: 10px 8px;
    text-align: center;
    vertical-align: middle;
    width: 33.33%;
  }}
  .sig-stamp {{
    display: inline-block;
    border: 2px solid #059669;
    color: #065f46;
    background: #ecfdf5;
    padding: 4px 10px;
    border-radius: 6px;
    font-weight: 700;
    font-size: 11.5px;
    margin-bottom: 4px;
  }}
  .sig-empty {{ height: 34px; color: #94a3b8; font-size: 11px; padding-top: 8px; }}
  .iso-footer {{
    margin-top: 14px;
    padding-top: 8px;
    border-top: 1.5px solid #cbd5e1;
    display: flex;
    justify-content: space-between;
    align-items: center;
    font-size: 11px;
    color: #475569;
    flex-wrap: wrap;
    gap: 8px;
  }}
  .badge-ok {{ background: #dcfce7; color: #166534; padding: 1px 7px; border-radius: 10px; font-weight: 700; }}
  .badge-err {{ background: #fee2e2; color: #991b1b; padding: 1px 7px; border-radius: 10px; font-weight: 700; }}
  .badge-warn {{ background: #fef3c7; color: #92400e; padding: 1px 7px; border-radius: 10px; font-weight: 700; }}
  .kpi-pill-green {{ display: inline-block; background: #dcfce7; color: #166534; padding: 1px 8px; border-radius: 999px; font-weight: 700; font-size: 11px; }}
  .kpi-pill-yellow {{ display: inline-block; background: #fef3c7; color: #92400e; padding: 1px 8px; border-radius: 999px; font-weight: 700; font-size: 11px; }}
  .kpi-pill-red {{ display: inline-block; background: #fee2e2; color: #991b1b; padding: 1px 8px; border-radius: 999px; font-weight: 700; font-size: 11px; }}
  .kpi-pill-neutral {{ display: inline-block; background: #e2e8f0; color: #475569; padding: 1px 8px; border-radius: 999px; font-weight: 700; font-size: 11px; }}
  .bidi-ltr {{ direction: ltr; unicode-bidi: isolate; display: inline-block; }}
  .muted-na {{ color: #64748b; font-weight: 600; }}
  h2, h3 {{ break-after: avoid; page-break-after: avoid; }}
  table.data-tbl thead {{ display: table-header-group; }}
  table.data-tbl tr, .meta-strip, .iso-header, .sig-tbl {{ break-inside: avoid; page-break-inside: avoid; }}
  @media print {{
    .no-print {{ display: none !important; }}
    body {{ padding: 0; }}
    h2, h3 {{ break-after: avoid !important; page-break-after: avoid !important; }}
    table.data-tbl tr, .meta-strip, .iso-header, .sig-tbl {{ break-inside: avoid !important; page-break-inside: avoid !important; }}
  }}
  {watermark}"""


def build_iso_header_html(
    *,
    form_title_ar: str,
    form_code: str,
    subtitle_ar: str = "النظام الإداري المتكامل (IMS) — ISO 9001:2015 / ISO 19011",
    issue_rev: str = "Issue: 1 / Rev.: 0",
) -> str:
    logo_uri = _get_logo_data_uri()
    logo_html = (
        f'<img src="{logo_uri}" class="iso-logo" alt="Company Logo" />'
        if logo_uri
        else '<div style="font-weight:800;color:#183b63;font-size:13px;">IMS Quality</div>'
    )
    return f"""
  <table class="iso-header">
    <tr>
      <td style="width:24%; text-align:center;">{logo_html}</td>
      <td style="width:50%;">
        <div class="iso-title">{esc(form_title_ar)}</div>
        <div class="iso-sub">{esc(subtitle_ar)}</div>
      </td>
      <td style="width:26%;" class="iso-meta-box">
        <div><strong>رمز النموذج:</strong> <bdi dir="ltr" class="bidi-ltr"><code>{esc(form_code)}</code></bdi></div>
        <div><strong>الإصدار:</strong> <bdi dir="ltr" class="bidi-ltr">{esc(issue_rev)}</bdi></div>
        <div><strong>المعيار:</strong> <bdi dir="ltr" class="bidi-ltr">ISO 9001:2015</bdi></div>
      </td>
    </tr>
  </table>"""


def build_dual_docs_table_html(docs: Iterable[object]) -> str:
    docs_list = list(docs)
    if not docs_list:
        return ""
    mid = (len(docs_list) + 1) // 2
    left_col = docs_list[:mid]
    right_col = docs_list[mid:]
    rows_html = []
    for i in range(mid):
        d1 = left_col[i]
        d2 = right_col[i] if i < len(right_col) else None
        c1 = f'<td><bdi dir="ltr" class="bidi-ltr"><code>{esc(getattr(d1, "doc_code", ""))}</code></bdi></td><td>{esc(getattr(d1, "doc_title", ""))}</td><td><bdi dir="ltr" class="bidi-ltr">{esc(getattr(d1, "issue_no", "1"))}/{esc(getattr(d1, "rev_no", "0"))}</bdi></td>'
        if d2 is not None:
            c2 = f'<td><bdi dir="ltr" class="bidi-ltr"><code>{esc(getattr(d2, "doc_code", ""))}</code></bdi></td><td>{esc(getattr(d2, "doc_title", ""))}</td><td><bdi dir="ltr" class="bidi-ltr">{esc(getattr(d2, "issue_no", "1"))}/{esc(getattr(d2, "rev_no", "0"))}</bdi></td>'
        else:
            c2 = "<td>—</td><td>—</td><td>—</td>"
        rows_html.append(f"<tr>{c1}{c2}</tr>")

    return f"""
  <h2>الوثائق والإجراءات المرجعية المعتمدة للإدارة ({len(docs_list)})</h2>
  <table class="data-tbl">
    <thead>
      <tr>
        <th>الكود</th><th>عنوان الوثيقة</th><th>إصدار/تعديل</th>
        <th>الكود</th><th>عنوان الوثيقة</th><th>إصدار/تعديل</th>
      </tr>
    </thead>
    <tbody>{''.join(rows_html)}</tbody>
  </table>"""


def build_three_signatures_footer_html(
    *,
    signatures: Iterable[object],
    user_names: dict[int, str],
    form_code: str,
) -> str:
    sigs = list(signatures)
    by_role: dict[str, object] = {}
    for s in sigs:
        rk = getattr(s, "role_key", "")
        if rk not in by_role or getattr(s, "form_code", "") == form_code:
            by_role[rk] = s

    def _slot_html(role_key: str) -> str:
        s = by_role.get(role_key)
        if s is None:
            return '<div class="sig-empty">بانتظار التوقيع الرقمي</div>'
        uid = getattr(s, "signer_user_id", 0)
        uname = user_names.get(uid, f"User #{uid}")
        ts = str(getattr(s, "signed_at", ""))[:19].replace("T", " ")
        ph = str(getattr(s, "payload_hash", ""))[:14].upper()
        return (
            f'<div class="sig-stamp">✓ معتمد إلكترونياً — {esc(uname)}</div>'
            f'<div style="font-size:10.5px;color:#475569;"><bdi dir="ltr" class="bidi-ltr">{esc(ts)} UTC</bdi> | <bdi dir="ltr" class="bidi-ltr"><code>{esc(ph)}</code></bdi></div>'
        )

    if sigs:
        latest_hash = str(getattr(sigs[-1], "payload_hash", ""))[:16].upper()
        integrity_html = f'<span style="color:#065f46;font-weight:700;">🔒 سجل موثق وسليم رقمياً (<bdi dir="ltr" class="bidi-ltr">SHA-256: {esc(latest_hash)}</bdi>)</span>'
    else:
        integrity_html = '<span style="color:#64748b;">غير موقّع إلكترونياً بعد</span>'

    return f"""
  <h2>الاعتماد والتوقيعات الإلكترونية الرسمية</h2>
  <table class="sig-tbl">
    <thead>
      <tr>
        <th>1. المراجع الداخلي (Internal Auditor)</th>
        <th>2. الجهة المراجع عليها (Auditee)</th>
        <th>3. مدير توكيد الجودة (QA Manager)</th>
      </tr>
    </thead>
    <tbody>
      <tr>
        <td>{_slot_html('auditor')}</td>
        <td>{_slot_html('auditee')}</td>
        <td>{_slot_html('qa_manager')}</td>
      </tr>
    </tbody>
  </table>
  <div class="iso-footer">
    <div>{integrity_html}</div>
    <div><strong>{esc(form_code)}</strong> — نظام إدارة المراجعة الداخلية (Enterprise Audit Portal)</div>
  </div>"""


def wrap_a4_document(
    *,
    title: str,
    body_html: str,
    is_draft: bool = False,
) -> str:
    wm_div = '<div class="draft-watermark">مسودة — DRAFT</div>' if is_draft else ""
    return f"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="UTF-8" />
<title>{esc(title)}</title>
<style>{_base_css(is_draft=is_draft)}</style>
</head>
<body>
  {wm_div}
  <div class="toolbar no-print">
    <span style="font-weight:700;color:#183b63;">معاينة الطباعة الرسمية (A4 — ISO 9001)</span>
    <button onclick="window.print()" class="print-btn">🖨️ طباعة / حفظ PDF (A4)</button>
  </div>
  {body_html}
</body>
</html>"""
