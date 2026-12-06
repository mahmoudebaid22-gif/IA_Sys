import os
import json
import html
from datetime import datetime
from database import get_org_profile
from utils import (
    clean_text,
    img_to_base64,
    format_date_ar,
    get_role_signature_record,
    get_local_font_css,
    compute_audit_payload_hash,
)


def _esc(val) -> str:
    """تنظيف النصوص قبل إدراجها في HTML لمنع كسر الجداول أو ثغرات XSS."""
    if val is None:
        return ""
    return html.escape(str(val), quote=True)


def _esc_multiline(val) -> str:
    """تنظيف النصوص متعددة الأسطر مع الحفاظ على فواصل الأسطر."""
    if val is None:
        return ""
    return html.escape(str(val), quote=True).replace("\n", "<br>")


def _resolve_logo_b64(filename: str) -> str:
    for candidate in (
        filename,
        os.path.join("logos", filename),
        os.path.join("assets", filename),
        os.path.join("assets", "logos", filename),
    ):
        b64 = img_to_base64(candidate)
        if b64:
            return b64
    return ""


def _resolve_docs_list(header: dict, docs: list) -> list:
    """
    إذا كانت المراجعة مغلقة ولها لقطة محفوظة (docs_snapshot_json)، نستخدمها لحماية السجل التاريخي.
    """
    status = str(header.get("workflow_status") or "").strip().upper()
    snap_raw = str(header.get("docs_snapshot_json") or "").strip()
    if status in ("CLOSE", "CLOSED") and snap_raw:
        try:
            parsed = json.loads(snap_raw)
            if isinstance(parsed, list) and parsed:
                return parsed
        except Exception:
            pass
    return docs or []


def _render_signature_block(sig_record: dict, fallback_date: str):
    sig_b64 = sig_record.get("sig_b64", "")
    signer_name = _esc(clean_text(sig_record.get("name", "")))
    signed_dt = _esc(sig_record.get("date") or fallback_date)

    if sig_b64:
        sig_visual = f'<img src="{sig_b64}" class="sig-img" alt="توقيع {signer_name}">'
    elif sig_record.get("signed") and signer_name:
        sig_visual = f'<div class="sig-stamp">معتمد إلكترونياً — {signer_name}</div>'
    else:
        sig_visual = '<div style="height: 36px;"></div>'

    return sig_visual, signer_name, signed_dt


def _build_integrity_badge(sig_records: list, current_hash: str) -> str:
    """
    بناء شارة التحقق الرقمي (SHA-256) في تذييل النموذج للتأكد من عدم تعديل البيانات بعد التوقيع.
    """
    hashed_sigs = [s for s in sig_records if s.get("signed") and s.get("payload_hash")]
    if not hashed_sigs:
        signed_any = any(s.get("signed") for s in sig_records)
        if signed_any:
            return '<span style="color:#1b365d;">✓ موقّع إلكترونياً</span>'
        return '<span style="color:#64748b;">غير موقّع بعد</span>'

    all_match = all(s["payload_hash"] == current_hash for s in hashed_sigs)
    short_hash = current_hash[:12].upper()
    if all_match:
        return f'<span style="color:#155724;">🔒 سجل موثق وسليم (SHA256: {short_hash})</span>'
    return f'<span style="color:#b91c1c; background:#fee2e2; padding:1px 6px; border-radius:3px;">⚠️ تنبيه: تم تعديل البيانات بعد التوقيع!</span>'


def _get_print_css(is_draft: bool = False) -> str:
    local_fonts = get_local_font_css()
    watermark_css = ""
    if is_draft:
        watermark_css = """
        .draft-watermark {
            position: fixed;
            top: 46%;
            left: 50%;
            transform: translate(-50%, -50%) rotate(-32deg);
            font-size: 46pt;
            font-weight: 800;
            color: rgba(220, 38, 38, 0.13);
            border: 5px solid rgba(220, 38, 38, 0.16);
            padding: 12px 32px;
            border-radius: 14px;
            pointer-events: none;
            z-index: 9999;
            white-space: nowrap;
            user-select: none;
        }
        """

    return f"""
<style>
    {local_fonts}
    * {{
        box-sizing: border-box;
        font-family: 'Cairo', 'Segoe UI', Tahoma, Arial, sans-serif;
    }}
    body {{
        direction: rtl;
        margin: 0;
        padding: 12px;
        background: #e9ecef;
        color: #000;
        font-size: 10.6pt;
    }}
    .toolbar {{
        background: #0F172A;
        color: #fff;
        padding: 10px 18px;
        border-radius: 8px;
        margin: 0 auto 14px auto;
        max-width: 210mm;
        display: flex;
        justify-content: space-between;
        align-items: center;
        box-shadow: 0 2px 8px rgba(0,0,0,0.25);
        gap: 10px;
    }}
    .toolbar button {{
        background: #10B981;
        color: #fff;
        border: none;
        padding: 8px 20px;
        font-size: 14px;
        font-weight: 700;
        border-radius: 6px;
        cursor: pointer;
        font-family: 'Cairo', 'Segoe UI', Tahoma, sans-serif;
    }}
    .toolbar button:hover {{
        background: #059669;
    }}
    .draft-badge-bar {{
        background: #FEF2F2;
        color: #991B1B;
        border: 1.5px solid #DC2626;
        padding: 6px 12px;
        border-radius: 6px;
        margin-bottom: 8px;
        font-weight: 700;
        font-size: 9.5pt;
        text-align: center;
    }}
    .a4-container {{
        width: 210mm;
        min-height: 297mm;
        background: #fff;
        margin: 0 auto;
        padding: 8mm 10mm;
        box-shadow: 0 0 12px rgba(0,0,0,0.15);
        position: relative;
    }}
    {watermark_css}
    table {{
        width: 100%;
        border-collapse: collapse;
        margin-bottom: 6px;
    }}
    th, td {{
        border: 1.2px solid #000;
        padding: 3.5px 5px;
        vertical-align: middle;
        text-align: center;
        line-height: 1.3;
    }}
    th {{
        background-color: #e8eef5;
        font-weight: 700;
    }}
    .text-right {{ text-align: right !important; }}
    .text-center {{ text-align: center !important; }}
    .bold {{ font-weight: 700; }}
    .bg-gray {{ background-color: #f2f4f7; }}
    .bg-header {{ background-color: #dce6f1; }}

    .doc-header-table td {{ padding: 4px 6px; }}
    .company-name-ar {{ font-size: 9.5pt; font-weight: 800; margin: 1px 0; }}
    .company-name-en {{ font-size: 7.8pt; font-weight: 700; direction: ltr; margin: 1px 0; }}
    .form-main-title {{ font-size: 15pt; font-weight: 800; margin: 4px 0; color: #000; }}
    .logo-img {{ max-height: 48px; max-width: 125px; object-fit: contain; mix-blend-mode: multiply; }}
    .sig-img {{
        max-height: 46px;
        max-width: 135px;
        object-fit: contain;
        display: block;
        margin: 2px auto;
        mix-blend-mode: multiply;
    }}
    .sig-stamp {{
        display: inline-block;
        border: 1.5px solid #1b365d;
        color: #1b365d;
        font-size: 8.5pt;
        font-weight: 700;
        padding: 2px 10px;
        border-radius: 4px;
        margin: 4px auto;
    }}

    .doc-footer {{
        margin-top: 8px;
        border-top: 1.3px solid #000;
        padding-top: 3px;
        display: flex;
        justify-content: space-between;
        align-items: center;
        font-size: 8.5pt;
        font-weight: 700;
    }}

    .docs-dual-table th, .docs-dual-table td {{ font-size: 8.8pt; padding: 2.2px 3.5px; }}
    .checklist-table th, .checklist-table td {{ font-size: 9.2pt; padding: 3.5px 4.5px; }}
    .schedule-table th, .schedule-table td {{ font-size: 9.5pt; padding: 4.5px 5px; }}

    .folder-copy-btn {{
        color: #1b365d;
        cursor: pointer;
        font-weight: 700;
        text-decoration: underline dotted;
    }}
    .folder-copy-btn:hover {{
        color: #059669;
    }}

    @media print {{
        @page {{
            size: A4 portrait;
            margin: 7mm;
        }}
        body {{
            background: #fff;
            padding: 0;
            margin: 0;
        }}
        .toolbar, .draft-badge-bar {{
            display: none !important;
        }}
        .a4-container {{
            width: 100%;
            min-height: auto;
            box-shadow: none;
            padding: 0;
            margin: 0;
        }}
        tr {{
            page-break-inside: avoid;
        }}
        thead {{
            display: table-header-group;
        }}
    }}
</style>
"""


def build_header_html(
    form_title: str,
    doc_code: str = "",
    doc_date: str = "",
    page_info: str = "Page 1 of 1",
    is_plan: bool = False,
    org_profile: dict | None = None,
) -> str:
    prof = org_profile if org_profile is not None else get_org_profile()
    logo1_path = str(prof.get("org_logo1_path") or "").strip()
    logo2_path = str(prof.get("org_logo2_path") or "").strip()
    c1_ar = str(prof.get("org_company1_ar") or prof.get("org_name_ar") or "").strip()
    c1_en = str(prof.get("org_company1_en") or prof.get("org_name_en") or "").strip()
    c2_ar = str(prof.get("org_company2_ar") or "").strip()
    c2_en = str(prof.get("org_company2_en") or "").strip()
    ims_title = str(prof.get("org_ims_title_ar") or "النظام الإداري المتكامل (IMS)").strip()
    issue_rev = str(prof.get("form_issue_rev") or "Issue: 1 / Rev.: 0").strip()

    logo1_b64 = _resolve_logo_b64(logo1_path) if logo1_path else ""
    logo2_b64 = _resolve_logo_b64(logo2_path) if logo2_path else ""

    logo1_tag = (
        f'<img src="{logo1_b64}" class="logo-img" alt="{_esc(c1_en or c1_ar or "Logo")}">'
        if logo1_b64
        else f'<div style="font-size:12pt;font-weight:900;color:#1b365d;">{_esc(c1_en or c1_ar or "QMS")}</div>'
    )
    logo2_tag = (
        f'<img src="{logo2_b64}" class="logo-img" alt="{_esc(c2_en or c2_ar or "Logo 2")}">'
        if logo2_b64
        else f'<div style="font-size:12pt;font-weight:900;color:#8b1e24;">{_esc(c2_en or c2_ar)}</div>'
    )

    safe_title = _esc(form_title)
    safe_code = _esc(doc_code)
    safe_date = _esc(doc_date)
    safe_page = _esc(page_info)
    has_dual = bool(c2_ar)

    if is_plan:
        right_company_block = (
            f"""
                        <tr>
                            <td colspan="2" style="border-top: none; border-left: none; border-right: none; padding: 4px;">
                                {logo2_tag}
                                <div class="company-name-ar" style="font-size: 8.8pt;">{_esc(c2_ar)}</div>
                                <div class="company-name-en" style="font-size: 7.2pt;">{_esc(c2_en)}</div>
                            </td>
                        </tr>
            """
            if has_dual
            else ""
        )
        return f"""
        <table class="doc-header-table">
            <tr>
                <td style="width: 28%;">
                    {logo1_tag}
                    <div class="company-name-ar">{_esc(c1_ar)}</div>
                    <div class="company-name-en">{_esc(c1_en)}</div>
                </td>
                <td style="width: 44%;">
                    <div style="font-size: 10pt; font-weight: 700; color: #1b365d;">{_esc(ims_title)}</div>
                    <div class="form-main-title">{safe_title}</div>
                    <div style="font-size: 9.5pt; font-weight: 700;">كود النموذج: <span dir="ltr">{safe_code}</span></div>
                </td>
                <td style="width: 28%; padding: 0;">
                    <table style="margin: 0; border: none; width: 100%;">
                        {right_company_block}
                        <tr>
                            <td class="bg-gray bold" style="border-right: none; font-size: 8.5pt; width: 50%;">كود الوثيقة</td>
                            <td style="border-left: none; font-size: 8.5pt; font-weight: 700;" dir="ltr">{safe_code}</td>
                        </tr>
                        <tr>
                            <td class="bg-gray bold" style="border-right: none; font-size: 8.5pt;">الإصدار / المراجعة</td>
                            <td style="border-left: none; font-size: 8.5pt; font-weight: 700;" dir="ltr">{_esc(issue_rev)}</td>
                        </tr>
                        <tr>
                            <td class="bg-gray bold" style="border-right: none; font-size: 8.5pt;">تاريخ الإصدار</td>
                            <td style="border-left: none; font-size: 8.5pt;">{safe_date}</td>
                        </tr>
                        <tr>
                            <td class="bg-gray bold" style="border-right: none; border-bottom: none; font-size: 8.5pt;">رقم الصفحة</td>
                            <td style="border-left: none; border-bottom: none; font-size: 8.5pt;" dir="ltr">{safe_page}</td>
                        </tr>
                    </table>
                </td>
            </tr>
        </table>
        """

    if has_dual:
        return f"""
        <table class="doc-header-table">
            <tr>
                <td style="width: 30%;">
                    {logo1_tag}
                    <div class="company-name-ar">{_esc(c1_ar)}</div>
                    <div class="company-name-en">{_esc(c1_en)}</div>
                </td>
                <td style="width: 40%;">
                    <div class="form-main-title">{safe_title}</div>
                </td>
                <td style="width: 30%;">
                    {logo2_tag}
                    <div class="company-name-ar">{_esc(c2_ar)}</div>
                    <div class="company-name-en">{_esc(c2_en)}</div>
                </td>
            </tr>
        </table>
        """

    return f"""
    <table class="doc-header-table">
        <tr>
            <td style="width: 30%;">
                {logo1_tag}
                <div class="company-name-ar">{_esc(c1_ar)}</div>
                <div class="company-name-en">{_esc(c1_en)}</div>
            </td>
            <td style="width: 46%;">
                <div style="font-size: 9.5pt; font-weight: 700; color: #1b365d;">{_esc(ims_title)}</div>
                <div class="form-main-title">{safe_title}</div>
            </td>
            <td style="width: 24%;">
                <div style="font-size: 8.8pt; font-weight: 700;" dir="ltr">{safe_code or _esc(prof.get('org_standard_label', 'ISO 9001 / 19011'))}</div>
                <div style="font-size: 8.2pt; color: #475569; margin-top: 3px;" dir="ltr">{_esc(issue_rev)}</div>
            </td>
        </tr>
    </table>
    """


def render_schedule_matrix_html(
    schedule_rows: list,
    network_path: str = "",
    factory_label: str = "",
    cycle_label: str = "",
    plan_status: str = "OPEN",
) -> str:
    is_draft = str(plan_status or "").strip().upper() not in ("CLOSE", "CLOSED", "APPROVED")
    watermark_html = '<div class="draft-watermark">مسودة غير معتمدة — DRAFT</div>' if is_draft else ""
    draft_banner = (
        '<div class="draft-badge-bar">⚠️ تنبيه: هذه الخطة في وضع المسودة (OPEN) ولم يتم اعتمادها نهائياً بعد.</div>'
        if is_draft
        else ""
    )

    rows_html = ""
    net_accessible = os.path.exists(network_path) if network_path else False

    for idx, r in enumerate(schedule_rows, 1):
        p_date = _esc(format_date_ar(r.get("planned_date", "")))
        p_day = _esc(r.get("planned_day", ""))
        a_date = _esc(format_date_ar(r.get("actual_date", "")))
        a_day = _esc(r.get("actual_day", ""))
        raw_aud_name = clean_text(r.get("auditor_name", ""))
        aud_name = _esc(raw_aud_name)

        row_style = 'style="background-color: #eef9f1;"' if a_date else ""
        aud_cell_style = ""
        aud_cell_html = aud_name

        if network_path and raw_aud_name:
            full_folder = os.path.join(network_path, raw_aud_name)
            escaped_path_js = _esc(full_folder.replace("\\", "\\\\"))
            if net_accessible and os.path.isdir(full_folder):
                aud_cell_html = (
                    f'<span class="folder-copy-btn" onclick="copyFolderPath(\'{escaped_path_js}\')" '
                    f'title="اضغط لنسخ مسار ملف تأهيل المراجع: {_esc(full_folder)}">{aud_name} 📋</span>'
                )
            else:
                aud_cell_style = 'style="background-color: #ffc8c8;"'
                aud_cell_html = (
                    f'<span class="folder-copy-btn" onclick="copyFolderPath(\'{escaped_path_js}\')" '
                    f'title="المجلد غير موجود على الشبكة — اضغط لنسخ المسار">{aud_name} ⚠️</span>'
                )

        rows_html += f"""
        <tr {row_style}>
            <td class="bold">{idx}</td>
            <td class="text-right bold">{_esc(r.get('department', ''))}</td>
            <td class="bold" {aud_cell_style}>{aud_cell_html}</td>
            <td>{_esc(r.get('auditor_dept', ''))}</td>
            <td dir="ltr" class="bold">{_esc(r.get('audit_number', ''))}</td>
            <td>{p_day}</td>
            <td>{p_date}</td>
            <td class="bold">{a_day}</td>
            <td class="bold" style="color: #155724;">{a_date}</td>
        </tr>
        """

    if not rows_html:
        rows_html = "<tr><td colspan='9'>لا توجد بيانات مسجلة في خطة توزيع المراجعين لهذه الدورة.</td></tr>"

    org_prof = get_org_profile()
    f01_code = str(org_prof.get("form_code_f01") or "IMS-IA-PLAN")
    f_issue_rev = str(org_prof.get("form_issue_rev") or "Issue: 1 / Rev.: 0")
    unit_lbl = str(org_prof.get("org_unit_label_ar") or "المصنع / الموقع")

    header_html = build_header_html(
        "قائمة توزيع المراجعين الداخليين على الجهات المراجع عليها",
        f01_code,
        format_date_ar(datetime.now().date()),
        "Page 1 of 1",
        is_plan=True,
        org_profile=org_prof,
    )

    safe_factory = _esc(factory_label)
    safe_cycle = _esc(cycle_label)

    sub_bar = ""
    if safe_factory or safe_cycle:
        sub_bar = f"""
        <div style="display: flex; justify-content: space-between; margin-bottom: 6px; font-size: 10.5pt; font-weight: 700;">
            <span>{_esc(unit_lbl)}: {safe_factory}</span>
            <span>نطاق الخطة: {safe_cycle}</span>
        </div>
        """

    return f"""
    <!DOCTYPE html>
    <html lang="ar" dir="rtl">
    <head>
        <meta charset="UTF-8">
        <title>قائمة توزيع المراجعين الداخليين على الجهات المراجع عليها</title>
        {_get_print_css(is_draft=is_draft)}
        <script>
            function copyFolderPath(pathStr) {{
                if (navigator.clipboard) {{
                    navigator.clipboard.writeText(pathStr).then(function() {{
                        alert('تم نسخ مسار مجلد تأهيل المراجع إلى الحافظة:\\n' + pathStr);
                    }});
                }} else {{
                    prompt('انسخ مسار المجلد:', pathStr);
                }}
            }}
        </script>
    </head>
    <body>
        <div class="toolbar">
            <span>معاينة الطباعة — قائمة توزيع المراجعين الداخليين ({safe_factory} — {safe_cycle})</span>
            <button onclick="window.print()">🖨️ طباعة / حفظ كملف PDF</button>
        </div>
        <div class="a4-container">
            {watermark_html}
            {draft_banner}
            {header_html}
            {sub_bar}

            <table class="schedule-table">
                <thead>
                    <tr>
                        <th rowspan="3" style="width: 4%;">م</th>
                        <th rowspan="3" style="width: 24%;">الجهة المراجع عليها</th>
                        <th rowspan="3" style="width: 15%;">القائم بالمراجعة</th>
                        <th rowspan="3" style="width: 17%;">الإدارة التابع لها المراجع</th>
                        <th rowspan="3" style="width: 8%;">رقم المراجعة</th>
                        <th colspan="4" class="bg-header">تاريخ المراجعة</th>
                    </tr>
                    <tr>
                        <th colspan="2">المخطط للتنفيذ</th>
                        <th colspan="2">التاريخ الفعلي للتنفيذ</th>
                    </tr>
                    <tr>
                        <th style="width: 7%;">اليوم</th>
                        <th style="width: 9%;">الموافق</th>
                        <th style="width: 7%;">اليوم</th>
                        <th style="width: 9%;">الموافق</th>
                    </tr>
                </thead>
                <tbody>
                    {rows_html}
                </tbody>
            </table>

            <div class="doc-footer" style="font-size: 8.2pt; direction: ltr;">
                <span>{_esc(f01_code)} | {_esc(f_issue_rev)}</span>
                <span>Prepared by: Quality Assurance Team</span>
                <span>Page 1 of 1</span>
            </div>
        </div>
    </body>
    </html>
    """


def build_dual_docs_table_html(docs_list: list) -> str:
    if not docs_list:
        return "<p class='text-center'>لا توجد وثائق مسجلة لهذه الإدارة.</p>"

    total = len(docs_list)
    half = max(20, (total + 1) // 2) if total > 20 else (total + 1) // 2
    right_docs = docs_list[:half]
    left_docs = docs_list[half:]

    rows_html = ""
    for i in range(half):
        if i < len(right_docs):
            d1 = right_docs[i]
            idx1 = i + 1
            c1_title = _esc(d1.get("doc_title", ""))
            c1_code = _esc(d1.get("doc_code", ""))
            c1_iss = _esc(d1.get("issue_no", "1"))
            c1_rev = _esc(d1.get("rev_no", "0"))
        else:
            idx1, c1_title, c1_code, c1_iss, c1_rev = (i + 1, "", "", "", "")

        if i < len(left_docs):
            d2 = left_docs[i]
            idx2 = half + i + 1
            c2_title = _esc(d2.get("doc_title", ""))
            c2_code = _esc(d2.get("doc_code", ""))
            c2_iss = _esc(d2.get("issue_no", "1"))
            c2_rev = _esc(d2.get("rev_no", "0"))
        else:
            idx2 = (half + i + 1) if total > 20 else ""
            c2_title, c2_code, c2_iss, c2_rev = ("", "", "", "")

        rows_html += f"""
        <tr>
            <td class="bold">{idx1}</td>
            <td class="text-right">{c1_title}</td>
            <td dir="ltr" class="bold">{c1_code}</td>
            <td>{c1_iss}</td>
            <td>{c1_rev}</td>
            <td class="bold">{idx2}</td>
            <td class="text-right">{c2_title}</td>
            <td dir="ltr" class="bold">{c2_code}</td>
            <td>{c2_iss}</td>
            <td>{c2_rev}</td>
        </tr>
        """

    return f"""
    <table class="docs-dual-table">
        <thead>
            <tr>
                <th style="width: 3.5%;">م</th>
                <th style="width: 25.5%;">اسم الوثيقة</th>
                <th style="width: 11%;">كود الوثيقة</th>
                <th style="width: 5%;">رقم الإصدار</th>
                <th style="width: 5%;">رقم المراجعة</th>
                <th style="width: 3.5%;">م</th>
                <th style="width: 25.5%;">اسم الوثيقة</th>
                <th style="width: 11%;">كود الوثيقة</th>
                <th style="width: 5%;">رقم الإصدار</th>
                <th style="width: 5%;">رقم المراجعة</th>
            </tr>
        </thead>
        <tbody>
            {rows_html}
        </tbody>
    </table>
    """


def render_form_f02_html(header: dict, docs: list) -> str:
    uk = header.get("unique_key", "")
    wf_status = str(header.get("workflow_status") or "OPEN").strip().upper()
    is_draft = wf_status not in ("CLOSE", "CLOSED")

    resolved_docs = _resolve_docs_list(header, docs)
    current_hash = compute_audit_payload_hash(header, docs=resolved_docs, form_code="IMP-IA-F02")

    notif_date = _esc(format_date_ar(header.get("notification_date", "")))
    audit_date = _esc(format_date_ar(header.get("audit_date", "")))
    audit_day = _esc(header.get("audit_day", ""))
    audit_time = _esc(header.get("audit_time", ""))
    factory = _esc(header.get("factory", ""))
    dept = _esc(header.get("department", ""))
    audit_num = _esc(header.get("audit_number", ""))
    audit_type = _esc(header.get("audit_type", "مخططة"))
    auditee_name = header.get("auditee_name", "")
    qa_manager = header.get("qa_manager", "")
    date_agreed = str(header.get("date_agreed", "نعم")).strip()
    alt_date = _esc(format_date_ar(header.get("alt_date", "")))

    team_list = []
    try:
        if header.get("team_json"):
            team_list = json.loads(header["team_json"])
    except Exception:
        team_list = []

    team_rows = ""
    min_team_rows = max(2, len(team_list))
    for i in range(min_team_rows):
        if i < len(team_list):
            member = team_list[i]
            role = _esc(member.get("team_role", "عضو"))
            team_rows += f"""
            <tr>
                <td class="bold">{i + 1}</td>
                <td class="bold">{_esc(member.get('full_name', ''))}</td>
                <td>{_esc(member.get('emp_code', ''))}</td>
                <td>{_esc(member.get('job_title', ''))}</td>
                <td class="bold">{role}</td>
            </tr>
            """
        else:
            team_rows += f"""
            <tr>
                <td class="bold">{i + 1}</td>
                <td>&nbsp;</td>
                <td></td>
                <td></td>
                <td></td>
            </tr>
            """

    sig_qa = get_role_signature_record(uk, "IMP-IA-F02", "qa_manager", qa_manager, notif_date)
    sig_auditee = get_role_signature_record(uk, "IMP-IA-F02", "auditee", auditee_name, notif_date)

    qa_sig_visual, qa_sig_name, qa_sig_dt = _render_signature_block(sig_qa, notif_date)
    auditee_sig_visual, auditee_sig_name, auditee_sig_dt = _render_signature_block(sig_auditee, notif_date)
    integrity_badge = _build_integrity_badge([sig_qa, sig_auditee], current_hash)

    chk_yes = "☑" if date_agreed in ("نعم", "Yes", "1", "True", "موافق") else "☐"
    chk_no = "☑" if chk_yes == "☐" else "☐"

    watermark_html = '<div class="draft-watermark">مسودة غير معتمدة — DRAFT</div>' if is_draft else ""
    draft_banner = (
        '<div class="draft-badge-bar">⚠️ مسودة عمل (OPEN) — لم يتم إغلاق المراجعة نهائياً بعد.</div>'
        if is_draft
        else ""
    )

    header_html = build_header_html("إخطار مراجعة داخلية")
    docs_table_html = build_dual_docs_table_html(resolved_docs)

    return f"""
    <!DOCTYPE html>
    <html lang="ar" dir="rtl">
    <head>
        <meta charset="UTF-8">
        <title>IMP-IA-F02 - إخطار مراجعة داخلية</title>
        {_get_print_css(is_draft=is_draft)}
    </head>
    <body>
        <div class="toolbar">
            <span>معاينة الطباعة — نموذج إخطار مراجعة داخلية (IMP-IA-F02)</span>
            <button onclick="window.print()">🖨️ طباعة / حفظ كملف PDF</button>
        </div>
        <div class="a4-container">
            {watermark_html}
            {draft_banner}
            {header_html}

            <table>
                <tr>
                    <td class="bg-gray bold" style="width: 24%;">الجهة المراجع عليها (إدارة / قسم):</td>
                    <td class="bold" style="width: 26%;">{dept}</td>
                    <td class="bg-gray bold" style="width: 20%;">المصنع:</td>
                    <td class="bold" style="width: 30%;">{factory}</td>
                </tr>
                <tr>
                    <td class="bg-gray bold">رقم المراجعة:</td>
                    <td class="bold" dir="ltr">{audit_num}</td>
                    <td class="bg-gray bold">نوع المراجعة:</td>
                    <td class="bold">{audit_type}</td>
                </tr>
                <tr>
                    <td class="bg-gray bold">تاريخ الإخطار:</td>
                    <td class="bold">{notif_date}</td>
                    <td class="bg-gray bold">المراجع عليه (المختص):</td>
                    <td class="bold">{_esc(auditee_name)}</td>
                </tr>
            </table>

            <div class="bold" style="margin: 4px 0; font-size: 10pt;">
                نحيط سيادتكم علماً بأنه سوف يتم إجراء مراجعة داخلية بمقر سيادتكم على الوثائق التالية:
            </div>

            {docs_table_html}

            <table>
                <tr>
                    <td class="bg-header bold" style="width: 24%;">التاريخ المقترح للتنفيذ:</td>
                    <td class="bg-gray bold" style="width: 9%;">اليوم</td>
                    <td class="bold" style="width: 17%;">{audit_day}</td>
                    <td class="bg-gray bold" style="width: 10%;">الموافق:</td>
                    <td class="bold" style="width: 18%;">{audit_date}</td>
                    <td class="bg-gray bold" style="width: 10%;">الساعة:</td>
                    <td class="bold" style="width: 12%;">{audit_time}</td>
                </tr>
            </table>

            <div class="bold" style="margin: 4px 0 3px 0; font-size: 10pt;">فريق المراجعين</div>
            <table>
                <thead>
                    <tr>
                        <th style="width: 6%;">م</th>
                        <th style="width: 28%;">الإسم</th>
                        <th style="width: 12%;">الكود</th>
                        <th style="width: 34%;">المسمي الوظيفي</th>
                        <th style="width: 20%;">المسؤلية داخل الفريق</th>
                    </tr>
                </thead>
                <tbody>
                    {team_rows}
                </tbody>
            </table>

            <table>
                <tr>
                    <td style="width: 38%; vertical-align: middle;">
                        <div class="bold">مدير إدارة توكيد الجودة:</div>
                        <div class="bold" style="margin: 2px 0;">{qa_sig_name}</div>
                        <div><span class="bold">التوقيع:</span> {qa_sig_visual}</div>
                        <div style="font-size: 9pt;"><span class="bold">التاريخ:</span> {qa_sig_dt}</div>
                    </td>
                    <td style="width: 62%; padding: 0; vertical-align: top;">
                        <table style="margin: 0; border: none; width: 100%;">
                            <tr>
                                <td colspan="2" class="bg-gray bold text-right" style="border-top: none; border-left: none; border-right: none; font-size: 9.2pt;">
                                    في حالة عدم مناسبة التاريخ المقترح للتنفيذ لسيادتكم يتم الاتفاق على يوم بديل فى خلال ٤٨ ساعة من الموعد المقترح
                                </td>
                            </tr>
                            <tr>
                                <td style="width: 58%; border-right: none; border-bottom: none; text-align: right; padding: 5px 8px; font-size: 9.5pt;">
                                    <div class="bold">قرار المراجع عليه (المختص):</div>
                                    <div>{chk_yes} أوافق على الموعد المحدد أعلاه</div>
                                    <div>{chk_no} لا أوافق على الموعد المحدد أعلاه وأقترح موعد بديل وهو:</div>
                                    <div style="margin-top: 3px; font-size: 9pt;">
                                        الموعد البديل: {alt_date if alt_date else '........................'}
                                    </div>
                                </td>
                                <td style="width: 42%; border-left: none; border-bottom: none; vertical-align: middle;">
                                    <div class="bold">المراجع عليه (المختص)</div>
                                    <div class="bold">{auditee_sig_name}</div>
                                    <div><span class="bold">التوقيع:</span> {auditee_sig_visual}</div>
                                    <div style="font-size: 9pt;"><span class="bold">التاريخ:</span> {auditee_sig_dt}</div>
                                </td>
                            </tr>
                        </table>
                    </td>
                </tr>
            </table>

            <div class="doc-footer">
                <span dir="ltr">{_esc(get_org_profile().get('form_code_f02', 'IMP-IA-F02'))} | {_esc(get_org_profile().get('form_issue_rev', 'Issue: 1 / Rev.: 0'))}</span>
                <span>{integrity_badge}</span>
                <span dir="ltr">Page 1 of 1</span>
            </div>
        </div>
    </body>
    </html>
    """


def render_form_f03_html(header: dict, docs: list, archive_rows: list) -> str:
    uk = header.get("unique_key", "")
    wf_status = str(header.get("workflow_status") or "OPEN").strip().upper()
    is_draft = wf_status not in ("CLOSE", "CLOSED")

    resolved_docs = _resolve_docs_list(header, docs)
    current_hash = compute_audit_payload_hash(header, docs=resolved_docs, archive_rows=archive_rows, form_code="IMP-IA-F03")

    audit_date = _esc(format_date_ar(header.get("audit_date", "")))
    factory = _esc(header.get("factory", ""))
    dept = _esc(header.get("department", ""))
    audit_num = _esc(header.get("audit_number", ""))
    audit_type = _esc(header.get("audit_type", "مخططة"))
    auditee_name = _esc(header.get("auditee_name", ""))
    checklist_notes_raw = clean_text(header.get("checklist_notes", ""))
    checklist_notes = _esc_multiline(checklist_notes_raw) if checklist_notes_raw else "لا يوجد"

    team_list = []
    try:
        if header.get("team_json"):
            team_list = json.loads(header["team_json"])
    except Exception:
        team_list = []

    lead_auditor = ""
    for m in team_list:
        if "رئيس" in m.get("team_role", ""):
            lead_auditor = m.get("full_name", "")
            break
    if not lead_auditor and team_list:
        lead_auditor = team_list[0].get("full_name", "")
    if not lead_auditor and archive_rows:
        lead_auditor = archive_rows[0].get("auditor_name", "")

    total_items = len(archive_rows)
    compliant_count = sum(1 for r in archive_rows if str(r.get("verification", "")).strip() == "مطابق")
    non_compliant_count = sum(1 for r in archive_rows if str(r.get("verification", "")).strip() == "غير مطابق")

    items_html = ""
    for idx, r in enumerate(archive_rows, 1):
        ver = str(r.get("verification", "")).strip()
        row_bg = 'style="background-color: #fff2f2;"' if ver == "غير مطابق" else ""
        ver_color = "#721c24" if ver == "غير مطابق" else "#000"

        items_html += f"""
        <tr {row_bg}>
            <td class="bold">{idx}</td>
            <td class="text-right">{_esc_multiline(r.get('question_text', ''))}</td>
            <td dir="ltr" class="bold">{_esc(r.get('clause_ref', ''))}</td>
            <td class="text-right">{_esc_multiline(r.get('notes', ''))}</td>
            <td class="bold" style="color: {ver_color};">{_esc(ver)}</td>
            <td class="bold">{_esc(r.get('action_number', '') or '')}</td>
        </tr>
        """

    if not items_html:
        items_html = "<tr><td colspan='6'>لا توجد بنود مراجعة مسجلة لهذه المراجعة.</td></tr>"

    sig_lead = get_role_signature_record(uk, "IMP-IA-F03", "auditor", lead_auditor, audit_date)
    lead_sig_visual, lead_sig_name, lead_sig_dt = _render_signature_block(sig_lead, audit_date)
    integrity_badge = _build_integrity_badge([sig_lead], current_hash)

    watermark_html = '<div class="draft-watermark">مسودة غير معتمدة — DRAFT</div>' if is_draft else ""
    draft_banner = (
        '<div class="draft-badge-bar">⚠️ مسودة عمل (OPEN) — لم يتم إغلاق المراجعة نهائياً بعد.</div>'
        if is_draft
        else ""
    )

    header_html = build_header_html("قائمة المراجعة")
    docs_table_html = build_dual_docs_table_html(resolved_docs)

    return f"""
    <!DOCTYPE html>
    <html lang="ar" dir="rtl">
    <head>
        <meta charset="UTF-8">
        <title>IMP-IA-F03 - قائمة المراجعة</title>
        {_get_print_css(is_draft=is_draft)}
        <style>
            @media print {{
                .page-break-after {{ page-break-after: always; }}
            }}
        </style>
    </head>
    <body>
        <div class="toolbar">
            <span>معاينة الطباعة — قائمة المراجعة (IMP-IA-F03)</span>
            <button onclick="window.print()">🖨️ طباعة / حفظ كملف PDF</button>
        </div>
        <div class="a4-container">
            {watermark_html}
            {draft_banner}
            <div class="page-break-after">
                {header_html}

                <table>
                    <tr>
                        <td class="bg-gray bold" style="width: 24%;">الجهة المراجع عليها (إدارة / قسم):</td>
                        <td class="bold" style="width: 26%;">{dept}</td>
                        <td class="bg-gray bold" style="width: 20%;">المصنع:</td>
                        <td class="bold" style="width: 30%;">{factory}</td>
                    </tr>
                    <tr>
                        <td class="bg-gray bold">رقم المراجعة:</td>
                        <td class="bold" dir="ltr">{audit_num}</td>
                        <td class="bg-gray bold">نوع المراجعة:</td>
                        <td class="bold">{audit_type}</td>
                    </tr>
                    <tr>
                        <td class="bg-gray bold">تاريخ المراجعة:</td>
                        <td class="bold">{audit_date}</td>
                        <td class="bg-gray bold">المراجع عليه (المختص):</td>
                        <td class="bold">{auditee_name}</td>
                    </tr>
                    <tr>
                        <td colspan="4" class="bg-header bold text-right">الوثائق المطلوب المراجعة عليها:</td>
                    </tr>
                </table>

                {docs_table_html}

                <div class="doc-footer">
                    <span dir="ltr">{_esc(get_org_profile().get('form_code_f03', 'IMP-IA-F03'))} | {_esc(get_org_profile().get('form_issue_rev', 'Issue: 1 / Rev.: 0'))}</span>
                    <span>{integrity_badge}</span>
                    <span dir="ltr">Section 1: Documents</span>
                </div>
            </div>

            <div class="bold" style="margin: 6px 0 4px 0; font-size: 11pt;">بنود المراجعة</div>
            <table class="checklist-table">
                <thead>
                    <tr>
                        <th style="width: 4%;">م</th>
                        <th style="width: 33%;">بنود المراجعة</th>
                        <th style="width: 10%;">كود الوثيقة</th>
                        <th style="width: 35%;">ما تم التحقق منه</th>
                        <th style="width: 9%;">حالة البند</th>
                        <th style="width: 9%;">رقم الإجراء المتخذ</th>
                    </tr>
                </thead>
                <tbody>
                    {items_html}
                </tbody>
            </table>

            <table>
                <tr>
                    <td colspan="6" class="text-right"><span class="bold">ملاحظات:</span> {checklist_notes}</td>
                </tr>
                <tr>
                    <td class="bg-gray bold" style="width: 23%;">عدد البنود التي تم المراجعة عليها</td>
                    <td class="bold" style="width: 10%; font-size: 11.5pt;">{total_items}</td>
                    <td class="bg-gray bold" style="width: 23%;">عدد حالات المطابقة</td>
                    <td class="bold" style="width: 10%; color: #155724; font-size: 11.5pt;">{compliant_count}</td>
                    <td class="bg-gray bold" style="width: 23%;">عدد حالات عدم المطابقة</td>
                    <td class="bold" style="width: 11%; color: #721c24; font-size: 11.5pt;">{non_compliant_count}</td>
                </tr>
            </table>

            <table>
                <tr>
                    <td class="bg-gray bold" style="width: 16%;">القائم بالمراجعة</td>
                    <td class="bold" style="width: 24%;">{lead_sig_name}</td>
                    <td class="bg-gray bold" style="width: 10%;">التوقيع</td>
                    <td style="width: 24%;">{lead_sig_visual}</td>
                    <td class="bg-gray bold" style="width: 10%;">التاريخ</td>
                    <td class="bold" style="width: 16%;">{lead_sig_dt}</td>
                </tr>
            </table>

            <div class="doc-footer">
                <span dir="ltr">{_esc(get_org_profile().get('form_code_f03', 'IMP-IA-F03'))} | {_esc(get_org_profile().get('form_issue_rev', 'Issue: 1 / Rev.: 0'))}</span>
                <span>{integrity_badge}</span>
                <span dir="ltr">Checklist End</span>
            </div>
        </div>
    </body>
    </html>
    """


def render_form_f04_html(header: dict, docs: list, archive_rows: list) -> str:
    uk = header.get("unique_key", "")
    wf_status = str(header.get("workflow_status") or "OPEN").strip().upper()
    is_draft = wf_status not in ("CLOSE", "CLOSED")

    resolved_docs = _resolve_docs_list(header, docs)
    current_hash = compute_audit_payload_hash(header, docs=resolved_docs, archive_rows=archive_rows, form_code="IMP-IA-F04")

    audit_date = _esc(format_date_ar(header.get("audit_date", "")))
    factory = _esc(header.get("factory", ""))
    dept = _esc(header.get("department", ""))
    audit_num = _esc(header.get("audit_number", ""))
    audit_type = _esc(header.get("audit_type", "مخططة"))
    auditee_name = header.get("auditee_name", "")
    capa_count = str(header.get("capa_count") or "0").strip()

    capa_agreed_val = str(header.get("capa_date_agreed") or "").strip()
    capa_alt_date = _esc(format_date_ar(header.get("capa_alt_date") or ""))
    capa_delay_reason = _esc(clean_text(header.get("capa_delay_reason") or ""))

    if capa_agreed_val in ("نعم", "Yes", "1", "True", "موافق"):
        capa_chk_yes, capa_chk_no = "☑", "☐"
    elif capa_agreed_val in ("لا", "No", "0", "False", "غير موافق"):
        capa_chk_yes, capa_chk_no = "☐", "☑"
    else:
        capa_chk_yes, capa_chk_no = "☐", "☐"

    team_list = []
    try:
        if header.get("team_json"):
            team_list = json.loads(header["team_json"])
    except Exception:
        team_list = []

    lead_auditor = ""
    for m in team_list:
        if "رئيس" in m.get("team_role", ""):
            lead_auditor = m.get("full_name", "")
            break
    if not lead_auditor and team_list:
        lead_auditor = team_list[0].get("full_name", "")
    if not lead_auditor and archive_rows:
        lead_auditor = archive_rows[0].get("auditor_name", "")

    total_items = len(archive_rows)
    compliant_count = sum(1 for r in archive_rows if str(r.get("verification", "")).strip() == "مطابق")
    nc_rows = [r for r in archive_rows if str(r.get("verification", "")).strip() == "غير مطابق"]
    non_compliant_count = len(nc_rows)

    nc_table_html = ""
    if nc_rows:
        nc_items_tr = ""
        for idx, r in enumerate(nc_rows, 1):
            nc_items_tr += f"""
            <tr>
                <td>{idx}</td>
                <td dir="ltr" class="bold">{_esc(r.get('clause_ref', ''))}</td>
                <td class="text-right">{_esc_multiline(r.get('question_text', ''))}</td>
                <td class="text-right">{_esc_multiline(r.get('notes', ''))}</td>
                <td class="bold">{_esc(r.get('action_number', '') or '-')}</td>
            </tr>
            """
        nc_table_html = f"""
        <div class="bold" style="margin: 4px 0 2px 0; color: #721c24; font-size: 9.5pt;">تفاصيل حالات عدم المطابقة المرصودة:</div>
        <table>
            <thead>
                <tr>
                    <th style="width: 5%;">م</th>
                    <th style="width: 12%;">كود الوثيقة</th>
                    <th style="width: 33%;">البند المرجعي</th>
                    <th style="width: 38%;">توصيف حالة عدم المطابقة</th>
                    <th style="width: 12%;">رقم طلب الإجراء</th>
                </tr>
            </thead>
            <tbody>
                {nc_items_tr}
            </tbody>
        </table>
        """

    sig_lead = get_role_signature_record(uk, "IMP-IA-F04", "auditor", lead_auditor, audit_date)
    sig_auditee = get_role_signature_record(uk, "IMP-IA-F04", "auditee", auditee_name, audit_date)

    lead_sig_visual, lead_sig_name, lead_sig_dt = _render_signature_block(sig_lead, audit_date)
    auditee_sig_visual, auditee_sig_name, auditee_sig_dt = _render_signature_block(sig_auditee, audit_date)
    integrity_badge = _build_integrity_badge([sig_lead, sig_auditee], current_hash)

    capa_display = _esc(capa_count) if capa_count not in ("", "0", "None") else "غير مطلوب"

    watermark_html = '<div class="draft-watermark">مسودة غير معتمدة — DRAFT</div>' if is_draft else ""
    draft_banner = (
        '<div class="draft-badge-bar">⚠️ مسودة عمل (OPEN) — لم يتم إغلاق المراجعة نهائياً بعد.</div>'
        if is_draft
        else ""
    )

    header_html = build_header_html("تقرير مراجعة داخلية")
    docs_table_html = build_dual_docs_table_html(resolved_docs)

    gen1 = _esc_multiline(header.get("gen_result_1") or "تم تنفيذ عملية المراجعة بصورة إيجابية وفعالة")
    gen2 = _esc_multiline(header.get("gen_result_2") or "تم الحصول على جميع الدلائل المادية المطلوب من المراجع عليه مما أدى إلى سهولة تنفيذ عملية المراجعة")
    gen3 = _esc_multiline(header.get("gen_result_3") or "")

    eff1 = _esc_multiline(header.get("eff_1") or "جميع الأنشطة التي تقوم الإدارة بتنفيذها تتوافق مع متطلبات النظام الإدارى المتكامل ويتم تطبيقها بفاعلية")
    eff2 = _esc_multiline(header.get("eff_2") or "")
    eff3 = _esc_multiline(header.get("eff_3") or "")

    opp1 = _esc_multiline(header.get("opp_1") or "")
    opp2 = _esc_multiline(header.get("opp_2") or "")
    opp3 = _esc_multiline(header.get("opp_3") or "")

    unrev = _esc_multiline(header.get("unreviewed_items") or "تم المراجعة على جميع البنود المطلوب مراجعتها وفقاً لقائمة المراجعة ولا يوجد بنود لم يتم المراجعة عليها")

    no_reason_line = ""
    if capa_chk_no == "☑" and (capa_delay_reason or capa_alt_date):
        no_reason_line = f" | السبب: {capa_delay_reason or '-'} | التاريخ البديل: {capa_alt_date or '-'}"
    elif capa_alt_date:
        no_reason_line = f" ({capa_alt_date})"
    else:
        no_reason_line = " .............................."

    return f"""
    <!DOCTYPE html>
    <html lang="ar" dir="rtl">
    <head>
        <meta charset="UTF-8">
        <title>IMP-IA-F04 - تقرير مراجعة داخلية</title>
        {_get_print_css(is_draft=is_draft)}
    </head>
    <body>
        <div class="toolbar">
            <span>معاينة الطباعة — تقرير مراجعة داخلية (IMP-IA-F04)</span>
            <button onclick="window.print()">🖨️ طباعة / حفظ كملف PDF</button>
        </div>
        <div class="a4-container">
            {watermark_html}
            {draft_banner}
            {header_html}

            <table>
                <tr>
                    <td class="bg-gray bold" style="width: 24%;">الجهة المراجع عليها (إدارة / قسم):</td>
                    <td class="bold" style="width: 26%;">{dept}</td>
                    <td class="bg-gray bold" style="width: 20%;">المصنع:</td>
                    <td class="bold" style="width: 30%;">{factory}</td>
                </tr>
                <tr>
                    <td class="bg-gray bold">رقم المراجعة:</td>
                    <td class="bold" dir="ltr">{audit_num}</td>
                    <td class="bg-gray bold">نوع المراجعة:</td>
                    <td class="bold">{audit_type}</td>
                </tr>
                <tr>
                    <td class="bg-gray bold">تاريخ المراجعة:</td>
                    <td class="bold">{audit_date}</td>
                    <td class="bg-gray bold">المراجع عليه (المختص):</td>
                    <td class="bold">{_esc(auditee_name)}</td>
                </tr>
                <tr>
                    <td colspan="4" class="bg-header bold text-right">الوثائق التي تم المراجعة عليها:</td>
                </tr>
            </table>

            {docs_table_html}

            <table>
                <tr>
                    <th colspan="2" class="bg-header" style="font-size: 11pt;">نتيجة المراجعة الداخلية</th>
                </tr>
                <tr>
                    <td colspan="2" class="bg-gray bold text-right">أولاً: نتيجة المراجعة بصفة عامة</td>
                </tr>
                <tr>
                    <td style="width: 5%;">1</td>
                    <td class="text-right">{gen1}</td>
                </tr>
                <tr>
                    <td>2</td>
                    <td class="text-right">{gen2}</td>
                </tr>
                <tr>
                    <td>3</td>
                    <td class="text-right">{gen3}</td>
                </tr>

                <tr>
                    <td colspan="2" class="bg-gray bold text-right">ثانياً: التوافق / الفاعلية</td>
                </tr>
                <tr>
                    <td>1</td>
                    <td class="text-right">{eff1}</td>
                </tr>
                <tr>
                    <td>2</td>
                    <td class="text-right">{eff2}</td>
                </tr>
                <tr>
                    <td>3</td>
                    <td class="text-right">{eff3}</td>
                </tr>

                <tr>
                    <td colspan="2" class="bg-gray bold text-right">ثالثاً: عدد البنود التي تم المراجعة عليها، عدد حالات المطابقة وعدد حالات عدم المطابقة</td>
                </tr>
                <tr>
                    <td colspan="2" style="padding: 0;">
                        <table style="margin: 0; border: none;">
                            <tr>
                                <td class="bold" style="border-top: none; border-right: none; width: 23%;">عدد البنود التي تم المراجعة عليها</td>
                                <td class="bold" style="border-top: none; width: 10%; font-size: 11.5pt;">{total_items}</td>
                                <td class="bold" style="border-top: none; width: 23%;">عدد حالات المطابقة</td>
                                <td class="bold" style="border-top: none; width: 10%; color: #155724; font-size: 11.5pt;">{compliant_count}</td>
                                <td class="bold" style="border-top: none; width: 23%;">عدد حالات عدم المطابقة</td>
                                <td class="bold" style="border-top: none; border-left: none; width: 11%; color: #721c24; font-size: 11.5pt;">{non_compliant_count}</td>
                            </tr>
                        </table>
                    </td>
                </tr>

                <tr>
                    <td colspan="2" class="bg-gray bold text-right">رابعاً: فرص التحسين</td>
                </tr>
                <tr>
                    <td>1</td>
                    <td class="text-right">{opp1}</td>
                </tr>
                <tr>
                    <td>2</td>
                    <td class="text-right">{opp2}</td>
                </tr>
                <tr>
                    <td>3</td>
                    <td class="text-right">{opp3}</td>
                </tr>

                <tr>
                    <td colspan="2" class="bg-gray bold text-right">خامساً: البنود التي لم يتم المراجعة عليها</td>
                </tr>
                <tr>
                    <td>1</td>
                    <td class="text-right">{unrev}</td>
                </tr>

                <tr>
                    <td colspan="2" class="text-right" style="font-size: 9.8pt;">
                        <span class="bold">سادساً: تم طلب عدد ( {capa_display} ) إجراء تصحيحي وقائي</span><br>
                        <span>تم الإتفاق على التاريخ المخطط للإنتهاء من تصحيح حالات عدم المطابقة : نعم ( {capa_chk_yes} ) &nbsp;&nbsp; لا ( {capa_chk_no} )</span><br>
                        <span>في حالة الإجابة "لا" يتم إيضاح الأسباب والإتفاق على تاريخ مخطط آخر للتنفيذ وهو: {no_reason_line}</span>
                    </td>
                </tr>
            </table>

            {nc_table_html}

            <table>
                <tr>
                    <td style="width: 50%; padding: 0;">
                        <table style="margin: 0; border: none; width: 100%;">
                            <tr>
                                <td colspan="2" class="bg-gray bold" style="border-top: none; border-left: none; border-right: none;">القائم بالمراجعة:</td>
                            </tr>
                            <tr>
                                <td colspan="2" class="bold" style="border-left: none; border-right: none;">{lead_sig_name}</td>
                            </tr>
                            <tr>
                                <td class="bg-gray bold" style="border-right: none; width: 30%;">التوقيع</td>
                                <td style="border-left: none;">{lead_sig_visual}</td>
                            </tr>
                            <tr>
                                <td class="bg-gray bold" style="border-right: none; border-bottom: none;">التاريخ</td>
                                <td class="bold" style="border-left: none; border-bottom: none;">{lead_sig_dt}</td>
                            </tr>
                        </table>
                    </td>
                    <td style="width: 50%; padding: 0;">
                        <table style="margin: 0; border: none; width: 100%;">
                            <tr>
                                <td colspan="2" class="bg-gray bold" style="border-top: none; border-left: none; border-right: none;">توقيع المراجع عليه بالعلم</td>
                            </tr>
                            <tr>
                                <td colspan="2" class="bold" style="border-left: none; border-right: none;">{auditee_sig_name}</td>
                            </tr>
                            <tr>
                                <td class="bg-gray bold" style="border-right: none; width: 30%;">التوقيع</td>
                                <td style="border-left: none;">{auditee_sig_visual}</td>
                            </tr>
                            <tr>
                                <td class="bg-gray bold" style="border-right: none; border-bottom: none;">التاريخ</td>
                                <td class="bold" style="border-left: none; border-bottom: none;">{auditee_sig_dt}</td>
                            </tr>
                        </table>
                    </td>
                </tr>
            </table>

            <div class="doc-footer">
                <span dir="ltr">{_esc(get_org_profile().get('form_code_f04', 'IMP-IA-F04'))} | {_esc(get_org_profile().get('form_issue_rev', 'Issue: 1 / Rev.: 0'))}</span>
                <span>{integrity_badge}</span>
                <span dir="ltr">Page 1 of 1</span>
            </div>
        </div>
    </body>
    </html>
    """


def render_auditor_dossier_html(auditor: dict, certs: list, audits_history: list) -> str:
    """توليد ملف تأهيل ومؤهلات المراجع الداخلي (Personal Card & Certificates) للطباعة A4."""
    from database import resolve_safe_auditor_doc_path

    full_name = _esc(auditor.get("full_name", ""))
    emp_code = _esc(auditor.get("emp_code", "") or "-")
    job_title = _esc(auditor.get("job_title", "") or "-")
    aud_dept = _esc(auditor.get("auditor_dept", "") or "-")
    team_role = _esc(auditor.get("team_role", "") or "عضو")
    degree = _esc(auditor.get("qualification_degree", "") or "-")
    approval_dt = _esc(format_date_ar(auditor.get("approval_date", "")) or "-")
    qual_status = _esc(auditor.get("qualification_status", "") or "مؤهل")
    scopes = _esc(auditor.get("audit_scopes", "") or "ISO 9001:2015 / ISO 19011")

    card_path = resolve_safe_auditor_doc_path(auditor.get("personal_card_path", ""))
    card_visual_html = '<div style="color:#64748b; padding:12px;">لم يتم إرفاق صورة البطاقة الشخصية بعد</div>'
    if card_path:
        ext = os.path.splitext(card_path)[1].lower()
        if ext == ".pdf":
            card_visual_html = f'<div style="color:#065f46; font-weight:bold; padding:10px;">📄 مرفق PDF معتمد: {_esc(os.path.basename(card_path))}</div>'
        else:
            b64 = img_to_base64(card_path)
            if b64:
                card_visual_html = f'<img src="{b64}" alt="البطاقة الشخصية {full_name}" style="max-height:190px; max-width:100%; border:1px solid #cbd5e1; border-radius:6px;">'

    certs_rows_html = ""
    cert_images_html = ""
    for idx, c in enumerate(certs, start=1):
        c_title = _esc(c.get("cert_title", ""))
        c_issuer = _esc(c.get("issuer", "") or "-")
        c_issue = _esc(format_date_ar(c.get("issue_date", "")) or "-")
        c_exp = _esc(format_date_ar(c.get("expiry_date", "")) or "سارية / غير محددة")
        f_path = resolve_safe_auditor_doc_path(c.get("file_path", ""))
        f_status = "✅ مرفق متاح" if f_path else "⚠️ غير متاح"
        certs_rows_html += f"""
        <tr>
            <td>{idx}</td>
            <td class="text-right bold">{c_title}</td>
            <td>{c_issuer}</td>
            <td>{c_issue}</td>
            <td>{c_exp}</td>
            <td>{f_status}</td>
        </tr>
        """
        if f_path:
            ext = os.path.splitext(f_path)[1].lower()
            if ext != ".pdf":
                b64_c = img_to_base64(f_path)
                if b64_c:
                    cert_images_html += f"""
                    <div style="margin-top:10px; page-break-inside:avoid; border:1px solid #cbd5e1; border-radius:6px; padding:8px; text-align:center;">
                        <div class="bold" style="margin-bottom:6px; font-size:9.5pt;">{idx}. {c_title} ({c_issuer})</div>
                        <img src="{b64_c}" alt="{c_title}" style="max-height:240px; max-width:100%;">
                    </div>
                    """

    if not certs_rows_html:
        certs_rows_html = '<tr><td colspan="6" style="color:#64748b;">لا توجد شهادات مضافة لهذا المراجع حتى الآن.</td></tr>'

    hist_rows_html = ""
    for idx, h in enumerate(audits_history[:25], start=1):
        hist_rows_html += f"""
        <tr>
            <td>{idx}</td>
            <td>{_esc(h.get('factory', ''))}</td>
            <td class="text-right bold">{_esc(h.get('department', ''))}</td>
            <td dir="ltr">{_esc(h.get('audit_number', ''))}</td>
            <td>{_esc(format_date_ar(h.get('actual_date') or h.get('planned_date') or ''))}</td>
            <td>{_esc(h.get('status', ''))}</td>
        </tr>
        """
    if not hist_rows_html:
        hist_rows_html = '<tr><td colspan="6" style="color:#64748b;">لا توجد مراجعات مسجلة لهذا المراجع حتى الآن.</td></tr>'

    header_html = build_header_html("ملف تأهيل ومؤهلات المراجع الداخلي (ISO 19011)")
    return f"""
    <!DOCTYPE html>
    <html lang="ar" dir="rtl">
    <head>
        <meta charset="UTF-8">
        <title>ملف تأهيل المراجع - {full_name}</title>
        {_get_print_css(is_draft=False)}
    </head>
    <body>
        <div class="toolbar">
            <span>معاينة الطباعة — ملف تأهيل المراجع: {full_name}</span>
            <button onclick="window.print()">🖨️ طباعة / حفظ كملف PDF</button>
        </div>
        <div class="a4-container">
            {header_html}

            <table>
                <tr><th colspan="4" class="bg-header">أولاً: البطاقة الشخصية وبيانات الاعتماد (Personal Card)</th></tr>
                <tr>
                    <td class="bg-gray bold" style="width:20%;">اسم المراجع</td>
                    <td class="bold" style="width:30%;">{full_name}</td>
                    <td class="bg-gray bold" style="width:20%;">الكود الوظيفي</td>
                    <td class="bold" style="width:30%;" dir="ltr">{emp_code}</td>
                </tr>
                <tr>
                    <td class="bg-gray bold">المسمى الوظيفي</td>
                    <td>{job_title}</td>
                    <td class="bg-gray bold">الإدارة التابع لها</td>
                    <td>{aud_dept}</td>
                </tr>
                <tr>
                    <td class="bg-gray bold">الدور في الفريق</td>
                    <td>{team_role}</td>
                    <td class="bg-gray bold">حالة التأهيل</td>
                    <td class="bold" style="color:#065f46;">{qual_status}</td>
                </tr>
                <tr>
                    <td class="bg-gray bold">المؤهل الدراسي</td>
                    <td>{degree}</td>
                    <td class="bg-gray bold">تاريخ الاعتماد</td>
                    <td>{approval_dt}</td>
                </tr>
                <tr>
                    <td class="bg-gray bold">نطاق المواصفات</td>
                    <td colspan="3">{scopes}</td>
                </tr>
                <tr>
                    <td class="bg-gray bold">البطاقة المرفقة</td>
                    <td colspan="3" style="text-align:center;">{card_visual_html}</td>
                </tr>
            </table>

            <table>
                <tr><th colspan="6" class="bg-header">ثانياً: الشهادات والدورات التدريبية المعتمدة (Certificates)</th></tr>
                <tr>
                    <th style="width:6%;">م</th>
                    <th style="width:34%;">اسم الشهادة / الدورة</th>
                    <th style="width:22%;">الجهة المانحة</th>
                    <th style="width:13%;">تاريخ الإصدار</th>
                    <th style="width:13%;">تاريخ الانتهاء</th>
                    <th style="width:12%;">المرفق</th>
                </tr>
                {certs_rows_html}
            </table>

            {cert_images_html}

            <table>
                <tr><th colspan="6" class="bg-header">ثالثاً: سجل المراجعات الداخلية المنفذة (Audit Experience)</th></tr>
                <tr>
                    <th style="width:6%;">م</th>
                    <th style="width:18%;">المصنع</th>
                    <th style="width:34%;">الإدارة المراجع عليها</th>
                    <th style="width:14%;">رقم المراجعة</th>
                    <th style="width:15%;">التاريخ</th>
                    <th style="width:13%;">الحالة</th>
                </tr>
                {hist_rows_html}
            </table>

            <div class="doc-footer">
                <span dir="ltr">{_esc(get_org_profile().get('org_standard_label', 'ISO 19011'))} • Auditor Qualification Record</span>
                <span>تاريخ الطباعة: {_esc(format_date_ar(datetime.now().date()))}</span>
                <span dir="ltr">{_esc(get_org_profile().get('org_name_en', 'Enterprise QMS'))}</span>
            </div>
        </div>
    </body>
    </html>
    """