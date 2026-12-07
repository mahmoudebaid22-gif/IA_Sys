import os
import io
import json
import hashlib
import secrets
import sqlite3
import time
import threading
from datetime import datetime, timedelta
import streamlit as st
from logger_setup import BASE_DIR

try:
    from PIL import Image
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

DB_PATH = os.path.join(BASE_DIR, "factory_audit.db")
EVIDENCE_DIR = os.path.join(BASE_DIR, "evidence")
AUDITOR_DOCS_DIR = os.path.join(BASE_DIR, "auditor_docs")
LOGOS_DIR = os.path.join(BASE_DIR, "logos")
SNAPSHOTS_DIR = os.path.join(BASE_DIR, "backups", "snapshots")
DEFAULT_NETWORK_PATH = ""

DEFAULT_ORG_PROFILE = {
    "org_name_ar": "منصة المراجعة الداخلية",
    "org_name_en": "Internal Audit Platform",
    "org_subtitle_ar": "النظام الإداري المتكامل — مؤشرات الامتثال، الأداء الزمني، وحوكمة ISO 19011",
    "org_subtitle_en": "Integrated Management System — Compliance KPIs, Schedule SLA & ISO 19011 Governance",
    "org_ims_title_ar": "النظام الإداري المتكامل (IMS)",
    "org_unit_label_ar": "المصنع / الموقع",
    "org_unit_label_en": "Site / Branch",
    "org_standard_label": "ISO 9001:2015 / ISO 19011",
    "org_company1_ar": "المؤسسة / الشركة الرئيسية",
    "org_company1_en": "Enterprise Quality Management System",
    "org_company2_ar": "",
    "org_company2_en": "",
    "org_logo1_path": "",
    "org_logo2_path": "",
    "form_code_f01": "IMS-IA-PLAN",
    "form_code_f02": "IMP-IA-F02",
    "form_code_f03": "IMP-IA-F03",
    "form_code_f04": "IMP-IA-F04",
    "form_issue_rev": "Issue: 1 / Rev.: 0",
    "onboarding_completed": "1",
}

PERMISSION_DEFINITIONS = [
    {"key": "view_dashboard", "group": "المؤشرات والتقارير", "group_en": "Dashboard & Reports", "label_ar": "عرض لوحة المؤشرات التنفيذية", "label_en": "View Executive Dashboard"},
    {"key": "view_reports", "group": "المؤشرات والتقارير", "group_en": "Dashboard & Reports", "label_ar": "عرض وطباعة النماذج الرسمية A4", "label_en": "View & Print Official A4 Forms"},
    {"key": "export_mrm", "group": "المؤشرات والتقارير", "group_en": "Dashboard & Reports", "label_ar": "تصدير حزمة مراجعة الإدارة (MRM)", "label_en": "Export Management Review Pack (MRM)"},
    {"key": "view_plan", "group": "خطة توزيع المراجعين", "group_en": "Audit Plan", "label_ar": "استعراض خطة توزيع المراجعين", "label_en": "View Auditor Distribution Plan"},
    {"key": "edit_plan", "group": "خطة توزيع المراجعين", "group_en": "Audit Plan", "label_ar": "إنشاء وتعديل جدول خطة المراجعات", "label_en": "Create & Edit Audit Plan"},
    {"key": "approve_plan", "group": "خطة توزيع المراجعين", "group_en": "Audit Plan", "label_ar": "اعتماد وإغلاق خطط المراجعات الربعية", "label_en": "Approve & Lock Quarterly Plans"},
    {"key": "delete_plan", "group": "خطة توزيع المراجعين", "group_en": "Audit Plan", "label_ar": "حذف صفوف من خطة المراجعات", "label_en": "Delete Audit Plan Rows"},
    {"key": "exec_audit", "group": "تنفيذ المراجعات والتوقيع", "group_en": "Audit Execution & Sign-Off", "label_ar": "تنفيذ المراجعة الميدانية وتعبئة الفحص", "label_en": "Execute Field Audit & Checklist"},
    {"key": "sign_auditor", "group": "تنفيذ المراجعات والتوقيع", "group_en": "Audit Execution & Sign-Off", "label_ar": "التوقيع الإلكتروني بصفة (مراجع داخلي)", "label_en": "Sign Electronically as Internal Auditor"},
    {"key": "sign_auditee", "group": "تنفيذ المراجعات والتوقيع", "group_en": "Audit Execution & Sign-Off", "label_ar": "التوقيع الإلكتروني بصفة (مراجع عليه)", "label_en": "Sign Electronically as Auditee"},
    {"key": "sign_qa_manager", "group": "تنفيذ المراجعات والتوقيع", "group_en": "Audit Execution & Sign-Off", "label_ar": "التوقيع الإلكتروني بصفة (مدير توكيد الجودة)", "label_en": "Sign Electronically as QA Manager"},
    {"key": "reopen_closed_audit", "group": "تنفيذ المراجعات والتوقيع", "group_en": "Audit Execution & Sign-Off", "label_ar": "إعادة فتح مراجعة مغلقة (CLOSE → OPEN)", "label_en": "Reopen Closed Audit (CLOSE → OPEN)"},
    {"key": "view_capa", "group": "الإجراءات التصحيحية (CAPA)", "group_en": "CAPA & Effectiveness", "label_ar": "الاطلاع على سجل CAPA", "label_en": "View CAPA Records"},
    {"key": "manage_capa", "group": "الإجراءات التصحيحية (CAPA)", "group_en": "CAPA & Effectiveness", "label_ar": "الرد على CAPA ورفع الأدلة الميدانية", "label_en": "Respond to CAPA & Upload Evidence"},
    {"key": "verify_capa_voe", "group": "الإجراءات التصحيحية (CAPA)", "group_en": "CAPA & Effectiveness", "label_ar": "التحقق من الفعالية (VoE) وإغلاق CAPA", "label_en": "Verify Effectiveness (VoE) & Close CAPA"},
    {"key": "view_qualifications", "group": "تأهيل المراجعين", "group_en": "Auditor Qualifications", "label_ar": "عرض ملفات تأهيل المراجعين والشهادات", "label_en": "View Auditor Qualifications & Certs"},
    {"key": "manage_qualifications", "group": "تأهيل المراجعين", "group_en": "Auditor Qualifications", "label_ar": "إدارة بيانات المراجعين ورفع الشهادات", "label_en": "Manage Auditors & Certificates"},
    {"key": "view_master", "group": "قاعدة البيانات والمصانع", "group_en": "Database & Factories", "label_ar": "عرض البيانات المرجعية والأرشيف والمزامنة", "label_en": "View Master Data, Archive & Sync"},
    {"key": "edit_master_db", "group": "قاعدة البيانات والمصانع", "group_en": "Database & Factories", "label_ar": "تعديل وإضافة وحذف سجلات قاعدة البيانات والمصانع", "label_en": "Edit, Add & Delete DB & Factory Records"},
    {"key": "import_bulk_data", "group": "قاعدة البيانات والمصانع", "group_en": "Database & Factories", "label_ar": "استيراد Excel/CSV واستنساخ بيانات المصانع", "label_en": "Bulk Import Excel/CSV & Clone Factories"},
    {"key": "run_sql_console", "group": "قاعدة البيانات والمصانع", "group_en": "Database & Factories", "label_ar": "تشغيل أداة SQL Console المتقدمة", "label_en": "Use Advanced SQL Console"},
    {"key": "manage_users", "group": "إدارة النظام والأمان", "group_en": "System Admin & Security", "label_ar": "إدارة المستخدمين والأدوار والصلاحيات الفردية", "label_en": "Manage Users, Roles & Permissions"},
    {"key": "view_audit_log", "group": "إدارة النظام والأمان", "group_en": "System Admin & Security", "label_ar": "عرض سجل التدقيق المركزي وسجل السيرفر", "label_en": "View Central Audit Log & Server Logs"},
    {"key": "manage_system_ops", "group": "إدارة النظام والأمان", "group_en": "System Admin & Security", "label_ar": "إدارة النسخ الاحتياطي وإعدادات البريد والترويسة", "label_en": "Manage Backups, SMTP & Group Header"},
]

ALL_PERMISSION_KEYS = [p["key"] for p in PERMISSION_DEFINITIONS]

DEFAULT_ROLE_DEFINITIONS = {
    "admin": {
        "role_name_ar": "مدير النظام (Admin)",
        "role_name_en": "System Administrator (Admin)",
        "description": "صلاحية كاملة على جميع شاشات النظام وقاعدة البيانات وإدارة المستخدمين",
        "is_system": 1,
        "permissions": {k: True for k in ALL_PERMISSION_KEYS},
    },
    "quality_manager": {
        "role_name_ar": "مدير جودة (Quality Manager)",
        "role_name_en": "Quality Manager",
        "description": "إدارة خطط المراجعات واعتمادها والتوقيع كمدير جودة ومتابعة CAPA والتأهيل",
        "is_system": 1,
        "permissions": {
            "view_dashboard": True, "view_reports": True, "export_mrm": True,
            "view_plan": True, "edit_plan": True, "approve_plan": True, "delete_plan": True,
            "exec_audit": True, "sign_auditor": True, "sign_auditee": False, "sign_qa_manager": True, "reopen_closed_audit": False,
            "view_capa": True, "manage_capa": True, "verify_capa_voe": True,
            "view_qualifications": True, "manage_qualifications": True,
            "view_master": True, "edit_master_db": False, "import_bulk_data": False, "run_sql_console": False,
            "manage_users": False, "view_audit_log": False, "manage_system_ops": False,
        },
    },
    "auditor": {
        "role_name_ar": "مراجع داخلي (Auditor)",
        "role_name_en": "Internal Auditor",
        "description": "استعراض الخطط وتنفيذ المراجعات الميدانية والتوقيع كمراجع والتحقق من CAPA",
        "is_system": 1,
        "permissions": {
            "view_dashboard": True, "view_reports": True, "export_mrm": False,
            "view_plan": True, "edit_plan": False, "approve_plan": False, "delete_plan": False,
            "exec_audit": True, "sign_auditor": True, "sign_auditee": False, "sign_qa_manager": False, "reopen_closed_audit": False,
            "view_capa": True, "manage_capa": True, "verify_capa_voe": True,
            "view_qualifications": True, "manage_qualifications": False,
            "view_master": False, "edit_master_db": False, "import_bulk_data": False, "run_sql_console": False,
            "manage_users": False, "view_audit_log": False, "manage_system_ops": False,
        },
    },
    "auditee": {
        "role_name_ar": "جهة مراجع عليها (Auditee)",
        "role_name_en": "Auditee Representative",
        "description": "استعراض نتائج وملاحظات الإدارة والرد على CAPA والتوقيع كمراجع عليه",
        "is_system": 1,
        "permissions": {
            "view_dashboard": True, "view_reports": True, "export_mrm": False,
            "view_plan": True, "edit_plan": False, "approve_plan": False, "delete_plan": False,
            "exec_audit": False, "sign_auditor": False, "sign_auditee": True, "sign_qa_manager": False, "reopen_closed_audit": False,
            "view_capa": True, "manage_capa": True, "verify_capa_voe": False,
            "view_qualifications": False, "manage_qualifications": False,
            "view_master": False, "edit_master_db": False, "import_bulk_data": False, "run_sql_console": False,
            "manage_users": False, "view_audit_log": False, "manage_system_ops": False,
        },
    },
}

_INIT_LOCK = threading.Lock()
_CACHE_VER_LOCK = threading.Lock()
_DB_CACHE_VERSION = 0
_TABLES_INITIALIZED = False
_INITIALIZED_DB_PATH = None


def run_write_with_retry(fn, max_retries: int = 4, base_delay: float = 0.15):
    """تنفيذ عملية كتابة على SQLite مع إعادة محاولة تلقائية عند حدوث قفل مؤقت (database is locked)."""
    for attempt in range(max_retries):
        try:
            return fn()
        except sqlite3.OperationalError as ex:
            msg = str(ex).lower()
            if ("locked" in msg or "busy" in msg) and attempt < max_retries - 1:
                time.sleep(base_delay * (2 ** attempt))
                continue
            raise


def get_db_path() -> str:
    """إرجاع مسار قاعدة البيانات الفعلي مع دعم متغير البيئة AUDIT_DB_PATH للاختبارات المعزولة."""
    env_p = str(os.environ.get("AUDIT_DB_PATH") or "").strip()
    return env_p if env_p else DB_PATH


def get_conn():
    db_file = get_db_path()
    if not os.path.exists(db_file):
        ensure_tables(force=True)
    conn = sqlite3.connect(db_file, timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=30000;")
    conn.execute("PRAGMA temp_store=MEMORY;")
    conn.execute("PRAGMA cache_size=-16000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def clear_db_cache():
    """تحديث إصدار الكاش عند حدوث أي عملية إضافة أو تعديل أو توقيع بدون تفريغ قسري للذاكرة."""
    global _DB_CACHE_VERSION
    with _CACHE_VER_LOCK:
        _DB_CACHE_VERSION += 1


@st.cache_data(ttl=60, max_entries=16, show_spinner=False)
def cached_sidebar_stats(db_mtime: float) -> dict:
    """استعلام مخبأ لمؤشرات الشريط الجانبي والملخص العام."""
    conn = get_conn()
    try:
        total_sched = conn.execute("SELECT COUNT(*) FROM audit_schedule").fetchone()[0]
        done_sched = conn.execute(
            "SELECT COUNT(*) FROM audit_schedule WHERE actual_date IS NOT NULL AND TRIM(actual_date) != ''"
        ).fetchone()[0]
        open_drafts = conn.execute(
            "SELECT COUNT(*) FROM audit_headers WHERE UPPER(workflow_status) = 'OPEN'"
        ).fetchone()[0]
        open_capas = 0
        try:
            open_capas = conn.execute(
                "SELECT COUNT(*) FROM capa_actions WHERE capa_status != 'مغلق'"
            ).fetchone()[0]
        except Exception:
            open_capas = 0
        return {
            "total_sched": total_sched,
            "done_sched": done_sched,
            "open_drafts": open_drafts,
            "open_capas": open_capas,
        }
    finally:
        conn.close()


@st.cache_data(ttl=60, max_entries=128, show_spinner=False)
def cached_query_rows(query: str, params: tuple = (), db_mtime: float = 0.0) -> list:
    """تنفيذ استعلامات القراءة الثقيلة مع تخزين مؤقت لمدة 60 ثانية وحد أقصى للذاكرة."""
    conn = get_conn()
    try:
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_db_mtime() -> float:
    """إرجاع أحدث وقت تعديل لقاعدة البيانات مدمجاً مع رقم إصدار الكاش لضمان التحديث التلقائي."""
    db_file = get_db_path()
    mtimes = []
    for path in (db_file, f"{db_file}-wal"):
        try:
            if os.path.exists(path):
                mtimes.append(os.path.getmtime(path))
        except Exception:
            pass
    base_mtime = max(mtimes) if mtimes else 0.0
    return base_mtime + (_DB_CACHE_VERSION * 1e-4)


MAX_PIN_ATTEMPTS = 3
PIN_LOCKOUT_MINUTES = 15
PBKDF2_ITERATIONS = 120_000


def hash_pin_pbkdf2(plain_pin: str, salt_hex: str | None = None) -> str:
    """تشفير كلمة المرور / رمز PIN باستخدام PBKDF2-HMAC-SHA256."""
    if not salt_hex:
        salt_hex = secrets.token_hex(16)
    pin_clean = str(plain_pin or "").strip()
    dk = hashlib.pbkdf2_hmac(
        "sha256",
        pin_clean.encode("utf-8"),
        bytes.fromhex(salt_hex),
        PBKDF2_ITERATIONS,
    )
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt_hex}${dk.hex()}"


def verify_pin_pbkdf2(plain_pin: str, stored_hash: str) -> bool:
    """التحقق من كلمة المرور أو الـ PIN المشفر بصيغة PBKDF2-HMAC-SHA256 فقط."""
    pin_clean = str(plain_pin or "").strip()
    stored_clean = str(stored_hash or "").strip()
    if not stored_clean or not pin_clean or not stored_clean.startswith("pbkdf2_sha256$"):
        return False
    parts = stored_clean.split("$")
    if len(parts) != 4:
        return False
    try:
        iters = int(parts[1])
        salt_hex = parts[2]
        expected_hex = parts[3]
        dk = hashlib.pbkdf2_hmac(
            "sha256",
            pin_clean.encode("utf-8"),
            bytes.fromhex(salt_hex),
            iters,
        )
        return secrets.compare_digest(dk.hex(), expected_hex)
    except Exception:
        return False


def _verify_user_pin_and_lockout(
    conn,
    user_row,
    entered_pin: str,
    lock_label: str = "الحساب",
) -> tuple[bool, dict | None, str]:
    """التحقق الموحد من كلمة المرور / PIN والقفل الأمني لجدول users_sign."""
    user_dict = dict(user_row)
    user_id = user_dict["id"]
    user_keys = set(user_dict.keys())

    if int(user_dict.get("is_active") or 0) != 1:
        return False, None, "❌ الحساب غير نشط أو تم تعطيله، يرجى مراجعة مدير النظام."

    now_dt = datetime.now()
    locked_until_str = str(user_dict.get("locked_until") or "").strip() if "locked_until" in user_keys else ""
    if locked_until_str:
        lock_expired_or_invalid = False
        try:
            locked_dt = datetime.strptime(locked_until_str[:19], "%Y-%m-%d %H:%M:%S")
            if now_dt < locked_dt:
                mins_left = max(1, int((locked_dt - now_dt).total_seconds() // 60) + 1)
                return False, None, (
                    f"🔒 تم قفل {lock_label} مؤقتاً لتجاوز {MAX_PIN_ATTEMPTS} محاولات خاطئة. "
                    f"حاول مرة أخرى بعد {mins_left} دقيقة."
                )
            lock_expired_or_invalid = True
        except ValueError:
            lock_expired_or_invalid = True

        if lock_expired_or_invalid and "failed_attempts" in user_keys and "locked_until" in user_keys:
            conn.execute(
                "UPDATE users_sign SET failed_attempts = 0, locked_until = NULL WHERE id = ?",
                (user_id,),
            )
            conn.commit()
            user_dict["failed_attempts"] = 0
            user_dict["locked_until"] = None

    pin_clean = str(entered_pin or "").strip()
    if not pin_clean:
        return False, None, "❌ يرجى إدخال كلمة المرور / الرمز السري (PIN)."

    pbkdf2_stored = str(user_dict.get("pin_pbkdf2") or "").strip() if "pin_pbkdf2" in user_keys else ""
    raw_backup = str(user_dict.get("raw_pin_backup") or "").strip() if "raw_pin_backup" in user_keys else ""
    legacy_hash = str(user_dict.get("pin_hash") or "").strip() if "pin_hash" in user_keys else ""
    legacy_pin = str(user_dict.get("pin_code") or user_dict.get("pin") or "").strip()

    matched = False
    needs_upgrade = False

    if pbkdf2_stored.startswith("pbkdf2_sha256$"):
        matched = verify_pin_pbkdf2(pin_clean, pbkdf2_stored)
    else:
        sha256_pin = hashlib.sha256(pin_clean.encode("utf-8")).hexdigest()
        md5_pin = hashlib.md5(pin_clean.encode("utf-8")).hexdigest()
        if raw_backup and secrets.compare_digest(pin_clean, raw_backup):
            matched = True
            needs_upgrade = True
        elif legacy_hash and (
            secrets.compare_digest(pin_clean, legacy_hash)
            or secrets.compare_digest(sha256_pin.lower(), legacy_hash.lower())
            or secrets.compare_digest(md5_pin.lower(), legacy_hash.lower())
        ):
            matched = True
            needs_upgrade = True
        elif legacy_pin and secrets.compare_digest(pin_clean, legacy_pin):
            matched = True
            needs_upgrade = True

    if matched:
        now_str = now_dt.strftime("%Y-%m-%d %H:%M:%S")
        if needs_upgrade and "pin_pbkdf2" in user_keys:
            new_pbkdf2 = hash_pin_pbkdf2(pin_clean)
            if "failed_attempts" in user_keys and "locked_until" in user_keys:
                conn.execute("""
                    UPDATE users_sign
                    SET pin_pbkdf2 = ?, failed_attempts = 0, locked_until = NULL, pin_migrated_at = ?
                    WHERE id = ?
                """, (new_pbkdf2, now_str, user_id))
            else:
                conn.execute(
                    "UPDATE users_sign SET pin_pbkdf2 = ?, pin_migrated_at = ? WHERE id = ?",
                    (new_pbkdf2, now_str, user_id),
                )
            conn.commit()
        elif "failed_attempts" in user_keys and "locked_until" in user_keys:
            # تجنب الكتابة غير الضرورية في SQLite عند كل تسجيل دخول ناجح لتقليل التزاحم
            has_prior_failures = int(user_dict.get("failed_attempts") or 0) > 0
            has_prior_lock = bool(str(user_dict.get("locked_until") or "").strip())
            if has_prior_failures or has_prior_lock:
                conn.execute(
                    "UPDATE users_sign SET failed_attempts = 0, locked_until = NULL WHERE id = ?",
                    (user_id,),
                )
                conn.commit()
        user_dict["failed_attempts"] = 0
        user_dict["locked_until"] = None
        user_dict["role"] = str(user_dict.get("role") or "auditor").lower().strip()
        return True, user_dict, ""

    if "failed_attempts" in user_keys and "locked_until" in user_keys:
        curr_attempts = int(user_dict.get("failed_attempts") or 0) + 1
        if curr_attempts >= MAX_PIN_ATTEMPTS:
            lock_dt = (now_dt + timedelta(minutes=PIN_LOCKOUT_MINUTES)).strftime("%Y-%m-%d %H:%M:%S")
            conn.execute(
                "UPDATE users_sign SET failed_attempts = ?, locked_until = ? WHERE id = ?",
                (curr_attempts, lock_dt, user_id),
            )
            conn.commit()
            return False, None, (
                f"🔒 تم قفل {lock_label} لمدة {PIN_LOCKOUT_MINUTES} دقيقة "
                f"لتجاوز {MAX_PIN_ATTEMPTS} محاولات خاطئة."
            )
        conn.execute(
            "UPDATE users_sign SET failed_attempts = ?, locked_until = NULL WHERE id = ?",
            (curr_attempts, user_id),
        )
        conn.commit()
        rem = MAX_PIN_ATTEMPTS - curr_attempts
        return False, None, f"❌ الرمز السري غير صحيح (متبقي {rem} محاولات)."

    return False, None, "❌ الرمز السري غير صحيح."


def verify_pin_with_lockout(user_id: int, entered_pin: str, conn=None) -> tuple[bool, dict | None, str]:
    """التحقق من الرمز السري للتوقيع الإلكتروني مع تطبيق القفل الأمني الموحد."""
    owns_conn = conn is None
    if owns_conn:
        conn = get_conn()
    try:
        user = conn.execute("SELECT * FROM users_sign WHERE id = ?", (user_id,)).fetchone()
        if not user:
            return False, None, "❌ المستخدم غير موجود أو غير نشط."
        return _verify_user_pin_and_lockout(conn, user, entered_pin, lock_label="التوقيع لهذا المستخدم")
    finally:
        if owns_conn:
            conn.close()


def log_system_event(
    conn,
    username: str,
    full_name: str,
    role: str,
    action: str,
    target: str = "",
    details: str = "",
):
    """تسجيل كافة الأحداث والتعديلات في جدول system_audit_log."""
    try:
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute("""
            INSERT INTO system_audit_log (
                event_time, username, full_name, role, action, target, details
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            now_str,
            str(username or ""),
            str(full_name or ""),
            str(role or ""),
            str(action or ""),
            str(target or ""),
            str(details or ""),
        ))
        conn.commit()
    except Exception:
        pass


def authenticate_user(conn, login_id: str, password_or_pin: str) -> tuple[dict | None, str]:
    """التحقق من بيانات الدخول ضد جدول users_sign مع احترام القفل الأمني وإرجاع رسالة سبب واضحة."""
    clean_id = str(login_id or "").strip()
    clean_pin = str(password_or_pin or "").strip()
    if not clean_id or not clean_pin:
        return None, "❌ يرجى إدخال اسم المستخدم وكلمة المرور."

    row = conn.execute("""
        SELECT * FROM users_sign
        WHERE LOWER(TRIM(COALESCE(username, ''))) = LOWER(?)
           OR LOWER(TRIM(COALESCE(full_name, ''))) = LOWER(?)
        ORDER BY CASE WHEN LOWER(TRIM(COALESCE(username, ''))) = LOWER(?) THEN 0 ELSE 1 END,
                 is_active DESC, id ASC
        LIMIT 1
    """, (clean_id, clean_id, clean_id)).fetchone()

    if not row:
        return None, "❌ اسم المستخدم أو كلمة المرور غير صحيحة."

    ok, user_dict, err_msg = _verify_user_pin_and_lockout(
        conn, row, clean_pin, lock_label="الحساب"
    )
    if not ok or not user_dict:
        return None, err_msg or "❌ اسم المستخدم أو كلمة المرور غير صحيحة."

    return {
        "id": user_dict["id"],
        "username": str(user_dict.get("username") or user_dict.get("full_name") or "").strip(),
        "full_name": str(user_dict.get("full_name") or user_dict.get("username") or "").strip(),
        "role": str(user_dict.get("role") or "auditor").lower().strip(),
        "department": str(user_dict.get("department") or "").strip(),
        "factory": str(user_dict.get("factory") or "").strip(),
    }, ""


def create_daily_backup(max_keep: int = 30):
    """إنشاء نسخة احتياطية يومية تلقائية من قاعدة البيانات دون التأثير على البيانات الأصلية."""
    if os.environ.get("AUDIT_DB_PATH"):
        return None
    db_file = get_db_path()
    if not os.path.exists(db_file):
        return None
    daily_dir = os.path.join(BASE_DIR, "backups", "daily")
    os.makedirs(daily_dir, exist_ok=True)
    today_tag = datetime.now().strftime("%Y%m%d")
    backup_file = os.path.join(daily_dir, f"factory_audit_{today_tag}.db")
    if os.path.exists(backup_file):
        return backup_file

    tmp_file = backup_file + ".tmp"
    src_conn = sqlite3.connect(db_file, timeout=15.0)
    dst_conn = sqlite3.connect(tmp_file)
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()
    os.replace(tmp_file, backup_file)

    try:
        daily_files = sorted(
            [f for f in os.listdir(daily_dir) if f.startswith("factory_audit_") and f.endswith(".db")]
        )
        while len(daily_files) > max_keep:
            oldest = daily_files.pop(0)
            os.remove(os.path.join(daily_dir, oldest))
    except Exception:
        pass
    return backup_file


def _get_snapshots_dir() -> str:
    env_snap = str(os.environ.get("AUDIT_SNAPSHOTS_DIR") or "").strip()
    return env_snap if env_snap else SNAPSHOTS_DIR


def create_point_in_time_snapshot(label: str = "pre_db_edit", max_keep: int = 30) -> str | None:
    """إنشاء لقطة احتياطية فورية قبل أي تعديل أو حذف أو استيراد على قاعدة البيانات."""
    db_file = get_db_path()
    if not os.path.exists(db_file):
        return None
    snap_dir = _get_snapshots_dir()
    os.makedirs(snap_dir, exist_ok=True)
    safe_lbl = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in str(label or "snapshot"))[:40] or "snapshot"
    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    snap_file = os.path.join(snap_dir, f"snap_{ts}_{safe_lbl}.db")
    tmp_file = snap_file + ".tmp"
    src_conn = sqlite3.connect(db_file, timeout=15.0)
    dst_conn = sqlite3.connect(tmp_file)
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()
    os.replace(tmp_file, snap_file)

    try:
        snap_files = sorted(
            [f for f in os.listdir(snap_dir) if f.startswith("snap_") and f.endswith(".db")]
        )
        while len(snap_files) > max_keep:
            oldest = snap_files.pop(0)
            os.remove(os.path.join(snap_dir, oldest))
    except Exception:
        pass
    return snap_file


def list_db_snapshots() -> list[dict]:
    """استرجاع قائمة اللقطات الاحتياطية الفورية المتاحة."""
    snap_dir = _get_snapshots_dir()
    if not os.path.isdir(snap_dir):
        return []
    out = []
    for fname in sorted(os.listdir(snap_dir), reverse=True):
        if fname.startswith("snap_") and fname.endswith(".db"):
            fpath = os.path.join(snap_dir, fname)
            if os.path.isfile(fpath):
                st_info = os.stat(fpath)
                out.append({
                    "filename": fname,
                    "size_mb": round(st_info.st_size / (1024 * 1024), 2),
                    "created_at": datetime.fromtimestamp(st_info.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                })
    return out


def restore_db_snapshot(snapshot_filename: str) -> tuple[bool, str]:
    """استعادة لقطة احتياطية محددة إلى قاعدة البيانات النشطة مع أخذ نسخة أمان قبل الاستعادة."""
    snap_dir = _get_snapshots_dir()
    safe_name = os.path.basename(str(snapshot_filename or "").strip())
    snap_real = os.path.realpath(os.path.join(snap_dir, safe_name))
    dir_real = os.path.realpath(snap_dir)
    try:
        if os.path.commonpath([dir_real, snap_real]) != dir_real or not os.path.isfile(snap_real):
            return False, "❌ ملف اللقطة الاحتياطية غير موجود أو غير صالح."
    except ValueError:
        return False, "❌ مسار اللقطة الاحتياطية غير صالح."

    db_file = get_db_path()
    try:
        create_point_in_time_snapshot(label="before_restore")
        src_conn = sqlite3.connect(snap_real, timeout=15.0)
        dst_conn = sqlite3.connect(db_file, timeout=15.0)
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
            src_conn.close()
        clear_db_cache()
        return True, f"✅ تم استرجاع اللقطة ({safe_name}) بنجاح."
    except Exception as ex:
        return False, f"❌ تعذر استرجاع اللقطة: {ex}"


def get_org_profile(conn=None) -> dict[str, str]:
    """قراءة إعدادات هوية المؤسسة والشعارات وأكواد النماذج من app_config."""
    prof = dict(DEFAULT_ORG_PROFILE)
    owns_conn = conn is None
    try:
        if owns_conn:
            conn = get_conn()
        rows = conn.execute("SELECT cfg_key, cfg_value FROM app_config").fetchall()
        cfg_map = {str(r["cfg_key"]): str(r["cfg_value"] or "") for r in rows}
        for k in DEFAULT_ORG_PROFILE:
            if k in cfg_map and (cfg_map[k] != "" or k in ("org_company2_ar", "org_company2_en", "org_logo1_path", "org_logo2_path", "onboarding_completed")):
                prof[k] = cfg_map[k]
        if not prof["org_subtitle_ar"] and cfg_map.get("group_subtitle_ar"):
            prof["org_subtitle_ar"] = cfg_map["group_subtitle_ar"]
        if not prof["org_subtitle_en"] and cfg_map.get("group_subtitle_en"):
            prof["org_subtitle_en"] = cfg_map["group_subtitle_en"]
    except Exception:
        pass
    finally:
        if owns_conn and conn is not None:
            try:
                conn.close()
            except Exception:
                pass
    return prof


def save_org_logo(uploaded_file, slot: int = 1) -> str:
    """حفظ شعار المؤسسة المرفوع محلياً داخل مجلد logos وإرجاع مساره النسبي."""
    os.makedirs(LOGOS_DIR, exist_ok=True)
    ext = os.path.splitext(str(getattr(uploaded_file, "name", "") or ""))[1].lower()
    if ext not in (".png", ".jpg", ".jpeg", ".webp"):
        raise ValueError("❌ صيغة الشعار غير مدعومة. المسموح: PNG, JPG, JPEG, WEBP.")
    raw_bytes = uploaded_file.getvalue()
    filename = f"org_logo_{int(slot)}.png"
    full_path = os.path.join(LOGOS_DIR, filename)
    if HAS_PIL:
        img = Image.open(io.BytesIO(raw_bytes))
        if img.mode not in ("RGBA", "RGB"):
            img = img.convert("RGBA")
        if max(img.size) > 640:
            img.thumbnail((640, 640), Image.Resampling.LANCZOS)
        img.save(full_path, format="PNG", optimize=True)
    else:
        filename = f"org_logo_{int(slot)}{ext}"
        full_path = os.path.join(LOGOS_DIR, filename)
        with open(full_path, "wb") as f:
            f.write(raw_bytes)
    return os.path.join("logos", filename)


def seed_iso9001_starter_pack(conn, site_name: str, site_code: str = "SITE-01") -> dict[str, int]:
    """تهيئة حزمة بداية قياسية ISO 9001 لأي شركة جديدة (إدارات + وثائق + بنود فحص)."""
    clean_site = " ".join(str(site_name or "").split()).strip()
    if not clean_site:
        raise ValueError("يرجى إدخال اسم الموقع / المصنع أولاً.")

    conn.execute(
        "INSERT OR IGNORE INTO factories_master (factory_code, factory_name, is_active) VALUES (?, ?, 1)",
        (site_code.strip() or "SITE-01", clean_site),
    )

    starter_depts = [
        ("الإدارة العليا وممثل الإدارة", "مدير الجودة / ممثل الإدارة", "QMS-MGT-01", "سياسة الجودة والأهداف الاستراتيجية", [
            ("4.1 / 5.2", "هل تم تحديد سياق المنظمة وسياسة الجودة وإعلانها وفهمها لدى العاملين؟", "وثيقة سياق المنظمة وسياسة الجودة المعتمدة"),
            ("9.3", "هل يتم عقد اجتماعات مراجعة الإدارة الدورية وتوثيق المخرجات والقرارات؟", "محاضر اجتماعات مراجعة الإدارة"),
        ]),
        ("توكيد ومراقبة الجودة", "مدير الجودة", "QMS-QA-01", "إجراء المراجعة الداخلية وضبط عدم المطابقة", [
            ("8.6 / 8.7", "هل يتم فحص المنتجات/الخدمات وتوثيق حالات عدم المطابقة والإجراءات التصحيحية؟", "سجلات الفحص وتقارير عدم المطابقة CAPA"),
            ("9.2", "هل يتم تنفيذ برنامج المراجعات الداخلية وفق خطة معتمدة بمراجعين مؤهلين؟", "خطة المراجعات وملفات تأهيل المراجعين"),
        ]),
        ("الإنتاج / العمليات", "مدير العمليات", "QMS-OP-01", "إجراء تخطيط وضبط العمليات", [
            ("8.1 / 8.5", "هل تتوفر تعليمات التشغيل المحدثة في مواقع العمل ويتم الالتزام بها؟", "سجلات التشغيل اليومية وأوامر العمل"),
            ("7.1.5", "هل أجهزة القياس والاختبار معايرة وموثقة بشهادات صالحة؟", "سجل وشهادات المعايرة الدورية"),
        ]),
        ("الموارد البشرية والتدريب", "مدير الموارد البشرية", "QMS-HR-01", "إجراء الجدارة والتدريب", [
            ("7.2", "هل توجد خطة تدريب سنوية وسجلات كفاءة وتأهيل محدثة للموظفين؟", "سجلات التدريب وبطاقات الوصف الوظيفي"),
        ]),
        ("المشتريات والمخازن", "مدير سلاسل الإمداد", "QMS-SC-01", "إجراء تقييم الموردين والتخزين", [
            ("8.4", "هل يتم تقييم واختيار الموردين المعتمدين ومراجعة أدائهم دورياً؟", "قائمة الموردين المعتمدين وتقارير التقييم"),
        ]),
    ]

    cnt = {"depts": 0, "docs": 0, "chk": 0}
    for d_name, mgr, d_code, doc_title, items in starter_depts:
        c1 = conn.execute(
            "INSERT OR IGNORE INTO departments_master (factory, department, manager_name, email) VALUES (?, ?, ?, '')",
            (clean_site, d_name, mgr),
        )
        if c1.rowcount:
            cnt["depts"] += 1
        if not conn.execute(
            "SELECT 1 FROM dept_documents WHERE factory = ? AND department = ? AND doc_code = ?",
            (clean_site, d_name, d_code),
        ).fetchone():
            conn.execute(
                "INSERT INTO dept_documents (factory, department, doc_title, doc_code, issue_no, rev_no) VALUES (?, ?, ?, ?, '1', '0')",
                (clean_site, d_name, doc_title, d_code),
            )
            cnt["docs"] += 1
        for clause_ref, q_txt, ev_txt in items:
            if not conn.execute(
                "SELECT 1 FROM dept_checklist WHERE factory = ? AND department = ? AND question_text = ?",
                (clean_site, d_name, q_txt),
            ).fetchone():
                conn.execute(
                    "INSERT INTO dept_checklist (factory, department, doc_code, question_text, default_evidence) VALUES (?, ?, ?, ?, ?)",
                    (clean_site, d_name, d_code, q_txt, ev_txt),
                )
                cnt["chk"] += 1
    conn.commit()
    clear_db_cache()
    return cnt


def get_active_factories(conn, include_inactive: bool = False) -> list[str]:
    """إرجاع قائمة المصانع المسجلة ديناميكياً من factories_master والجداول المرتبطة بدون قوائم ثابتة."""
    names: list[str] = []
    seen: set[str] = set()
    try:
        sql = (
            "SELECT factory_name FROM factories_master ORDER BY id ASC"
            if include_inactive
            else "SELECT factory_name FROM factories_master WHERE COALESCE(is_active, 1) = 1 ORDER BY id ASC"
        )
        for r in conn.execute(sql).fetchall():
            fn = " ".join(str(r["factory_name"] or "").split()).strip()
            if fn and fn.lower() not in ("الكل", "all") and fn.lower() not in seen:
                seen.add(fn.lower())
                names.append(fn)
    except Exception:
        pass

    if not names:
        for q in (
            "SELECT DISTINCT factory AS fn FROM departments_master WHERE TRIM(COALESCE(factory, '')) != ''",
            "SELECT DISTINCT factory AS fn FROM audit_schedule WHERE TRIM(COALESCE(factory, '')) != ''",
            "SELECT DISTINCT factory AS fn FROM audit_headers WHERE TRIM(COALESCE(factory, '')) != ''",
        ):
            try:
                for r in conn.execute(q).fetchall():
                    fn = " ".join(str(r["fn"] or "").split()).strip()
                    if fn and fn.lower() not in ("الكل", "all") and fn.lower() not in seen:
                        seen.add(fn.lower())
                        names.append(fn)
            except Exception:
                pass
    return names


def ensure_tables(force: bool = False):
    """تهيئة الجداول والفهارس المساعدة مرة واحدة لكل تشغيل بدون المساس بأي بيانات أو أعمدة قائمة."""
    global _TABLES_INITIALIZED, _INITIALIZED_DB_PATH
    db_file = get_db_path()
    if _TABLES_INITIALIZED and _INITIALIZED_DB_PATH == db_file and not force:
        return

    with _INIT_LOCK:
        if _TABLES_INITIALIZED and _INITIALIZED_DB_PATH == db_file and not force:
            return

        is_brand_new_db = not os.path.exists(db_file)
        if is_brand_new_db:
            db_parent = os.path.dirname(os.path.abspath(db_file))
            if db_parent:
                os.makedirs(db_parent, exist_ok=True)

        conn = sqlite3.connect(db_file, timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA busy_timeout=30000;")
            conn.execute("PRAGMA temp_store=MEMORY;")
            conn.execute("PRAGMA cache_size=-16000;")
            conn.execute("PRAGMA foreign_keys=ON;")
            cur = conn.cursor()

            # 1. جدول إعدادات النظام
            cur.execute("""
                CREATE TABLE IF NOT EXISTS app_config (
                    cfg_key TEXT PRIMARY KEY,
                    cfg_value TEXT
                )
            """)
            cur.execute(
                "INSERT OR IGNORE INTO app_config (cfg_key, cfg_value) VALUES (?, ?)",
                ("network_path", DEFAULT_NETWORK_PATH)
            )

            # 2. جدول رؤوس خطط التوزيع الربعية
            cur.execute("""
                CREATE TABLE IF NOT EXISTS audit_plans_master (
                    plan_key TEXT PRIMARY KEY,
                    factory TEXT,
                    plan_year INTEGER,
                    plan_quarter TEXT,
                    plan_status TEXT DEFAULT 'OPEN',
                    created_at TEXT,
                    approved_at TEXT,
                    last_edit_note TEXT
                )
            """)

            # 3. جدول خطة توزيع المراجعين التفصيلية
            cur.execute("""
                CREATE TABLE IF NOT EXISTS audit_schedule (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    factory TEXT,
                    department TEXT,
                    auditor_name TEXT,
                    auditor_dept TEXT,
                    audit_number TEXT,
                    planned_day TEXT,
                    planned_date TEXT,
                    actual_day TEXT,
                    actual_date TEXT,
                    status TEXT DEFAULT 'مخطط',
                    unique_key TEXT,
                    plan_year INTEGER DEFAULT 2026,
                    plan_quarter TEXT DEFAULT 'الربع الثالث (Q3)',
                    plan_key TEXT
                )
            """)

            cols_sched = {r[1] for r in cur.execute("PRAGMA table_info(audit_schedule)").fetchall()}
            if "plan_year" not in cols_sched:
                cur.execute("ALTER TABLE audit_schedule ADD COLUMN plan_year INTEGER DEFAULT 2026")
            if "plan_quarter" not in cols_sched:
                cur.execute("ALTER TABLE audit_schedule ADD COLUMN plan_quarter TEXT DEFAULT 'الربع الثالث (Q3)'")
            if "plan_key" not in cols_sched:
                cur.execute("ALTER TABLE audit_schedule ADD COLUMN plan_key TEXT")

            # 4. جدول بيانات الترويسة والتقرير لكل مراجعة
            cur.execute("""
                CREATE TABLE IF NOT EXISTS audit_headers (
                    unique_key TEXT PRIMARY KEY,
                    factory TEXT,
                    department TEXT,
                    audit_number TEXT,
                    notification_date TEXT,
                    audit_date TEXT,
                    audit_day TEXT,
                    audit_time TEXT,
                    audit_type TEXT,
                    auditee_name TEXT,
                    qa_manager TEXT,
                    team_json TEXT,
                    gen_result_1 TEXT,
                    gen_result_2 TEXT,
                    gen_result_3 TEXT,
                    eff_1 TEXT,
                    eff_2 TEXT,
                    eff_3 TEXT,
                    opp_1 TEXT,
                    opp_2 TEXT,
                    opp_3 TEXT,
                    unreviewed_items TEXT,
                    capa_count TEXT,
                    date_agreed TEXT,
                    alt_date TEXT,
                    workflow_status TEXT DEFAULT 'OPEN',
                    checklist_notes TEXT,
                    capa_date_agreed TEXT,
                    capa_alt_date TEXT,
                    capa_delay_reason TEXT,
                    docs_snapshot_json TEXT,
                    updated_at TEXT,
                    updated_by TEXT
                )
            """)

            cols_hdr = {r[1] for r in cur.execute("PRAGMA table_info(audit_headers)").fetchall()}
            hdr_migrations = {
                "workflow_status": "TEXT DEFAULT 'OPEN'",
                "checklist_notes": "TEXT",
                "capa_date_agreed": "TEXT",
                "capa_alt_date": "TEXT",
                "capa_delay_reason": "TEXT",
                "docs_snapshot_json": "TEXT",
                "updated_at": "TEXT",
                "updated_by": "TEXT",
            }
            for col_name, col_def in hdr_migrations.items():
                if col_name not in cols_hdr:
                    cur.execute(f"ALTER TABLE audit_headers ADD COLUMN {col_name} {col_def}")

            # 5. جدول التوقيعات الإلكترونية المستقلة
            cur.execute("""
                CREATE TABLE IF NOT EXISTS audit_signatures (
                    unique_key TEXT,
                    form_code TEXT,
                    role_key TEXT,
                    signer_id INTEGER,
                    signer_name TEXT,
                    signed_date TEXT,
                    signed_at TEXT,
                    payload_hash TEXT,
                    PRIMARY KEY (unique_key, form_code, role_key)
                )
            """)

            cols_sigs = {r[1] for r in cur.execute("PRAGMA table_info(audit_signatures)").fetchall()}
            if "payload_hash" not in cols_sigs:
                cur.execute("ALTER TABLE audit_signatures ADD COLUMN payload_hash TEXT")

            # 6. جدول متابعة الإجراءات التصحيحية والوقائية (CAPA & VoE)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS capa_actions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    action_number TEXT,
                    unique_key TEXT,
                    factory TEXT,
                    department TEXT,
                    clause_ref TEXT,
                    nc_description TEXT,
                    item_key TEXT DEFAULT '',
                    root_cause TEXT DEFAULT '',
                    corrective_action TEXT DEFAULT '',
                    responsible_person TEXT DEFAULT '',
                    due_date TEXT DEFAULT '',
                    capa_status TEXT DEFAULT 'مفتوح',
                    voe_status TEXT DEFAULT 'لم يتم التحقق',
                    voe_notes TEXT DEFAULT '',
                    evidence_paths_json TEXT DEFAULT '[]',
                    updated_at TEXT
                )
            """)

            cols_capa = {r[1] for r in cur.execute("PRAGMA table_info(capa_actions)").fetchall()}
            if "item_key" not in cols_capa:
                cur.execute("ALTER TABLE capa_actions ADD COLUMN item_key TEXT DEFAULT ''")

            # 7. جدول سجل التدقيق المركزي (Sprint 4)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS system_audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_time TEXT,
                    username TEXT,
                    full_name TEXT,
                    role TEXT,
                    action TEXT,
                    target TEXT,
                    details TEXT
                )
            """)

            # 8. الجداول المرجعية والأرشيف الأساسية
            cur.execute("""
                CREATE TABLE IF NOT EXISTS audit_archive (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    factory_name TEXT NOT NULL,
                    col_a_info TEXT,
                    department TEXT,
                    audit_number TEXT,
                    audit_date TEXT,
                    col_e_info TEXT,
                    col_f_info TEXT,
                    auditor_name TEXT,
                    clause_ref TEXT,
                    question_text TEXT,
                    verification TEXT,
                    notes TEXT,
                    action_number TEXT,
                    unique_key TEXT,
                    audit_status TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

            cur.execute("""
                CREATE TABLE IF NOT EXISTS departments_master (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    factory TEXT,
                    department TEXT NOT NULL,
                    manager_name TEXT,
                    email TEXT DEFAULT '',
                    UNIQUE(factory, department)
                )
            """)
            cols_depts = {r[1] for r in cur.execute("PRAGMA table_info(departments_master)").fetchall()}
            if "email" not in cols_depts:
                cur.execute("ALTER TABLE departments_master ADD COLUMN email TEXT DEFAULT ''")

            cur.execute("""
                CREATE TABLE IF NOT EXISTS auditors_team (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    factory TEXT,
                    full_name TEXT NOT NULL,
                    emp_code TEXT,
                    job_title TEXT,
                    auditor_dept TEXT,
                    team_role TEXT,
                    qualification_degree TEXT DEFAULT '',
                    approval_date TEXT DEFAULT '',
                    audit_scopes TEXT DEFAULT '',
                    personal_card_path TEXT DEFAULT '',
                    qualification_status TEXT DEFAULT 'مؤهل'
                )
            """)
            cols_aud = {r[1] for r in cur.execute("PRAGMA table_info(auditors_team)").fetchall()}
            aud_migrations = {
                "qualification_degree": "TEXT DEFAULT ''",
                "approval_date": "TEXT DEFAULT ''",
                "audit_scopes": "TEXT DEFAULT ''",
                "personal_card_path": "TEXT DEFAULT ''",
                "qualification_status": "TEXT DEFAULT 'مؤهل'",
            }
            for col_name, col_def in aud_migrations.items():
                if col_name not in cols_aud:
                    cur.execute(f"ALTER TABLE auditors_team ADD COLUMN {col_name} {col_def}")

            cur.execute("""
                CREATE TABLE IF NOT EXISTS auditor_certificates (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    auditor_id INTEGER NOT NULL,
                    cert_title TEXT NOT NULL,
                    issuer TEXT DEFAULT '',
                    issue_date TEXT DEFAULT '',
                    expiry_date TEXT DEFAULT '',
                    file_path TEXT NOT NULL,
                    uploaded_at TEXT,
                    uploaded_by TEXT DEFAULT '',
                    FOREIGN KEY (auditor_id) REFERENCES auditors_team(id) ON DELETE CASCADE
                )
            """)
            cur.execute("CREATE INDEX IF NOT EXISTS idx_aud_certs_aud ON auditor_certificates(auditor_id)")

            cur.execute("""
                CREATE TABLE IF NOT EXISTS dept_documents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    factory TEXT,
                    department TEXT NOT NULL,
                    doc_title TEXT NOT NULL,
                    doc_code TEXT,
                    issue_no TEXT DEFAULT '1',
                    rev_no TEXT DEFAULT '0'
                )
            """)

            cur.execute("""
                CREATE TABLE IF NOT EXISTS dept_checklist (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    factory TEXT,
                    department TEXT NOT NULL,
                    doc_code TEXT,
                    question_text TEXT NOT NULL,
                    default_evidence TEXT
                )
            """)

            # 9. ترقية جدول users_sign بأمان لدعم الصلاحيات والدخول المؤسسي
            cur.execute("""
                CREATE TABLE IF NOT EXISTS users_sign (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    full_name TEXT,
                    signature_image_path TEXT,
                    is_active INTEGER DEFAULT 1
                )
            """)
            cols_users = {r[1] for r in cur.execute("PRAGMA table_info(users_sign)").fetchall()}
            user_migrations = {
                "pin_pbkdf2": "TEXT",
                "failed_attempts": "INTEGER DEFAULT 0",
                "locked_until": "TEXT",
                "pin_migrated_at": "TEXT",
                "username": "TEXT",
                "role": "TEXT DEFAULT 'auditor'",
                "department": "TEXT DEFAULT ''",
                "factory": "TEXT DEFAULT ''",
                "email": "TEXT DEFAULT ''",
                "scope_mode": "TEXT DEFAULT 'role_default'",
                "allowed_factories_json": "TEXT DEFAULT '[]'",
                "allowed_departments_json": "TEXT DEFAULT '[]'",
                "must_change_password": "INTEGER DEFAULT 0",
            }
            for col_name, col_def in user_migrations.items():
                if col_name not in cols_users:
                    cur.execute(f"ALTER TABLE users_sign ADD COLUMN {col_name} {col_def}")

            # 9b. جداول المصانع المفتوحة، الأدوار المخصصة، والصلاحيات الفردية
            cur.execute("""
                CREATE TABLE IF NOT EXISTS factories_master (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    factory_code TEXT DEFAULT '',
                    factory_name TEXT NOT NULL UNIQUE,
                    factory_name_en TEXT DEFAULT '',
                    is_active INTEGER DEFAULT 1,
                    notes TEXT DEFAULT '',
                    created_at TEXT DEFAULT (datetime('now', 'localtime'))
                )
            """)
            # تعبئة المصانع الحقيقية الموجودة مسبقاً في الجداول فقط (بدون إضافة أي بيانات تجريبية)
            existing_facs = set()
            for q_fac in (
                "SELECT DISTINCT factory AS fn FROM departments_master",
                "SELECT DISTINCT factory AS fn FROM audit_schedule",
                "SELECT DISTINCT factory AS fn FROM audit_headers",
                "SELECT DISTINCT factory AS fn FROM dept_checklist",
                "SELECT DISTINCT factory AS fn FROM dept_documents",
                "SELECT DISTINCT factory AS fn FROM auditors_team",
                "SELECT DISTINCT factory_name AS fn FROM audit_archive",
            ):
                for fr in cur.execute(q_fac).fetchall():
                    fn_c = " ".join(str(fr["fn"] or "").split()).strip()
                    if fn_c and fn_c.lower() not in ("الكل", "all"):
                        existing_facs.add(fn_c)
            for idx_f, fn_c in enumerate(sorted(existing_facs), start=1):
                cur.execute(
                    """
                    INSERT OR IGNORE INTO factories_master (factory_code, factory_name, factory_name_en, is_active)
                    VALUES (?, ?, ?, 1)
                    """,
                    (f"FAC-{idx_f:02d}", fn_c, ""),
                )

            cur.execute("""
                CREATE TABLE IF NOT EXISTS roles_master (
                    role_key TEXT PRIMARY KEY,
                    role_name_ar TEXT NOT NULL,
                    role_name_en TEXT DEFAULT '',
                    permissions_json TEXT NOT NULL,
                    is_system INTEGER DEFAULT 0,
                    description TEXT DEFAULT '',
                    updated_at TEXT DEFAULT (datetime('now', 'localtime'))
                )
            """)
            for r_key, r_def in DEFAULT_ROLE_DEFINITIONS.items():
                cur.execute(
                    """
                    INSERT OR IGNORE INTO roles_master (
                        role_key, role_name_ar, role_name_en, permissions_json, is_system, description
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        r_key,
                        r_def["role_name_ar"],
                        r_def["role_name_en"],
                        json.dumps(r_def["permissions"], ensure_ascii=False),
                        int(r_def.get("is_system", 1)),
                        r_def.get("description", ""),
                    ),
                )

            cur.execute("""
                CREATE TABLE IF NOT EXISTS user_permissions (
                    user_id INTEGER NOT NULL,
                    perm_key TEXT NOT NULL,
                    is_allowed INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT DEFAULT (datetime('now', 'localtime')),
                    updated_by TEXT DEFAULT '',
                    PRIMARY KEY (user_id, perm_key),
                    FOREIGN KEY (user_id) REFERENCES users_sign(id) ON DELETE CASCADE
                )
            """)
            cur.execute("CREATE INDEX IF NOT EXISTS idx_user_perms_uid ON user_permissions(user_id)")

            # تعبئة username و role الافتراضيين للسجلات القديمة وتنظيف أي تكرار قبل الفهرس الفريد
            cur.execute("""
                UPDATE users_sign
                SET username = TRIM(full_name)
                WHERE (username IS NULL OR TRIM(username) = '')
                  AND full_name IS NOT NULL AND TRIM(full_name) != ''
            """)
            cur.execute("""
                UPDATE users_sign
                SET role = LOWER(TRIM(COALESCE(role, 'auditor')))
                WHERE role IS NULL OR TRIM(role) = '' OR role != LOWER(TRIM(role))
            """)

            all_u_rows = cur.execute(
                "SELECT id, username, full_name, is_active FROM users_sign ORDER BY is_active DESC, id ASC"
            ).fetchall()
            seen_unames = set()
            for u_row in all_u_rows:
                uid = u_row["id"]
                raw_uname = str(u_row["username"] or u_row["full_name"] or f"user_{uid}").strip()
                if not raw_uname:
                    raw_uname = f"user_{uid}"
                cand = raw_uname
                if cand.lower() in seen_unames:
                    suffix_idx = 0
                    while True:
                        cand_try = f"{raw_uname}_{uid}" if suffix_idx == 0 else f"{raw_uname}_{uid}_{suffix_idx}"
                        if cand_try.lower() not in seen_unames:
                            cand = cand_try
                            break
                        suffix_idx += 1
                seen_unames.add(cand.lower())
                if cand != str(u_row["username"] or ""):
                    cur.execute("UPDATE users_sign SET username = ? WHERE id = ?", (cand, uid))

            cur.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_username_unique ON users_sign(LOWER(TRIM(username)))"
            )

            # تحديث قائمة الأعمدة بعد الإضافة للتحقق من وجود pin_hash (قد يكون NOT NULL في الجداول القديمة)
            cols_users_latest = {r[1] for r in cur.execute("PRAGMA table_info(users_sign)").fetchall()}

            # إنشاء حساب مدير نظام افتراضي (admin / admin123) إن لم يوجد أي حساب admin نشط
            has_admin = cur.execute(
                "SELECT COUNT(*) FROM users_sign WHERE LOWER(TRIM(COALESCE(role, ''))) = 'admin' AND is_active = 1"
            ).fetchone()[0]
            if has_admin == 0:
                default_admin_pbkdf2 = hash_pin_pbkdf2("admin123")
                now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                admin_uname = "admin"
                if cur.execute(
                    "SELECT 1 FROM users_sign WHERE LOWER(TRIM(COALESCE(username, ''))) = ?",
                    (admin_uname,),
                ).fetchone():
                    admin_uname = f"admin_{secrets.token_hex(2)}"
                must_chg = 1 if is_brand_new_db else 0
                if "pin_hash" in cols_users_latest:
                    cur.execute("""
                        INSERT INTO users_sign (
                            full_name, username, role, department, factory, is_active, must_change_password, pin_hash, pin_pbkdf2, pin_migrated_at
                        ) VALUES ('مدير النظام', ?, 'admin', 'الجودة ونظم المعلومات', 'الكل', 1, ?, '', ?, ?)
                    """, (admin_uname, must_chg, default_admin_pbkdf2, now_ts))
                else:
                    cur.execute("""
                        INSERT INTO users_sign (
                            full_name, username, role, department, factory, is_active, must_change_password, pin_pbkdf2, pin_migrated_at
                        ) VALUES ('مدير النظام', ?, 'admin', 'الجودة ونظم المعلومات', 'الكل', 1, ?, ?, ?)
                    """, (admin_uname, must_chg, default_admin_pbkdf2, now_ts))

            # تهيئة هوية المؤسسة في app_config: للبيانات القديمة نحافظ على الترويسة الحالية، وللعملاء الجدد تكون عامة + تفعيل معالج التأسيس
            if is_brand_new_db:
                for k_org, v_org in DEFAULT_ORG_PROFILE.items():
                    if k_org == "onboarding_completed":
                        v_org = "0"
                    cur.execute("INSERT OR IGNORE INTO app_config (cfg_key, cfg_value) VALUES (?, ?)", (k_org, v_org))
            else:
                has_legacy_first = "فيرست ورق" in existing_facs
                legacy_defaults = dict(DEFAULT_ORG_PROFILE)
                if has_legacy_first:
                    legacy_defaults.update({
                        "org_company1_ar": "شركة باك لاين للتنمية الصناعية ش.م.م",
                        "org_company1_en": "Pack Line Co. For Industrial Development S.A.E",
                        "org_company2_ar": "شركة فيرست للتنمية الصناعية ش.م.م",
                        "org_company2_en": "First Co. For Industrial Development S.A.E",
                        "org_logo1_path": "packline.png",
                        "org_logo2_path": "first.png",
                    })
                for k_org, v_org in legacy_defaults.items():
                    cur.execute("INSERT OR IGNORE INTO app_config (cfg_key, cfg_value) VALUES (?, ?)", (k_org, v_org))

            # 10. فهارس الأداء
            cur.execute("CREATE INDEX IF NOT EXISTS idx_sched_plan_key ON audit_schedule(plan_key)")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_sched_uk ON audit_schedule(unique_key)")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_sigs_uk ON audit_signatures(unique_key)")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_capa_uk ON capa_actions(unique_key)")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_capa_status ON capa_actions(capa_status)")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_syslog_time ON system_audit_log(event_time)")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_arch_uk ON audit_archive(unique_key)")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_arch_dept ON audit_archive(department)")

            orphan_rows = cur.execute("SELECT DISTINCT factory FROM audit_schedule WHERE plan_key IS NULL OR TRIM(plan_key) = ''").fetchall()
            for orow in orphan_rows:
                fac_name = orow["factory"] or "فيرست ورق"
                p_key = f"{fac_name}_2026_Q3"
                cur.execute("""
                    INSERT OR IGNORE INTO audit_plans_master (
                        plan_key, factory, plan_year, plan_quarter, plan_status, created_at
                    ) VALUES (?, ?, 2026, 'الربع الثالث (Q3)', 'OPEN', ?)
                """, (p_key, fac_name, datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
                cur.execute("""
                    UPDATE audit_schedule
                    SET plan_year = 2026, plan_quarter = 'الربع الثالث (Q3)', plan_key = ?
                    WHERE (plan_key IS NULL OR TRIM(plan_key) = '') AND COALESCE(factory, 'فيرست ورق') = ?
                """, (p_key, fac_name))

            count_sched = cur.execute("SELECT COUNT(*) FROM audit_schedule").fetchone()[0]
            if count_sched == 0 and (not is_brand_new_db or os.environ.get("AUDIT_SEED_SAMPLE") == "1"):
                default_factory = "فيرست ورق"
                try:
                    f_row = cur.execute("SELECT DISTINCT factory FROM departments_master WHERE factory IS NOT NULL LIMIT 1").fetchone()
                    if f_row and f_row[0]:
                        default_factory = f_row[0]
                except Exception:
                    pass

                default_plan_key = f"{default_factory}_2026_Q3"
                cur.execute("""
                    INSERT OR IGNORE INTO audit_plans_master (
                        plan_key, factory, plan_year, plan_quarter, plan_status, created_at
                    ) VALUES (?, ?, 2026, 'الربع الثالث (Q3)', 'OPEN', ?)
                """, (default_plan_key, default_factory, datetime.now().strftime("%Y-%m-%d %H:%M:%S")))

                initial_schedule = [
                    (default_factory, "تخطيط الصيانة", "هاني سعد", "توكيد الجودة", "2/2026", "الأحد", "2026-08-23", "", "", "مخطط", "", 2026, "الربع الثالث (Q3)", default_plan_key),
                    (default_factory, "مراقبة الجودة", "محمد عبد الرحمن", "توكيد الجودة", "3/2026", "الأحد", "2026-08-23", "", "", "مخطط", "", 2026, "الربع الثالث (Q3)", default_plan_key),
                    (default_factory, "الشحن والتصدير ومخزن المنتج التام", "محمود عبيد", "توكيد الجودة", "2/2026", "الثلاثاء", "2026-07-21", "", "", "مخطط", "", 2026, "الربع الثالث (Q3)", default_plan_key),
                    (default_factory, "الشئون الإدارية", "محمود عبيد", "توكيد الجودة", "2/2026", "الثلاثاء", "2026-09-22", "", "", "مخطط", "", 2026, "الربع الثالث (Q3)", default_plan_key),
                    (default_factory, "مخزن المواد الخام الورقية", "محمود عبيد", "توكيد الجودة", "2/2026", "الإثنين", "2026-07-20", "", "", "مخطط", "", 2026, "الربع الثالث (Q3)", default_plan_key),
                    (default_factory, "مخزن مستلزمات الإنتاج وقطع الغيار", "هاني سعد", "توكيد الجودة", "2/2026", "الثلاثاء", "2026-07-21", "", "", "مخطط", "", 2026, "الربع الثالث (Q3)", default_plan_key),
                    (default_factory, "التدريب", "محمود عبيد", "توكيد الجودة", "2/2026", "الأربعاء", "2026-09-23", "", "", "مخطط", "", 2026, "الربع الثالث (Q3)", default_plan_key),
                    (default_factory, "الموارد البشرية", "محمود عبيد", "توكيد الجودة", "2/2026", "الخميس", "2026-09-24", "", "", "مخطط", "", 2026, "الربع الثالث (Q3)", default_plan_key),
                    (default_factory, "الأمن والسلامة والصحة المهنية والبيئة", "هاني سعد", "توكيد الجودة", "2/2026", "الثلاثاء", "2026-09-22", "", "", "مخطط", "", 2026, "الربع الثالث (Q3)", default_plan_key),
                    (default_factory, "المشتريات", "هاني سعد", "توكيد الجودة", "2/2026", "الإثنين", "2026-08-24", "", "", "مخطط", "", 2026, "الربع الثالث (Q3)", default_plan_key),
                    (default_factory, "الإنتاج", "محمد عبد الرحمن", "توكيد الجودة", "3/2026", "الإثنين", "2026-08-24", "", "", "مخطط", "", 2026, "الربع الثالث (Q3)", default_plan_key),
                    (default_factory, "التخطيط", "محمود عبيد", "توكيد الجودة", "2/2026", "الأحد", "2026-08-23", "", "", "مخطط", "", 2026, "الربع الثالث (Q3)", default_plan_key),
                    (default_factory, "المبيعات", "محمود عبيد", "توكيد الجودة", "2/2026", "الإثنين", "2026-08-24", "", "", "مخطط", "", 2026, "الربع الثالث (Q3)", default_plan_key),
                    (default_factory, "نظم المعلومات", "محمد عبد الرحمن", "توكيد الجودة", "2/2026", "الثلاثاء", "2026-09-22", "", "", "مخطط", "", 2026, "الربع الثالث (Q3)", default_plan_key),
                    (default_factory, "ممثل الإدارة", "إسماعيل عنتر", "الأمن والسلامة والصحة المهنية والبيئة", "2/2026", "الإثنين", "2026-07-20", "", "", "مخطط", "", 2026, "الربع الثالث (Q3)", default_plan_key),
                    (default_factory, "فريق تحليل الخطر وتقييم الخطورة", "محمد عبد الرحمن", "توكيد الجودة", "2/2026", "الثلاثاء", "2026-07-21", "", "", "مخطط", "", 2026, "الربع الثالث (Q3)", default_plan_key),
                    (default_factory, "توكيد الجودة", "إسماعيل عنتر", "الأمن والسلامة والصحة المهنية والبيئة", "3/2026", "الإثنين", "2026-09-21", "", "", "مخطط", "", 2026, "الربع الثالث (Q3)", default_plan_key),
                ]
                cur.executemany("""
                    INSERT INTO audit_schedule (
                        factory, department, auditor_name, auditor_dept, audit_number,
                        planned_day, planned_date, actual_day, actual_date, status, unique_key,
                        plan_year, plan_quarter, plan_key
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, initial_schedule)

            conn.commit()
        finally:
            conn.close()

        try:
            create_daily_backup()
        except Exception:
            pass

        _TABLES_INITIALIZED = True
        _INITIALIZED_DB_PATH = db_file


def _extract_question_base(nc_desc: str) -> str:
    """استخراج نص البند الأساسي قبل فاصل الدلائل لاستخدامه كمفتاح مطابقة مستقر."""
    base = str(nc_desc or "").split(" — الدلائل:")[0]
    return " ".join(base.split()).strip()


def _build_capa_item_key(clause_ref: str, nc_desc: str, explicit_key: str = "") -> str:
    """بناء مفتاح مستقر لبند عدم المطابقة لمنع فقدان سجل CAPA عند تغيير رقم الإجراء."""
    if explicit_key and explicit_key.strip():
        return explicit_key.strip()
    c_norm = " ".join(str(clause_ref or "").split()).strip()
    q_norm = _extract_question_base(nc_desc)
    return f"{c_norm}|{q_norm}"


def sync_capa_from_checklist(
    conn,
    unique_key: str,
    factory: str,
    department: str,
    nc_items: list,
    responsible_default: str = "",
    due_date_default: str = "",
):
    """مزامنة بنود عدم المطابقة مع capa_actions باستخدام مفتاح مستقر ومطابقة احتياطية قبل الحذف."""
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cols_capa = {r[1] for r in conn.execute("PRAGMA table_info(capa_actions)").fetchall()}
    has_item_key_col = "item_key" in cols_capa

    existing_rows = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM capa_actions WHERE unique_key = ? ORDER BY id ASC",
            (unique_key,),
        ).fetchall()
    ]

    normalized_items = []
    for idx, item in enumerate(nc_items, start=1):
        raw_act = (item.get("action_number") or "").strip()
        act_num = raw_act or f"CAPA-{unique_key}-{idx}"
        clause_ref = (item.get("clause_ref") or "").strip()
        nc_desc = (item.get("nc_description") or "").strip()
        q_base = _extract_question_base(nc_desc)
        item_key = _build_capa_item_key(clause_ref, nc_desc, item.get("item_key") or "")
        normalized_items.append({
            "idx": idx,
            "raw_act": raw_act,
            "act_num": act_num,
            "clause_ref": clause_ref,
            "nc_desc": nc_desc,
            "q_base": q_base,
            "item_key": item_key,
        })

    used_row_ids = set()
    matched_row_for_item = {}

    def _run_match_pass(match_fn):
        for i, it in enumerate(normalized_items):
            if i in matched_row_for_item:
                continue
            for r in existing_rows:
                if r["id"] in used_row_ids:
                    continue
                if match_fn(it, r):
                    matched_row_for_item[i] = r
                    used_row_ids.add(r["id"])
                    break

    # 1. مطابقة دقيقة برقم الإجراء المدخل من المستخدم
    _run_match_pass(
        lambda it, r: bool(it["raw_act"]) and (r.get("action_number") or "").strip() == it["raw_act"]
    )
    # 2. مطابقة بالمفتاح المستقر (item_key) المخزن مسبقاً
    if has_item_key_col:
        _run_match_pass(
            lambda it, r: it["item_key"] != "|" and (r.get("item_key") or "").strip() == it["item_key"]
        )
    # 3. مطابقة احتياطية كاملة على (كود الوثيقة + الوصف الكامل)
    _run_match_pass(
        lambda it, r: (r.get("clause_ref") or "").strip() == it["clause_ref"]
        and (r.get("nc_description") or "").strip() == it["nc_desc"]
    )
    # 4. مطابقة احتياطية على (كود الوثيقة + نص البند الأساسي قبل الدلائل)
    _run_match_pass(
        lambda it, r: bool(it["q_base"])
        and (r.get("clause_ref") or "").strip() == it["clause_ref"]
        and _extract_question_base(r.get("nc_description") or "") == it["q_base"]
    )
    # 5. مطابقة احتياطية أخيرة برقم الإجراء التلقائي السابق أو نص البند الأساسي
    _run_match_pass(
        lambda it, r: (r.get("action_number") or "").strip() == f"CAPA-{unique_key}-{it['idx']}"
    )
    _run_match_pass(
        lambda it, r: bool(it["q_base"]) and _extract_question_base(r.get("nc_description") or "") == it["q_base"]
    )

    for i, it in enumerate(normalized_items):
        matched = matched_row_for_item.get(i)
        if matched:
            if has_item_key_col:
                conn.execute("""
                    UPDATE capa_actions
                    SET action_number = ?, factory = ?, department = ?, clause_ref = ?,
                        nc_description = ?, item_key = ?, updated_at = ?
                    WHERE id = ?
                """, (
                    it["act_num"], factory, department, it["clause_ref"],
                    it["nc_desc"], it["item_key"], now_str, matched["id"]
                ))
            else:
                conn.execute("""
                    UPDATE capa_actions
                    SET action_number = ?, factory = ?, department = ?, clause_ref = ?,
                        nc_description = ?, updated_at = ?
                    WHERE id = ?
                """, (
                    it["act_num"], factory, department, it["clause_ref"],
                    it["nc_desc"], now_str, matched["id"]
                ))
        else:
            if has_item_key_col:
                conn.execute("""
                    INSERT INTO capa_actions (
                        action_number, unique_key, factory, department, clause_ref,
                        nc_description, item_key, responsible_person, due_date, capa_status,
                        voe_status, evidence_paths_json, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'مفتوح', 'لم يتم التحقق', '[]', ?)
                """, (
                    it["act_num"], unique_key, factory, department, it["clause_ref"],
                    it["nc_desc"], it["item_key"], responsible_default, due_date_default, now_str
                ))
            else:
                conn.execute("""
                    INSERT INTO capa_actions (
                        action_number, unique_key, factory, department, clause_ref,
                        nc_description, responsible_person, due_date, capa_status,
                        voe_status, evidence_paths_json, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'مفتوح', 'لم يتم التحقق', '[]', ?)
                """, (
                    it["act_num"], unique_key, factory, department, it["clause_ref"],
                    it["nc_desc"], responsible_default, due_date_default, now_str
                ))

    for r in existing_rows:
        if r["id"] not in used_row_ids:
            conn.execute("DELETE FROM capa_actions WHERE id = ?", (r["id"],))


def compress_and_save_evidence(unique_key: str, capa_id: int, uploaded_file) -> str:
    safe_uk = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in str(unique_key))
    target_dir = os.path.join(EVIDENCE_DIR, safe_uk)
    os.makedirs(target_dir, exist_ok=True)

    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    rand_hex = secrets.token_hex(4)
    raw_bytes = uploaded_file.getvalue()

    if HAS_PIL:
        try:
            img = Image.open(io.BytesIO(raw_bytes))
            if img.mode in ("RGBA", "P"):
                img = img.convert("RGB")
            max_dim = 1280
            if max(img.size) > max_dim:
                img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
            filename = f"capa_{capa_id}_{ts}_{rand_hex}.jpg"
            full_path = os.path.join(target_dir, filename)
            img.save(full_path, format="JPEG", quality=78, optimize=True)
            return os.path.join("evidence", safe_uk, filename)
        except Exception:
            pass

    ext = os.path.splitext(uploaded_file.name)[1].lower() or ".bin"
    filename = f"capa_{capa_id}_{ts}_{rand_hex}{ext}"
    full_path = os.path.join(target_dir, filename)
    with open(full_path, "wb") as f:
        f.write(raw_bytes)
    return os.path.join("evidence", safe_uk, filename)


ALLOWED_AUDITOR_DOC_EXTS = {".pdf", ".png", ".jpg", ".jpeg", ".webp"}


def save_auditor_document(auditor_id: int, uploaded_file, doc_prefix: str = "cert") -> str:
    """حفظ البطاقة الشخصية أو الشهادة داخل مجلد auditor_docs محلياً بصيغة آمنة."""
    ext = os.path.splitext(str(getattr(uploaded_file, "name", "") or ""))[1].lower()
    if ext not in ALLOWED_AUDITOR_DOC_EXTS:
        raise ValueError(f"❌ امتداد الملف غير مدعوم ({ext}). المسموح: PDF, PNG, JPG, JPEG, WEBP.")

    safe_prefix = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in str(doc_prefix or "cert")) or "cert"
    aud_folder = f"aud_{int(auditor_id)}"
    target_dir = os.path.join(AUDITOR_DOCS_DIR, aud_folder)
    os.makedirs(target_dir, exist_ok=True)

    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    rand_hex = secrets.token_hex(4)
    raw_bytes = uploaded_file.getvalue()

    if ext != ".pdf" and HAS_PIL:
        try:
            img = Image.open(io.BytesIO(raw_bytes))
            if img.mode in ("RGBA", "P"):
                img = img.convert("RGB")
            max_dim = 1800
            if max(img.size) > max_dim:
                img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
            filename = f"{safe_prefix}_{ts}_{rand_hex}.jpg"
            full_path = os.path.join(target_dir, filename)
            img.save(full_path, format="JPEG", quality=85, optimize=True)
            return os.path.join("auditor_docs", aud_folder, filename)
        except Exception:
            pass

    filename = f"{safe_prefix}_{ts}_{rand_hex}{ext}"
    full_path = os.path.join(target_dir, filename)
    with open(full_path, "wb") as f:
        f.write(raw_bytes)
    return os.path.join("auditor_docs", aud_folder, filename)


def resolve_safe_auditor_doc_path(rel_path: str) -> str | None:
    """التحقق من وجود مستند المراجع فعلياً على القرص وداخل مجلد auditor_docs."""
    clean_rel = str(rel_path or "").strip()
    if not clean_rel:
        return None
    docs_real = os.path.realpath(AUDITOR_DOCS_DIR)
    base_real = os.path.realpath(BASE_DIR)
    cand = os.path.realpath(os.path.join(base_real, clean_rel.lstrip("/\\")))
    try:
        if os.path.commonpath([docs_real, cand]) != docs_real:
            return None
    except ValueError:
        return None
    if os.path.isfile(cand):
        return cand
    return None