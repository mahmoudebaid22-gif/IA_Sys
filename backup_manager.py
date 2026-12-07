import os
import shutil
import sqlite3
import threading
import zipfile
from datetime import datetime
from database import BASE_DIR, EVIDENCE_DIR, AUDITOR_DOCS_DIR, clear_db_cache, create_point_in_time_snapshot, get_db_path
from logger_setup import sys_logger

LOCAL_BACKUP_DIR = os.path.join(BASE_DIR, "backups", "full_archives")
_BACKUP_LOCK = threading.Lock()


def get_backup_config(conn) -> dict:
    """قراءة إعدادات النسخ الاحتياطي من جدول app_config."""
    cfg = {
        "backup_network_dir": "",
        "backup_retention": "30",
        "auto_daily_backup": "1",
    }
    try:
        rows = conn.execute(
            "SELECT cfg_key, cfg_value FROM app_config WHERE cfg_key IN ('backup_network_dir', 'backup_retention', 'auto_daily_backup')"
        ).fetchall()
        for r in rows:
            cfg[r["cfg_key"]] = str(r["cfg_value"] or "")
    except Exception:
        pass
    return cfg


def _apply_retention_policy(target_dir: str, max_keep: int = 30):
    """حذف النسخ الاحتياطية الأقدم والاحتفاظ بآخر max_keep نسخة فقط."""
    if not os.path.isdir(target_dir):
        return
    try:
        zip_files = sorted(
            [f for f in os.listdir(target_dir) if f.startswith("QMS_Backup_") and f.endswith(".zip")]
        )
        while len(zip_files) > max_keep:
            oldest = zip_files.pop(0)
            os.remove(os.path.join(target_dir, oldest))
    except Exception as e:
        sys_logger.warning(f"Backup retention cleanup warning in {target_dir}: {e}")


def create_full_zip_backup(conn=None, is_auto_daily: bool = False) -> dict:
    """
    إنشاء نسخة احتياطية كاملة (قاعدة البيانات SQLite بأسلوب Online Backup + مجلد صور الأدلة evidence)
    داخل ملف ZIP مؤرخ، وحفظه محلياً وعلى مسار الشبكة إن وجد.
    """
    if is_auto_daily:
        acquired = _BACKUP_LOCK.acquire(blocking=False)
        if not acquired:
            return {"status": "skipped", "message": "عملية النسخ الاحتياطي التلقائي قيد التنفيذ حالياً."}
    else:
        _BACKUP_LOCK.acquire()

    try:
        return _create_full_zip_backup_impl(conn=conn, is_auto_daily=is_auto_daily)
    finally:
        _BACKUP_LOCK.release()


def _create_full_zip_backup_impl(conn=None, is_auto_daily: bool = False) -> dict:
    os.makedirs(LOCAL_BACKUP_DIR, exist_ok=True)
    now = datetime.now()

    if is_auto_daily:
        today_prefix = f"QMS_Backup_{now.strftime('%Y-%m-%d')}_AUTO"
        existing_today = [f for f in os.listdir(LOCAL_BACKUP_DIR) if f.startswith(today_prefix) and f.endswith(".zip")]
        if existing_today:
            return {"status": "skipped", "message": "النسخة اليومية التلقائية موجودة بالفعل.", "file": existing_today[0]}
        zip_filename = f"{today_prefix}_{now.strftime('%H%M')}.zip"
    else:
        zip_filename = f"QMS_Backup_{now.strftime('%Y-%m-%d_%H%M%S')}_MANUAL.zip"

    temp_db_path = os.path.join(LOCAL_BACKUP_DIR, f"temp_{now.strftime('%Y%m%d%H%M%S%f')}.db")
    final_zip_path = os.path.join(LOCAL_BACKUP_DIR, zip_filename)

    try:
        # 1. نسخ قاعدة البيانات بأمان أثناء التشغيل (WAL Safe)
        src_conn = sqlite3.connect(get_db_path(), timeout=20.0)
        dst_conn = sqlite3.connect(temp_db_path)
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
            src_conn.close()

        # 2. ضغط قاعدة البيانات + مجلدات المرفقات (evidence و auditor_docs) داخل ملف ZIP
        with zipfile.ZipFile(final_zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(temp_db_path, arcname="factory_audit.db")
            for media_dir in (EVIDENCE_DIR, AUDITOR_DOCS_DIR):
                if os.path.isdir(media_dir):
                    for root, _, files in os.walk(media_dir):
                        for file in files:
                            full_file_path = os.path.join(root, file)
                            rel_path = os.path.relpath(full_file_path, BASE_DIR)
                            zf.write(full_file_path, arcname=rel_path)

        if os.path.exists(temp_db_path):
            os.remove(temp_db_path)

        # قراءة إعدادات التدوير ومسار الشبكة
        retention = 30
        net_dir = ""
        if conn is not None:
            b_cfg = get_backup_config(conn)
            try:
                retention = max(5, int(b_cfg.get("backup_retention") or 30))
            except ValueError:
                retention = 30
            net_dir = b_cfg.get("backup_network_dir", "").strip()

        _apply_retention_policy(LOCAL_BACKUP_DIR, max_keep=retention)

        # 3. النسخ إلى مسار الشبكة المشترك (Network Share) إن كان مفعلاً ومتاحاً
        net_copied = False
        net_msg = ""
        if net_dir:
            try:
                abs_net = os.path.abspath(net_dir) if not net_dir.startswith("\\\\") else net_dir
                os.makedirs(abs_net, exist_ok=True)
                net_zip_path = os.path.join(abs_net, zip_filename)
                shutil.copy2(final_zip_path, net_zip_path)
                _apply_retention_policy(abs_net, max_keep=retention)
                net_copied = True
            except Exception as ne:
                net_msg = f"تعذر النسخ لمسار الشبكة: {ne}"
                sys_logger.error(f"Network backup copy failed: {ne}")

        size_mb = round(os.path.getsize(final_zip_path) / (1024 * 1024), 2)
        sys_logger.info(f"Backup created successfully: {zip_filename} ({size_mb} MB) | Network={net_copied}")

        return {
            "status": "success",
            "filename": zip_filename,
            "path": final_zip_path,
            "size_mb": size_mb,
            "network_copied": net_copied,
            "network_error": net_msg,
        }

    except Exception as e:
        if os.path.exists(temp_db_path):
            try:
                os.remove(temp_db_path)
            except Exception:
                pass
        sys_logger.exception(f"Full ZIP backup failed: {e}")
        return {"status": "error", "message": str(e)}


def list_local_backups() -> list:
    """جلب قائمة بجميع ملفات النسخ الاحتياطي المحفوظة محلياً مرتبة من الأحدث للأقدم."""
    if not os.path.isdir(LOCAL_BACKUP_DIR):
        return []
    items = []
    for fname in os.listdir(LOCAL_BACKUP_DIR):
        if fname.startswith("QMS_Backup_") and fname.endswith(".zip"):
            fpath = os.path.join(LOCAL_BACKUP_DIR, fname)
            stat = os.stat(fpath)
            items.append({
                "filename": fname,
                "path": fpath,
                "size_mb": round(stat.st_size / (1024 * 1024), 2),
                "created_at": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                "type": "تلقائي يومي" if "_AUTO_" in fname else "يدوي فوري",
            })
    items.sort(key=lambda x: x["created_at"], reverse=True)
    return items


def restore_full_zip_backup(zip_bytes: bytes) -> tuple[bool, str]:
    """استعادة نسخة احتياطية كاملة (ZIP) بأمان مع التحقق من المسارات ولقطة أمان مسبقة."""
    import io
    import tempfile

    if not zip_bytes:
        return False, "❌ ملف النسخة الاحتياطية فارغ."

    tmp_dir = tempfile.mkdtemp(prefix="qms_zip_restore_")
    try:
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            names = zf.namelist()
            if "factory_audit.db" not in names:
                return False, "❌ ملف الـ ZIP لا يحتوي على قاعدة البيانات (factory_audit.db)."

            create_point_in_time_snapshot(label="before_zip_restore")

            # استخراج قاعدة البيانات والتحقق من سلامتها عبر SQLite integrity_check
            db_tmp = os.path.join(tmp_dir, "factory_audit.db")
            with open(db_tmp, "wb") as out_db:
                out_db.write(zf.read("factory_audit.db"))

            chk_conn = sqlite3.connect(db_tmp, timeout=10.0)
            try:
                chk_res = chk_conn.execute("PRAGMA integrity_check").fetchone()
                if not chk_res or str(chk_res[0]).lower() != "ok":
                    return False, "❌ قاعدة البيانات داخل النسخة الاحتياطية تالفة."
            finally:
                chk_conn.close()

            # استخراج المرفقات داخل evidence و auditor_docs مع منع Path Traversal
            base_real = os.path.realpath(BASE_DIR)
            for member in names:
                norm_m = member.replace("\\", "/").lstrip("/")
                if norm_m.endswith("/") or not norm_m:
                    continue
                if not (norm_m.startswith("evidence/") or norm_m.startswith("auditor_docs/")):
                    continue
                target_path = os.path.realpath(os.path.join(base_real, norm_m))
                if os.path.commonpath([base_real, target_path]) != base_real:
                    continue
                os.makedirs(os.path.dirname(target_path), exist_ok=True)
                with open(target_path, "wb") as mf:
                    mf.write(zf.read(member))

            src_conn = sqlite3.connect(db_tmp, timeout=15.0)
            dst_conn = sqlite3.connect(get_db_path(), timeout=15.0)
            try:
                src_conn.backup(dst_conn)
            finally:
                dst_conn.close()
                src_conn.close()

            clear_db_cache()
            return True, "✅ تم استعادة النسخة الاحتياطية الكاملة (قاعدة البيانات + المرفقات) بنجاح."
    except Exception as ex:
        sys_logger.exception(f"ZIP restore failed: {ex}")
        return False, f"❌ تعذر استعادة النسخة الاحتياطية: {ex}"
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)