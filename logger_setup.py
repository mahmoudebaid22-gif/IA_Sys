import os
import logging
from logging.handlers import RotatingFileHandler

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
_ENV_BASE = str(os.environ.get("AUDIT_APP_DIR") or "").strip()
BASE_DIR = _ENV_BASE if (_ENV_BASE and os.path.isdir(_ENV_BASE)) else _SCRIPT_DIR
LOGS_DIR = os.path.join(BASE_DIR, "logs")
LOG_FILE_PATH = os.path.join(LOGS_DIR, "system.log")


def setup_system_logger() -> logging.Logger:
    """تهيئة نظام تسجيل دوّار (RotatingFileHandler) في logs/system.log"""
    os.makedirs(LOGS_DIR, exist_ok=True)
    logger = logging.getLogger("FactoryAuditSystem")

    if not logger.handlers:
        logger.setLevel(logging.INFO)
        formatter = logging.Formatter(
            fmt="%(asctime)s | %(levelname)-8s | %(module)s:%(lineno)d | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S"
        )

        # ملف دوّار: 5MB لكل ملف مع الاحتفاظ بآخر 5 ملفات
        file_handler = RotatingFileHandler(
            LOG_FILE_PATH,
            maxBytes=5 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8"
        )
        file_handler.setFormatter(formatter)
        file_handler.setLevel(logging.INFO)
        logger.addHandler(file_handler)

    return logger


sys_logger = setup_system_logger()