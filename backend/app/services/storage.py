import hashlib
import os
import re
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass

MAX_UPLOAD_BYTES = 15 * 1024 * 1024  # 15 MB
DEFAULT_MAX_FILES_PER_ENTITY = 20

ALLOWED_EXTENSIONS: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".pdf": "application/pdf",
}


def sanitize_filename(filename: str) -> str:
    """Strip path traversal components, control chars, and header-breaking quotes."""
    raw = str(filename or "upload").replace("\\", "/")
    base = raw.rsplit("/", 1)[-1].strip()
    cleaned = re.sub(r'[\x00-\x1f\x7f"<>:|?*\\]+', "_", base).strip(" .")
    if not cleaned:
        return "upload"
    return cleaned[:255]


def get_max_files_per_entity() -> int:
    try:
        val = int(os.environ.get("MAX_FILES_PER_ENTITY", str(DEFAULT_MAX_FILES_PER_ENTITY)))
        return max(1, val)
    except ValueError:
        return DEFAULT_MAX_FILES_PER_ENTITY


def validate_file_content(filename: str, data: bytes) -> tuple[str, str]:
    """Validate extension, size, and magic bytes (never trust extension alone)."""
    if not data:
        raise ValueError("Empty file is not allowed.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError("File exceeds maximum allowed size (15 MB).")

    ext = os.path.splitext(str(filename or "").strip())[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError(f"Unsupported file extension: {ext or '(none)'}")

    expected_mime = ALLOWED_EXTENSIONS[ext]

    # Magic-byte verification
    if expected_mime == "image/png" and not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("File content does not match PNG signature.")
    if expected_mime == "image/jpeg" and not data.startswith(b"\xff\xd8\xff"):
        raise ValueError("File content does not match JPEG signature.")
    if expected_mime == "image/webp" and not (data[:4] == b"RIFF" and data[8:12] == b"WEBP"):
        raise ValueError("File content does not match WEBP signature.")
    if expected_mime == "application/pdf" and not data.startswith(b"%PDF-"):
        raise ValueError("File content does not match PDF signature.")

    return ext, expected_mime


@dataclass(frozen=True)
class StoredObjectInfo:
    object_key: str
    content_type: str
    size_bytes: int
    sha256_checksum: str


class StorageAdapter(ABC):
    """Storage interface decoupled from underlying medium (Local FS now, S3/Garage/MinIO later)."""

    @abstractmethod
    def put_bytes(self, *, organization_id: int, filename: str, data: bytes) -> StoredObjectInfo:
        raise NotImplementedError

    @abstractmethod
    def get_bytes(self, object_key: str) -> bytes:
        raise NotImplementedError


class LocalFilesystemStorage(StorageAdapter):
    """100% free local disk storage with random UUID keys and strict path-traversal protection."""

    def __init__(self, root_dir: str | None = None):
        default_root = os.environ.get("STORAGE_LOCAL_DIR", os.path.join(os.getcwd(), "storage_objects"))
        self.root_dir = os.path.realpath(root_dir or default_root)
        os.makedirs(self.root_dir, exist_ok=True)

    def _safe_path(self, object_key: str) -> str:
        norm = str(object_key or "").replace("\\", "/").lstrip("/")
        if not norm or ".." in norm.split("/"):
            raise ValueError("Invalid object key.")
        target = os.path.realpath(os.path.join(self.root_dir, norm))
        if os.path.commonpath([self.root_dir, target]) != self.root_dir:
            raise ValueError("Path traversal detected.")
        return target

    def put_bytes(self, *, organization_id: int, filename: str, data: bytes) -> StoredObjectInfo:
        ext, content_type = validate_file_content(filename, data)
        checksum = hashlib.sha256(data).hexdigest()
        object_key = f"org_{int(organization_id)}/{uuid.uuid4().hex}{ext}"
        target = self._safe_path(object_key)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as f:
            f.write(data)
        return StoredObjectInfo(
            object_key=object_key,
            content_type=content_type,
            size_bytes=len(data),
            sha256_checksum=checksum,
        )

    def get_bytes(self, object_key: str) -> bytes:
        target = self._safe_path(object_key)
        if not os.path.isfile(target):
            raise FileNotFoundError("Stored object not found.")
        with open(target, "rb") as f:
            return f.read()


_default_storage: StorageAdapter | None = None


def get_storage_adapter() -> StorageAdapter:
    global _default_storage
    if _default_storage is None:
        _default_storage = LocalFilesystemStorage()
    return _default_storage
