import hashlib

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.api.deps import (
    AuthenticatedUser,
    assert_in_scope,
    get_db,
    record_audit_event,
    require_permission,
    user_in_scope,
)
from backend.app.models.entities import Audit, CapaAction, StoredFile
from backend.app.schemas.common import StoredFileOut
from backend.app.services.audit_workflow import assert_audit_mutable
from backend.app.services.storage import (
    MAX_UPLOAD_BYTES,
    StorageAdapter,
    get_max_files_per_entity,
    get_storage_adapter,
    sanitize_filename,
)

ALLOWED_UPLOAD_ENTITY_TYPES: frozenset[str] = frozenset({"audit", "capa"})
UPLOAD_READ_CHUNK_BYTES = 1024 * 1024  # 1 MB

router = APIRouter(prefix="/files", tags=["files"])


@router.get("", response_model=list[StoredFileOut])
def list_files(
    entity_type: str | None = Query(default=None),
    entity_id: str | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("file.download")),
    db: Session = Depends(get_db),
):
    stmt = select(StoredFile).where(StoredFile.organization_id == current_user.organization_id).order_by(StoredFile.id.desc())
    if entity_type:
        stmt = stmt.where(StoredFile.entity_type == entity_type.strip())
    if entity_id:
        stmt = stmt.where(StoredFile.entity_id == entity_id.strip())
    rows = db.execute(stmt).scalars().all()
    return [
        f
        for f in rows
        if user_in_scope(
            current_user,
            target_org_id=f.organization_id,
            target_factory_id=f.factory_id,
            target_department_id=f.department_id,
            require_department_for_factory_dept=True,
        )
    ]


@router.post("/upload", response_model=StoredFileOut, status_code=status.HTTP_201_CREATED)
async def upload_file(
    factory_id: int = Form(...),
    department_id: int | None = Form(default=None),
    entity_type: str = Form(...),
    entity_id: str = Form(...),
    file: UploadFile = File(...),
    current_user: AuthenticatedUser = Depends(require_permission("file.upload")),
    db: Session = Depends(get_db),
    storage: StorageAdapter = Depends(get_storage_adapter),
):
    clean_entity_type = entity_type.strip().lower()
    if clean_entity_type not in ALLOWED_UPLOAD_ENTITY_TYPES:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Unsupported entity_type '{clean_entity_type}'. "
                f"Allowed: {', '.join(sorted(ALLOWED_UPLOAD_ENTITY_TYPES))}."
            ),
        )

    raw_entity_id = entity_id.strip()
    if not raw_entity_id.isdigit() or int(raw_entity_id) <= 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{clean_entity_type} not found.")
    entity_pk = int(raw_entity_id)

    if clean_entity_type == "audit":
        target = db.get(Audit, entity_pk)
    else:
        target = db.get(CapaAction, entity_pk)

    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{clean_entity_type} not found.")

    assert_in_scope(
        current_user,
        target_org_id=target.organization_id,
        target_factory_id=target.factory_id,
        target_department_id=target.department_id,
        require_department_for_factory_dept=True,
    )

    declared_dept_mismatch = (
        (department_id is None and target.department_id is not None)
        or (department_id is not None and (target.department_id is None or int(department_id) != int(target.department_id)))
    )
    if int(factory_id) != int(target.factory_id) or declared_dept_mismatch:
        raise HTTPException(
            status_code=422,
            detail="Declared factory_id/department_id does not match target entity.",
        )

    if clean_entity_type == "audit":
        assert_audit_mutable(db, target)

    clean_entity_id = str(target.id)
    existing_count = db.execute(
        select(func.count(StoredFile.id)).where(
            StoredFile.organization_id == current_user.organization_id,
            StoredFile.entity_type == clean_entity_type,
            StoredFile.entity_id == clean_entity_id,
        )
    ).scalar_one()
    max_files = get_max_files_per_entity()
    if int(existing_count) >= max_files:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Maximum attachments limit ({max_files}) reached for this record.",
        )

    safe_name = sanitize_filename(file.filename or "upload")
    chunks: list[bytes] = []
    total_bytes = 0
    while True:
        chunk = await file.read(UPLOAD_READ_CHUNK_BYTES)
        if not chunk:
            break
        total_bytes += len(chunk)
        if total_bytes > MAX_UPLOAD_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"File exceeds maximum allowed size ({MAX_UPLOAD_BYTES // (1024 * 1024)} MB).",
            )
        chunks.append(chunk)
    raw_bytes = b"".join(chunks)
    try:
        stored = storage.put_bytes(
            organization_id=current_user.organization_id,
            filename=safe_name,
            data=raw_bytes,
        )
    except ValueError as ex:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(ex))

    rec = StoredFile(
        organization_id=current_user.organization_id,
        factory_id=target.factory_id,
        department_id=target.department_id,
        entity_type=clean_entity_type,
        entity_id=clean_entity_id,
        object_key=stored.object_key,
        original_name=safe_name,
        content_type=stored.content_type,
        size_bytes=stored.size_bytes,
        sha256_checksum=stored.sha256_checksum,
        uploaded_by_user_id=current_user.id,
    )
    db.add(rec)
    db.flush()
    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="UPLOAD_FILE",
        entity_type="stored_file",
        entity_id=rec.id,
        details={"size_bytes": rec.size_bytes, "content_type": rec.content_type},
    )
    db.commit()
    db.refresh(rec)
    return rec


@router.get("/{file_id}/download")
def download_file(
    file_id: int,
    current_user: AuthenticatedUser = Depends(require_permission("file.download")),
    db: Session = Depends(get_db),
    storage: StorageAdapter = Depends(get_storage_adapter),
):
    rec = db.get(StoredFile, file_id)
    if rec is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found.")
    assert_in_scope(
        current_user,
        target_org_id=rec.organization_id,
        target_factory_id=rec.factory_id,
        target_department_id=rec.department_id,
        require_department_for_factory_dept=True,
    )

    try:
        content = storage.get_bytes(rec.object_key)
    except FileNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Stored object missing.")

    if hashlib.sha256(content).hexdigest() != rec.sha256_checksum:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Stored file checksum mismatch; integrity check failed.",
        )

    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="DOWNLOAD_FILE",
        entity_type="stored_file",
        entity_id=rec.id,
    )
    db.commit()
    safe_dl_name = sanitize_filename(rec.original_name)
    return Response(
        content=content,
        media_type=rec.content_type,
        headers={
            "Content-Disposition": f'attachment; filename="{safe_dl_name}"',
            "X-Content-Type-Options": "nosniff",
        },
    )
