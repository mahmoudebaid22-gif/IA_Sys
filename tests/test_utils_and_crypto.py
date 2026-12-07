from datetime import date

from database import hash_pin_pbkdf2, verify_pin_pbkdf2
from utils import (
    clean_text,
    compute_audit_payload_hash,
    format_date_ar,
    get_arabic_day_name,
    get_quarter_from_date,
    make_plan_key,
    normalize_date_to_iso,
    parse_date_safe,
    safe_parse_json,
    strip_arabic_titles,
)


def test_clean_text_and_strip_titles():
    assert clean_text("  م/\tأحمد\xa0علي \n") == "م/ أحمد علي"
    assert clean_text(None) == ""
    assert strip_arabic_titles("م/ محمود السيد") == "محمود السيد"
    assert strip_arabic_titles("د. سارة حسن") == "سارة حسن"


def test_date_parsing_and_formatting():
    assert parse_date_safe("2026-07-15") == date(2026, 7, 15)
    assert parse_date_safe("15/07/2026") == date(2026, 7, 15)
    assert normalize_date_to_iso("15/07/2026") == "2026-07-15"
    assert format_date_ar("2026-07-15") == "15/07/2026"
    assert get_arabic_day_name(date(2026, 7, 15)) == "الأربعاء"
    assert get_quarter_from_date(date(2026, 2, 10)) == "الربع الأول (Q1)"
    assert get_quarter_from_date(date(2026, 5, 10)) == "الربع الثاني (Q2)"
    assert get_quarter_from_date(date(2026, 8, 10)) == "الربع الثالث (Q3)"
    assert get_quarter_from_date(date(2026, 11, 10)) == "الربع الرابع (Q4)"


def test_make_plan_key_and_safe_parse_json():
    assert make_plan_key("Site-A", 2026, "الربع الثالث (Q3)") == "Site-A_2026_Q3"
    assert make_plan_key("Site-B", 2027, "الربع الرابع (Q4)") == "Site-B_2027_Q4"
    assert safe_parse_json('["A", "B"]', default=[]) == ["A", "B"]
    assert safe_parse_json("invalid-json", default={"fallback": True}) == {"fallback": True}


def test_pbkdf2_pin_hash_and_verify():
    hashed = hash_pin_pbkdf2("synthetic-pin-9988")
    assert hashed.startswith("pbkdf2_sha256$")
    assert verify_pin_pbkdf2("synthetic-pin-9988", hashed) is True
    assert verify_pin_pbkdf2("wrong-pin", hashed) is False
    assert verify_pin_pbkdf2("", hashed) is False
    assert verify_pin_pbkdf2("synthetic-pin-9988", "plain-text-not-pbkdf2") is False


def test_compute_audit_payload_hash_deterministic_and_tamper_evident():
    header = {
        "unique_key": "SYN-001",
        "factory": "Site-Alpha",
        "department": "Production",
        "audit_number": "IA-01",
        "audit_date": "2026-07-15",
        "auditee_name": "Synthetic Auditee",
    }
    docs = [{"doc_code": "SOP-01", "doc_title": "Assembly", "issue_no": "1", "rev_no": "0"}]
    items = [
        {
            "clause_ref": "SOP-01",
            "question_text": "Check calibration",
            "verification": "مطابق",
            "notes": "Verified",
            "action_number": "",
        }
    ]

    h1 = compute_audit_payload_hash(header, docs=docs, archive_rows=items, form_code="IMP-IA-F03")
    h2 = compute_audit_payload_hash(dict(header), docs=list(docs), archive_rows=list(items), form_code="IMP-IA-F03")
    assert h1 == h2

    tampered_items = [dict(items[0], verification="غير مطابق")]
    h3 = compute_audit_payload_hash(header, docs=docs, archive_rows=tampered_items, form_code="IMP-IA-F03")
    assert h3 != h1
