import os
import io
import json
import hashlib
import secrets
import sqlite3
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
DEFAULT_NETWORK_PATH = r"\\10.5.5.5\qa$\QA Master (First Paper)\HARA, IA and ETI Team Records\2026\HARA, IA and ETI Teams Qualifications\\"

_INIT_LOCK = threading.Lock()
_TABLES_INITIALIZED = False


def get_conn():
    if not os.path.exists(DB_PATH):
        st.error(f"⚠️ قاعدة البيانات غير موجودة في المسار: {DB_PATH}")
        st.stop()
    conn = sqlite3.connect(DB_PATH, timeout=15.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def clear_db_cache():
    """مسح جميع الاستعلامات المخبأة عند حدوث أي عملية إضافة أو تعديل أو توقيع."""
    try:
        st.cache_data.clear()
    except Exception:
        pass


@st.cache_data(ttl=60, show_spinner=False)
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


@st.cache_data(ttl=60, show_spinner=False)
def cached_query_rows(query: str, params: tuple = (), db_mtime: float = 0.0) -> list:
    """تنفيذ استعلامات القراءة الثقيلة مع تخزين مؤقت لمدة 60 ثانية."""
    conn = get_conn()
    try:
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_db_mtime() -> float:
    """إرجاع أحدث وقت تعديل بين ملف قاعدة البيانات وملف -wal لضمان تحديث الكاش تلقائياً."""
    mtimes = []
    for path in (DB_PATH, f"{DB_PATH}-wal"):
        try:
            if os.path.exists(path):
                mtimes.append(os.path.getmtime(path))
        except Exception:
            pass
    return max(mtimes) if mtimes else 0.0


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
    if not os.path.exists(DB_PATH):
        return None
    daily_dir = os.path.join(BASE_DIR, "backups", "daily")
    os.makedirs(daily_dir, exist_ok=True)
    today_tag = datetime.now().strftime("%Y%m%d")
    backup_file = os.path.join(daily_dir, f"factory_audit_{today_tag}.db")
    if os.path.exists(backup_file):
        return backup_file

    tmp_file = backup_file + ".tmp"
    src_conn = sqlite3.connect(DB_PATH, timeout=15.0)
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


def ensure_tables(force: bool = False):
    """تهيئة الجداول والفهارس المساعدة مرة واحدة لكل تشغيل بدون المساس بأي بيانات أو أعمدة قائمة."""
    global _TABLES_INITIALIZED
    if _TABLES_INITIALIZED and not force:
        return

    with _INIT_LOCK:
        if _TABLES_INITIALIZED and not force:
            return

        if not os.path.exists(DB_PATH):
            st.error(f"⚠️ قاعدة البيانات غير موجودة في المسار: {DB_PATH}")
            st.stop()

        conn = sqlite3.connect(DB_PATH, timeout=15.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA busy_timeout=5000;")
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
                    docs_snapshot_json TEXT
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
            }
            for col_name, col_def in user_migrations.items():
                if col_name not in cols_users:
                    cur.execute(f"ALTER TABLE users_sign ADD COLUMN {col_name} {col_def}")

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

            # إنشاء حساب مدير نظام افتراضي (admin / admin123) إن لم يوجد أي حساب admin نشط (بدون كتابة pin_hash غير مملح)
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
                if "pin_hash" in cols_users_latest:
                    cur.execute("""
                        INSERT INTO users_sign (
                            full_name, username, role, department, factory, is_active, pin_hash, pin_pbkdf2, pin_migrated_at
                        ) VALUES ('مدير النظام', ?, 'admin', 'نظم المعلومات والجودة', 'الكل', 1, '', ?, ?)
                    """, (admin_uname, default_admin_pbkdf2, now_ts))
                else:
                    cur.execute("""
                        INSERT INTO users_sign (
                            full_name, username, role, department, factory, is_active, pin_pbkdf2, pin_migrated_at
                        ) VALUES ('مدير النظام', ?, 'admin', 'نظم المعلومات والجودة', 'الكل', 1, ?, ?)
                    """, (admin_uname, default_admin_pbkdf2, now_ts))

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
            if count_sched == 0:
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