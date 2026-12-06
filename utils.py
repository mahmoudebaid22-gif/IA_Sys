import os
import re
import json
import base64
import hashlib
from datetime import datetime
import secrets
from database import (
    BASE_DIR,
    DEFAULT_NETWORK_PATH,
    MAX_PIN_ATTEMPTS,
    PIN_LOCKOUT_MINUTES,
    PBKDF2_ITERATIONS,
    get_conn,
    hash_pin_pbkdf2,
    verify_pin_pbkdf2,
    verify_pin_with_lockout,
)

QUARTERS_LIST = [
    "الربع الأول (Q1)",
    "الربع الثاني (Q2)",
    "الربع الثالث (Q3)",
    "الربع الرابع (Q4)"
]


def make_plan_key(factory: str, year: int, quarter: str) -> str:
    q_code = "Q1"
    if "Q2" in quarter:
        q_code = "Q2"
    elif "Q3" in quarter:
        q_code = "Q3"
    elif "Q4" in quarter:
        q_code = "Q4"
    return f"{factory}_{year}_{q_code}"


def get_network_path(conn) -> str:
    row = conn.execute("SELECT cfg_value FROM app_config WHERE cfg_key = 'network_path'").fetchone()
    path = str(row["cfg_value"] if row and row["cfg_value"] is not None else DEFAULT_NETWORK_PATH).strip()
    if path and not path.endswith("\\"):
        path += "\\"
    return path


def clean_text(txt: str) -> str:
    if txt is None:
        return ""
    s = str(txt).replace("\xa0", " ").replace("\t", " ").replace("\n", " ").replace("\r", " ")
    return " ".join(s.split()).strip()


def strip_arabic_titles(name_str: str) -> str:
    s = clean_text(name_str)
    s = re.sub(r"^(م/|م\.|أ/|أ\.|د/|د\.|مهندس|استاذ|أستاذ)\s*", "", s).strip()
    return s


def _encode_image_file(file_path: str) -> str:
    ext = os.path.splitext(file_path)[1].lower().replace(".", "")
    if ext == "jpg":
        ext = "jpeg"
    if not ext:
        ext = "png"
    try:
        with open(file_path, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("utf-8")
        return f"data:image/{ext};base64,{b64}"
    except Exception:
        return ""


def img_to_base64(rel_or_abs_path: str) -> str:
    if not rel_or_abs_path:
        return ""

    raw = str(rel_or_abs_path).strip()
    base_name = os.path.basename(raw)
    stem, ext = os.path.splitext(base_name)
    exts_to_try = [ext] if ext else [".png", ".jpg", ".jpeg", ".webp"]

    search_dirs = [
        "",
        BASE_DIR,
        os.path.join(BASE_DIR, "signatures"),
        os.path.join(BASE_DIR, "logos"),
        os.path.join(BASE_DIR, "assets"),
        os.path.join(BASE_DIR, "assets", "logos"),
    ]

    for d in search_dirs:
        if d == "":
            cand_base = raw
        elif d == BASE_DIR:
            cand_base = os.path.join(BASE_DIR, raw.lstrip("/\\"))
        else:
            cand_base = os.path.join(d, base_name)

        if os.path.isfile(cand_base):
            return _encode_image_file(cand_base)

        cand_stem = os.path.splitext(cand_base)[0]
        for e in exts_to_try:
            if os.path.isfile(cand_stem + e):
                return _encode_image_file(cand_stem + e)

    return ""


_FONT_CSS_CACHE = None
_VENDOR_BUNDLE_CACHE = None
_CODE_DIR = os.path.dirname(os.path.abspath(__file__))


def _resolve_assets_subdir(sub: str) -> str:
    cand_code = os.path.join(_CODE_DIR, "assets", sub)
    if os.path.isdir(cand_code):
        return cand_code
    return os.path.join(BASE_DIR, "assets", sub)


def get_local_font_css() -> str:
    global _FONT_CSS_CACHE
    if _FONT_CSS_CACHE is not None:
        return _FONT_CSS_CACHE

    fonts_dir = _resolve_assets_subdir("fonts")
    inlined_path = os.path.join(fonts_dir, "fonts_inlined.css")
    if os.path.isfile(inlined_path):
        try:
            with open(inlined_path, "r", encoding="utf-8") as f:
                _FONT_CSS_CACHE = f.read()
                return _FONT_CSS_CACHE
            # fallback if empty
        except Exception:
            pass

    font_candidates = [
        ("Cairo-Regular.ttf", 400, "truetype"),
        ("Cairo-Regular.woff2", 400, "woff2"),
        ("Cairo-SemiBold.ttf", 600, "truetype"),
        ("Cairo-SemiBold.woff2", 600, "woff2"),
        ("Cairo-Bold.ttf", 700, "truetype"),
        ("Cairo-Bold.woff2", 700, "woff2"),
        ("Cairo-ExtraBold.ttf", 800, "truetype"),
        ("Cairo-ExtraBold.woff2", 800, "woff2"),
    ]
    rules = []
    for fname, weight, fmt in font_candidates:
        fpath = os.path.join(fonts_dir, fname)
        if os.path.isfile(fpath):
            try:
                with open(fpath, "rb") as f:
                    b64 = base64.b64encode(f.read()).decode("utf-8")
                mime = "font/woff2" if fmt == "woff2" else "font/ttf"
                rules.append(f"""
                @font-face {{
                    font-family: 'Cairo';
                    src: url('data:{mime};base64,{b64}') format('{fmt}');
                    font-weight: {weight};
                    font-style: normal;
                    font-display: swap;
                }}
                """)
            except Exception:
                pass
    _FONT_CSS_CACHE = "\n".join(rules)
    return _FONT_CSS_CACHE


def get_offline_vendor_bundle() -> dict[str, str]:
    """قراءة حزمة Tailwind و Chart.js و FontAwesome والخطوط محلياً للعمل بدون إنترنت 100%."""
    global _VENDOR_BUNDLE_CACHE
    if _VENDOR_BUNDLE_CACHE is not None:
        return _VENDOR_BUNDLE_CACHE

    vendor_dir = _resolve_assets_subdir("vendor")
    bundle = {
        "tailwindcss_js": "",
        "chart_js": "",
        "fontawesome_css": "",
        "fonts_css": get_local_font_css(),
    }
    file_map = {
        "tailwindcss_js": os.path.join(vendor_dir, "tailwindcss.js"),
        "chart_js": os.path.join(vendor_dir, "chart.umd.min.js"),
        "fontawesome_css": os.path.join(vendor_dir, "fontawesome.all.min.css"),
    }
    for key, fpath in file_map.items():
        if os.path.isfile(fpath):
            try:
                with open(fpath, "r", encoding="utf-8") as f:
                    bundle[key] = f.read()
            except Exception:
                pass
    _VENDOR_BUNDLE_CACHE = bundle
    return bundle


def compute_audit_payload_hash(header: dict, docs: list = None, archive_rows: list = None, form_code: str = "") -> str:
    h = dict(header or {})
    canonical = {
        "form_code": str(form_code or ""),
        "unique_key": str(h.get("unique_key") or ""),
        "factory": str(h.get("factory") or ""),
        "department": str(h.get("department") or ""),
        "audit_number": str(h.get("audit_number") or ""),
        "notification_date": str(h.get("notification_date") or ""),
        "audit_date": str(h.get("audit_date") or ""),
        "audit_time": str(h.get("audit_time") or ""),
        "audit_type": str(h.get("audit_type") or ""),
        "auditee_name": str(h.get("auditee_name") or ""),
        "qa_manager": str(h.get("qa_manager") or ""),
        "team_json": str(h.get("team_json") or ""),
        "date_agreed": str(h.get("date_agreed") or ""),
        "alt_date": str(h.get("alt_date") or ""),
    }

    if form_code in ("IMP-IA-F03", "IMP-IA-F04", ""):
        canonical.update({
            "gen_result_1": str(h.get("gen_result_1") or ""),
            "gen_result_2": str(h.get("gen_result_2") or ""),
            "gen_result_3": str(h.get("gen_result_3") or ""),
            "eff_1": str(h.get("eff_1") or ""),
            "eff_2": str(h.get("eff_2") or ""),
            "eff_3": str(h.get("eff_3") or ""),
            "opp_1": str(h.get("opp_1") or ""),
            "opp_2": str(h.get("opp_2") or ""),
            "opp_3": str(h.get("opp_3") or ""),
            "unreviewed_items": str(h.get("unreviewed_items") or ""),
            "checklist_notes": str(h.get("checklist_notes") or ""),
            "capa_count": str(h.get("capa_count") or ""),
            "capa_date_agreed": str(h.get("capa_date_agreed") or ""),
            "capa_alt_date": str(h.get("capa_alt_date") or ""),
            "capa_delay_reason": str(h.get("capa_delay_reason") or ""),
        })

    if docs is not None:
        canonical["docs"] = [
            {
                "doc_code": str(d.get("doc_code") or ""),
                "doc_title": str(d.get("doc_title") or ""),
                "issue_no": str(d.get("issue_no") or ""),
                "rev_no": str(d.get("rev_no") or ""),
            }
            for d in docs
        ]

    if archive_rows is not None and form_code in ("IMP-IA-F03", "IMP-IA-F04", ""):
        canonical["items"] = [
            {
                "clause_ref": str(r.get("clause_ref") or ""),
                "question_text": str(r.get("question_text") or ""),
                "verification": str(r.get("verification") or ""),
                "notes": str(r.get("notes") or ""),
                "action_number": str(r.get("action_number") or ""),
            }
            for r in archive_rows
        ]

    raw_bytes = json.dumps(canonical, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw_bytes).hexdigest()


def get_user_signature_img(full_name: str, user_id: int = None, conn=None) -> str:
    if not full_name and not user_id:
        return ""

    owns_conn = conn is None
    if owns_conn:
        conn = get_conn()

    row = None
    try:
        cur = conn.cursor()
        if user_id:
            cur.execute("SELECT id, full_name, signature_image_path FROM users_sign WHERE id = ? AND is_active = 1", (user_id,))
            row = cur.fetchone()

        if not row and full_name:
            cur.execute(
                "SELECT id, full_name, signature_image_path FROM users_sign WHERE TRIM(full_name) = TRIM(?) AND is_active = 1",
                (full_name,)
            )
            row = cur.fetchone()

        if not row and full_name:
            clean_target = strip_arabic_titles(full_name)
            all_active = cur.execute(
                "SELECT id, full_name, signature_image_path FROM users_sign WHERE is_active = 1"
            ).fetchall()
            exact_stripped = [u for u in all_active if strip_arabic_titles(u["full_name"]) == clean_target]
            if len(exact_stripped) == 1:
                row = exact_stripped[0]
            elif not exact_stripped and clean_target:
                partial = [
                    u for u in all_active
                    if clean_target in strip_arabic_titles(u["full_name"])
                    or strip_arabic_titles(u["full_name"]) in clean_target
                ]
                if len(partial) == 1:
                    row = partial[0]
    finally:
        if owns_conn:
            conn.close()

    if row:
        if row["signature_image_path"]:
            b64 = img_to_base64(row["signature_image_path"])
            if b64:
                return b64
        uid = row["id"]
        b64_by_id = img_to_base64(f"signatures/sig_{uid}")
        if b64_by_id:
            return b64_by_id

    return ""


def get_role_signature_record(unique_key: str, form_code: str, role_key: str, fallback_name: str = "", fallback_date: str = "", conn=None) -> dict:
    owns_conn = conn is None
    if owns_conn:
        conn = get_conn()
    try:
        row = conn.execute(
            "SELECT * FROM audit_signatures WHERE unique_key = ? AND form_code = ? AND role_key = ?",
            (unique_key, form_code, role_key)
        ).fetchone()
        if row:
            row_keys = set(row.keys())
            name = row["signer_name"] or fallback_name
            dt = row["signed_date"] or fallback_date
            uid = row["signer_id"] if "signer_id" in row_keys else None
            p_hash = str(row["payload_hash"] or "").strip() if "payload_hash" in row_keys else ""
            return {
                "signed": True,
                "name": name,
                "date": format_date_ar(dt),
                "sig_b64": get_user_signature_img(name, user_id=uid, conn=conn),
                "signed_at": row["signed_at"] or "",
                "payload_hash": p_hash,
            }
    finally:
        if owns_conn:
            conn.close()

    return {
        "signed": False,
        "name": fallback_name,
        "date": format_date_ar(fallback_date),
        "sig_b64": "",
        "signed_at": "",
        "payload_hash": "",
    }


def verify_pin_and_sign(user_id: int, entered_pin: str, conn=None):
    ok, user_dict, _ = verify_pin_with_lockout(user_id, entered_pin, conn=conn)
    return ok, user_dict


def get_arabic_day_name(date_obj) -> str:
    days = {
        0: "الإثنين",
        1: "الثلاثاء",
        2: "الأربعاء",
        3: "الخميس",
        4: "الجمعة",
        5: "السبت",
        6: "الأحد",
    }
    return days.get(date_obj.weekday(), "")


def format_date_ar(val) -> str:
    if not val:
        return ""
    if isinstance(val, str):
        for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d"):
            try:
                return datetime.strptime(val.strip()[:10], fmt).strftime("%d/%m/%Y")
            except ValueError:
                continue
        return val
    return val.strftime("%d/%m/%Y")


def parse_date_safe(val):
    if not val:
        return datetime.now().date()
    if isinstance(val, str):
        for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d"):
            try:
                return datetime.strptime(val.strip()[:10], fmt).date()
            except ValueError:
                continue
    return datetime.now().date()


def check_audit_workflow_state(conn, unique_key: str) -> str:
    hdr = conn.execute("SELECT workflow_status FROM audit_headers WHERE unique_key = ?", (unique_key,)).fetchone()
    if hdr and hdr["workflow_status"]:
        st_val = str(hdr["workflow_status"]).strip().upper()
        if st_val in ("CLOSE", "CLOSED"):
            return "CLOSE"
        if st_val == "OPEN":
            return "OPEN"

    arch = conn.execute(
        "SELECT audit_status FROM audit_archive WHERE unique_key = ? LIMIT 1",
        (unique_key,)
    ).fetchone()
    if arch:
        st_a = str(arch["audit_status"] or "").strip().upper()
        if st_a in ("CLOSE", "CLOSED") or "معتمد" in st_a:
            return "CLOSE"
        return "OPEN"
    return "NOT_FOUND"


# ══════════════════════════════════════════════════════════════════════════════
# دوال مساعدة إضافية للتوافق مع التبويبات المحدّثة
# ══════════════════════════════════════════════════════════════════════════════
UPLOADS_DIR = os.path.join(BASE_DIR, "evidence")


def normalize_date_to_iso(val) -> str:
    if not val:
        return ""
    if isinstance(val, str):
        s = val.strip()[:10]
        for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d"):
            try:
                return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
            except ValueError:
                continue
        return s
    return val.strftime("%Y-%m-%d")


def get_quarter_from_date(date_obj) -> str:
    m = getattr(date_obj, "month", 1)
    if m <= 3:
        return "الربع الأول (Q1)"
    elif m <= 6:
        return "الربع الثاني (Q2)"
    elif m <= 9:
        return "الربع الثالث (Q3)"
    return "الربع الرابع (Q4)"


def get_available_quarters_for_year(year: int) -> list:
    return list(QUARTERS_LIST)


def safe_parse_json(raw_val, default=None):
    if default is None:
        default = {}
    if not raw_val:
        return default
    if isinstance(raw_val, (dict, list)):
        return raw_val
    try:
        return json.loads(str(raw_val))
    except Exception:
        return default


def get_status_badge(status_str: str) -> str:
    st_u = str(status_str or "").strip().upper()
    if st_u in ("CLOSE", "CLOSED", "منفذ"):
        return '<span style="background:#065f46;color:#6ee7b7;padding:4px 12px;border-radius:8px;font-weight:800;font-size:12.5px;">🔒 معتمد ومغلق (CLOSE)</span>'
    elif st_u in ("IN_PROGRESS", "OPEN", "جاري التنفيذ"):
        return '<span style="background:#78350f;color:#fde68a;padding:4px 12px;border-radius:8px;font-weight:800;font-size:12.5px;">⏳ قيد التنفيذ (OPEN)</span>'
    return '<span style="background:#1e293b;color:#cbd5e1;padding:4px 12px;border-radius:8px;font-weight:800;font-size:12.5px;">📝 مسودة / مخطط (DRAFT)</span>'


def save_uploaded_evidence(uploaded_file, prefix: str = "ev") -> str:
    os.makedirs(UPLOADS_DIR, exist_ok=True)
    safe_prefix = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in str(prefix or "ev")) or "ev"
    ext = os.path.splitext(uploaded_file.name)[1].lower() or ".jpg"
    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    rand_hex = secrets.token_hex(4)
    fname = f"{safe_prefix}_{ts}_{rand_hex}{ext}"
    fpath = os.path.join(UPLOADS_DIR, fname)
    with open(fpath, "wb") as f:
        f.write(uploaded_file.getvalue())
    return fname