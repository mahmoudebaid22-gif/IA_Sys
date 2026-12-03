import os
import sys
import shutil
import sqlite3
import hashlib
import hmac
from datetime import datetime

PBKDF2_ITERATIONS = 120_000


def hash_pin_pbkdf2(pin: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", str(pin).strip().encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${dk.hex()}"


def verify_pin_pbkdf2(pin: str, stored: str) -> bool:
    if not stored or not stored.startswith("pbkdf2_sha256$"):
        return False
    try:
        _, iters_s, salt_hex, hash_hex = stored.split("$", 3)
        dk = hashlib.pbkdf2_hmac("sha256", str(pin).strip().encode("utf-8"), bytes.fromhex(salt_hex), int(iters_s))
        return hmac.compare_digest(dk.hex(), hash_hex)
    except Exception:
        return False


def _is_hex_hash(val: str) -> bool:
    if not val:
        return False
    s = val.strip().lower()
    if len(s) in (32, 64) and all(c in "0123456789abcdef" for c in s):
        return True
    return False


def check_environment():
    print("=" * 65)
    print("1) فحص بيئة التشغيل (WinPython / Python / SQLite / Streamlit)")
    print("=" * 65)
    print(f"Python Version   : {sys.version.split()[0]} ({sys.executable})")
    print(f"SQLite Version   : {sqlite3.sqlite_version}")
    try:
        import streamlit as st
        print(f"Streamlit Version: {st.__version__}")
    except Exception as ex:
        print(f"Streamlit Version: تعذر القراءة ({ex})")

    try:
        import pandas as pd
        print(f"Pandas Version   : {pd.__version__}")
    except Exception as ex:
        print(f"Pandas Version   : تعذر القراءة ({ex})")


def create_full_backup(base_dir: str, db_path: str) -> str:
    print("\n" + "=" * 65)
    print("2) إنشاء نسخة احتياطية كاملة (قاعدة البيانات + الملفات الأصلية)")
    print("=" * 65)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_root = os.path.join(base_dir, "backups", f"pre_sprint1_{ts}")
    code_backup_dir = os.path.join(backup_root, "code_backup")
    os.makedirs(code_backup_dir, exist_ok=True)

    db_backup_path = os.path.join(backup_root, "factory_audit.db")
    src_conn = sqlite3.connect(db_path)
    dst_conn = sqlite3.connect(db_backup_path)
    src_conn.backup(dst_conn)
    dst_conn.close()
    src_conn.close()

    chk_conn = sqlite3.connect(db_backup_path)
    integrity = chk_conn.execute("PRAGMA integrity_check").fetchone()[0]
    chk_conn.close()
    if integrity != "ok":
        raise RuntimeError(f"فشل فحص سلامة النسخة الاحتياطية: {integrity}")
    print(f"✅ تم نسخ قاعدة البيانات والتحقق منها (integrity_check={integrity}):\n   {db_backup_path}")

    files_copied = 0
    for item in os.listdir(base_dir):
        full_src = os.path.join(base_dir, item)
        if os.path.isfile(full_src) and item.endswith((".py", ".bat", ".md", ".txt", ".toml")):
            shutil.copy2(full_src, os.path.join(code_backup_dir, item))
            files_copied += 1
    tabs_src = os.path.join(base_dir, "tabs")
    if os.path.isdir(tabs_src):
        shutil.copytree(tabs_src, os.path.join(code_backup_dir, "tabs"), dirs_exist_ok=True)
        files_copied += len([f for f in os.listdir(tabs_src) if f.endswith(".py")])

    print(f"✅ تم نسخ عدد ({files_copied}) ملف كود أصلي إلى:\n   {code_backup_dir}")
    return backup_root


def migrate_safely(db_path: str):
    print("\n" + "=" * 65)
    print("3) ترقية قاعدة البيانات بأمان (بدون حذف أي بيانات أو أعمدة قديمة)")
    print("=" * 65)
    conn = sqlite3.connect(db_path, timeout=15.0)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    cur.execute("PRAGMA journal_mode=WAL;")
    cur.execute("PRAGMA synchronous=NORMAL;")
    cur.execute("PRAGMA busy_timeout=5000;")

    existing_tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    if "users_sign" in existing_tables:
        cols_users = {r[1] for r in cur.execute("PRAGMA table_info(users_sign)").fetchall()}
        if "pin_pbkdf2" not in cols_users:
            cur.execute("ALTER TABLE users_sign ADD COLUMN pin_pbkdf2 TEXT")
        if "failed_attempts" not in cols_users:
            cur.execute("ALTER TABLE users_sign ADD COLUMN failed_attempts INTEGER DEFAULT 0")
        if "locked_until" not in cols_users:
            cur.execute("ALTER TABLE users_sign ADD COLUMN locked_until TEXT")
        if "pin_migrated_at" not in cols_users:
            cur.execute("ALTER TABLE users_sign ADD COLUMN pin_migrated_at TEXT")
        conn.commit()

        users = cur.execute("SELECT * FROM users_sign").fetchall()
        migrated_now = 0
        already_migrated = 0
        deferred_auto_upgrade = 0
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        for u in users:
            uid = u["id"]
            uname = u["full_name"]
            existing_pbkdf2 = str(u["pin_pbkdf2"] or "").strip() if "pin_pbkdf2" in u.keys() else ""
            raw_backup = str(u["raw_pin_backup"] or "").strip() if "raw_pin_backup" in u.keys() else ""
            old_pin_hash = str(u["pin_hash"] or "").strip() if "pin_hash" in u.keys() else ""

            if existing_pbkdf2.startswith("pbkdf2_sha256$"):
                if raw_backup and not verify_pin_pbkdf2(raw_backup, existing_pbkdf2):
                    raise RuntimeError(f"فشل مطابقة PIN المشفر للمستخدم {uname} (id={uid})")
                already_migrated += 1
                continue

            plaintext_source = ""
            if raw_backup:
                plaintext_source = raw_backup
            elif old_pin_hash and not _is_hex_hash(old_pin_hash):
                plaintext_source = old_pin_hash

            if plaintext_source:
                new_hash = hash_pin_pbkdf2(plaintext_source)
                if not verify_pin_pbkdf2(plaintext_source, new_hash):
                    raise RuntimeError(f"فشل اختبار التشفير للمستخدم {uname}")
                cur.execute("""
                    UPDATE users_sign
                    SET pin_pbkdf2 = ?, failed_attempts = COALESCE(failed_attempts, 0), pin_migrated_at = ?
                    WHERE id = ?
                """, (new_hash, now_str, uid))
                migrated_now += 1
                print(f"   🔐 تم تشفير والتحقق من PIN المستخدم: {uname} (ID={uid})")
            else:
                deferred_auto_upgrade += 1
                print(f"   ℹ️ المستخدم {uname} (ID={uid}) يملك Hash قديم فقط — سيتم ترقيته تلقائياً عند أول توقيع ناجح بالـ PIN الحالي.")

        conn.commit()
        print(f"\n📊 ملخص ترحيل المستخدمين (الإجمالي: {len(users)}):")
        print(f"   • تم تشفيرهم والتحقق منهم الآن : {migrated_now}")
        print(f"   • مشفرون مسبقاً               : {already_migrated}")
        print(f"   • ترقية تلقائية عند أول دخول   : {deferred_auto_upgrade}")
        print("   • الأعمدة القديمة (raw_pin_backup / pin_hash): محفوظة بالكامل دون حذف.")

    index_stmts = [
        ("audit_schedule", "CREATE INDEX IF NOT EXISTS idx_sched_plan_key ON audit_schedule(plan_key)"),
        ("audit_schedule", "CREATE INDEX IF NOT EXISTS idx_sched_uk ON audit_schedule(unique_key)"),
        ("audit_archive", "CREATE INDEX IF NOT EXISTS idx_arch_uk ON audit_archive(unique_key)"),
        ("audit_archive", "CREATE INDEX IF NOT EXISTS idx_arch_dept ON audit_archive(department)"),
        ("audit_signatures", "CREATE INDEX IF NOT EXISTS idx_sigs_uk ON audit_signatures(unique_key)"),
    ]
    for tbl, stmt in index_stmts:
        if tbl in existing_tables:
            cur.execute(stmt)
    conn.commit()
    conn.close()
    print("✅ تم إنشاء الفهارس (Indexes) وتفعيل وضع WAL بنجاح.")


def main():
    base_dir = os.path.dirname(os.path.abspath(__file__))
    db_path = os.path.join(base_dir, "factory_audit.db")
    if not os.path.exists(db_path):
        print(f"❌ قاعدة البيانات غير موجودة في: {db_path}")
        sys.exit(1)

    check_environment()
    backup_dir = create_full_backup(base_dir, db_path)
    migrate_safely(db_path)

    print("\n" + "=" * 65)
    print("🎉 اكتملت خطوة النسخ الاحتياطي والترحيل الآمن لـ Sprint 1 بنجاح!")
    print(f"📁 مسار النسخة الاحتياطية: {backup_dir}")
    print("=" * 65)


if __name__ == "__main__":
    main()