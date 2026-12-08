from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.api.deps import (
    AuthenticatedUser,
    assert_in_scope,
    get_db,
    record_audit_event,
    require_permission,
    user_in_scope,
)
from backend.app.models.entities import Auditor, AuditorCertificate, Factory, StoredFile
from backend.app.schemas.common import (
    AuditorCertificateOut,
    AuditorCreate,
    AuditorOut,
    AuditorUpdate,
    CertificateAlertOut,
)
from backend.app.services.storage import (
    MAX_UPLOAD_BYTES,
    StorageAdapter,
    get_storage_adapter,
    sanitize_filename,
)

UPLOAD_READ_CHUNK_BYTES = 1024 * 1024  # 1 MB

router = APIRouter(tags=["qualifications"])

EXPIRING_SOON_DAYS = 60


def _compute_expiry(expiry_date_str: str) -> tuple[str, int | None]:
    raw = str(expiry_date_str or "").strip()[:10]
    if not raw:
        return "NO_EXPIRY", None
    try:
        exp_dt = date.fromisoformat(raw)
    except ValueError:
        return "NO_EXPIRY", None
    delta = (exp_dt - datetime.now(timezone.utc).date()).days
    if delta < 0:
        return "EXPIRED", delta
    if delta <= EXPIRING_SOON_DAYS:
        return "EXPIRING_SOON", delta
    return "VALID", delta


def _cert_to_out(c: AuditorCertificate) -> AuditorCertificateOut:
    state, days_rem = _compute_expiry(c.expiry_date)
    return AuditorCertificateOut(
        id=c.id,
        organization_id=c.organization_id,
        auditor_id=c.auditor_id,
        cert_title=c.cert_title,
        issuer=c.issuer,
        issue_date=c.issue_date,
        expiry_date=c.expiry_date,
        stored_file_id=c.stored_file_id,
        expiry_state=state,
        days_remaining=days_rem,
        created_at=c.created_at,
    )


def _auditor_visible(current_user: AuthenticatedUser, aud: Auditor) -> bool:
    if int(aud.organization_id) != int(current_user.organization_id):
        return False
    if aud.factory_id is None:
        return True
    return user_in_scope(
        current_user,
        target_org_id=aud.organization_id,
        target_factory_id=aud.factory_id,
    )


@router.get("/auditors", response_model=list[AuditorOut])
def list_auditors(
    current_user: AuthenticatedUser = Depends(require_permission("qual.view")),
    db: Session = Depends(get_db),
):
    rows = (
        db.execute(
            select(Auditor)
            .where(Auditor.organization_id == current_user.organization_id)
            .order_by(Auditor.id.asc())
        )
        .scalars()
        .all()
    )
    out: list[AuditorOut] = []
    for a in rows:
        if not _auditor_visible(current_user, a):
            continue
        out.append(
            AuditorOut(
                id=a.id,
                organization_id=a.organization_id,
                factory_id=a.factory_id,
                full_name=a.full_name,
                emp_code=a.emp_code,
                job_title=a.job_title,
                auditor_dept=a.auditor_dept,
                team_role=a.team_role,
                qualification_degree=a.qualification_degree,
                approval_date=a.approval_date,
                audit_scopes=a.audit_scopes,
                qualification_status=a.qualification_status,
                certificates_count=len(a.certificates),
                created_at=a.created_at,
            )
        )
    return out


@router.post("/auditors", response_model=AuditorOut, status_code=status.HTTP_201_CREATED)
def create_auditor(
    payload: AuditorCreate,
    current_user: AuthenticatedUser = Depends(require_permission("qual.manage")),
    db: Session = Depends(get_db),
):
    if payload.factory_id is not None:
        fac = db.get(Factory, payload.factory_id)
        if fac is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Factory not found.")
        assert_in_scope(current_user, target_org_id=fac.organization_id, target_factory_id=fac.id)

    aud = Auditor(
        organization_id=current_user.organization_id,
        factory_id=payload.factory_id,
        full_name=payload.full_name.strip(),
        emp_code=payload.emp_code.strip(),
        job_title=payload.job_title.strip(),
        auditor_dept=payload.auditor_dept.strip(),
        team_role=(payload.team_role or "عضو").strip(),
        qualification_degree=payload.qualification_degree.strip(),
        approval_date=payload.approval_date.strip(),
        audit_scopes=payload.audit_scopes.strip(),
        qualification_status=(payload.qualification_status or "مؤهل").strip(),
    )
    db.add(aud)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Auditor with this full_name already exists in this organization.",
        )

    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="CREATE_AUDITOR",
        entity_type="auditor",
        entity_id=aud.id,
        details={"full_name": aud.full_name, "qualification_status": aud.qualification_status},
    )
    db.commit()
    db.refresh(aud)
    return AuditorOut(
        id=aud.id,
        organization_id=aud.organization_id,
        factory_id=aud.factory_id,
        full_name=aud.full_name,
        emp_code=aud.emp_code,
        job_title=aud.job_title,
        auditor_dept=aud.auditor_dept,
        team_role=aud.team_role,
        qualification_degree=aud.qualification_degree,
        approval_date=aud.approval_date,
        audit_scopes=aud.audit_scopes,
        qualification_status=aud.qualification_status,
        certificates_count=0,
        created_at=aud.created_at,
    )


@router.patch("/auditors/{auditor_id}", response_model=AuditorOut)
def update_auditor(
    auditor_id: int,
    payload: AuditorUpdate,
    current_user: AuthenticatedUser = Depends(require_permission("qual.manage")),
    db: Session = Depends(get_db),
):
    aud = db.get(Auditor, auditor_id)
    if aud is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Auditor not found.")
    if not _auditor_visible(current_user, aud):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Auditor outside authorized scope.")

    for field in (
        "full_name",
        "emp_code",
        "job_title",
        "auditor_dept",
        "team_role",
        "qualification_degree",
        "approval_date",
        "audit_scopes",
        "qualification_status",
    ):
        val = getattr(payload, field)
        if val is not None:
            setattr(aud, field, val.strip())
    if payload.factory_id is not None:
        fac = db.get(Factory, payload.factory_id)
        if fac is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Factory not found.")
        assert_in_scope(current_user, target_org_id=fac.organization_id, target_factory_id=fac.id)
        aud.factory_id = fac.id

    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Duplicate auditor full_name.")

    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="UPDATE_AUDITOR",
        entity_type="auditor",
        entity_id=aud.id,
        details={"qualification_status": aud.qualification_status},
    )
    db.commit()
    db.refresh(aud)
    return AuditorOut(
        id=aud.id,
        organization_id=aud.organization_id,
        factory_id=aud.factory_id,
        full_name=aud.full_name,
        emp_code=aud.emp_code,
        job_title=aud.job_title,
        auditor_dept=aud.auditor_dept,
        team_role=aud.team_role,
        qualification_degree=aud.qualification_degree,
        approval_date=aud.approval_date,
        audit_scopes=aud.audit_scopes,
        qualification_status=aud.qualification_status,
        certificates_count=len(aud.certificates),
        created_at=aud.created_at,
    )


@router.delete("/auditors/{auditor_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_auditor(
    auditor_id: int,
    current_user: AuthenticatedUser = Depends(require_permission("qual.manage")),
    db: Session = Depends(get_db),
):
    aud = db.get(Auditor, auditor_id)
    if aud is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Auditor not found.")
    if not _auditor_visible(current_user, aud):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Auditor outside authorized scope.")

    full_name = aud.full_name
    db.delete(aud)
    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="DELETE_AUDITOR",
        entity_type="auditor",
        entity_id=auditor_id,
        details={"full_name": full_name},
    )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/auditors/{auditor_id}/certificates", response_model=list[AuditorCertificateOut])
def list_auditor_certificates(
    auditor_id: int,
    current_user: AuthenticatedUser = Depends(require_permission("qual.view")),
    db: Session = Depends(get_db),
):
    aud = db.get(Auditor, auditor_id)
    if aud is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Auditor not found.")
    if not _auditor_visible(current_user, aud):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Auditor outside authorized scope.")
    return [_cert_to_out(c) for c in aud.certificates]


@router.post(
    "/auditors/{auditor_id}/certificates",
    response_model=AuditorCertificateOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_auditor_certificate(
    auditor_id: int,
    cert_title: str = Form(...),
    issuer: str = Form(default=""),
    issue_date: str = Form(default=""),
    expiry_date: str = Form(default=""),
    file: UploadFile | None = File(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("qual.manage")),
    db: Session = Depends(get_db),
    storage: StorageAdapter = Depends(get_storage_adapter),
):
    aud = db.get(Auditor, auditor_id)
    if aud is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Auditor not found.")
    if not _auditor_visible(current_user, aud):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Auditor outside authorized scope.")

    stored_file_id: int | None = None
    if file is not None and file.filename:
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
        raw = b"".join(chunks)
        safe_name = sanitize_filename(file.filename or "certificate")

        # Pick auditor's factory or org's first factory for StoredFile scoping
        fac_id = aud.factory_id
        if fac_id is None:
            first_fac = (
                db.execute(
                    select(Factory).where(Factory.organization_id == aud.organization_id).order_by(Factory.id.asc())
                )
                .scalars()
                .first()
            )
            if first_fac is None:
                raise HTTPException(status_code=422, detail="Organization has no factory to attach certificate file.")
            fac_id = first_fac.id

        try:
            stored = storage.put_bytes(
                organization_id=aud.organization_id,
                filename=safe_name,
                data=raw,
            )
        except ValueError as ex:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(ex))

        sf = StoredFile(
            organization_id=aud.organization_id,
            factory_id=fac_id,
            department_id=None,
            entity_type="auditor_certificate",
            entity_id=str(aud.id),
            object_key=stored.object_key,
            original_name=safe_name,
            content_type=stored.content_type,
            size_bytes=stored.size_bytes,
            sha256_checksum=stored.sha256_checksum,
            uploaded_by_user_id=current_user.id,
        )
        db.add(sf)
        db.flush()
        stored_file_id = sf.id

    cert = AuditorCertificate(
        organization_id=aud.organization_id,
        auditor_id=aud.id,
        cert_title=cert_title.strip(),
        issuer=issuer.strip(),
        issue_date=issue_date.strip(),
        expiry_date=expiry_date.strip(),
        stored_file_id=stored_file_id,
        uploaded_by_user_id=current_user.id,
    )
    db.add(cert)
    db.flush()
    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="CREATE_AUDITOR_CERTIFICATE",
        entity_type="auditor_certificate",
        entity_id=cert.id,
        details={"auditor_id": aud.id, "cert_title": cert.cert_title, "expiry_date": cert.expiry_date},
    )
    db.commit()
    db.refresh(cert)
    return _cert_to_out(cert)


@router.delete("/auditors/{auditor_id}/certificates/{cert_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_auditor_certificate(
    auditor_id: int,
    cert_id: int,
    current_user: AuthenticatedUser = Depends(require_permission("qual.manage")),
    db: Session = Depends(get_db),
):
    cert = db.get(AuditorCertificate, cert_id)
    if cert is None or int(cert.auditor_id) != int(auditor_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Certificate not found.")
    aud = db.get(Auditor, auditor_id)
    if aud is None or not _auditor_visible(current_user, aud):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Auditor outside authorized scope.")

    db.delete(cert)
    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="DELETE_AUDITOR_CERTIFICATE",
        entity_type="auditor_certificate",
        entity_id=cert_id,
        details={"auditor_id": auditor_id},
    )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/auditor-certificates/alerts", response_model=list[CertificateAlertOut])
def list_certificate_expiry_alerts(
    current_user: AuthenticatedUser = Depends(require_permission("qual.view")),
    db: Session = Depends(get_db),
):
    """Return all EXPIRED and EXPIRING_SOON (<= 60 days) auditor certificates within authorized scope."""
    auds = (
        db.execute(select(Auditor).where(Auditor.organization_id == current_user.organization_id))
        .scalars()
        .all()
    )
    alerts: list[CertificateAlertOut] = []
    for a in auds:
        if not _auditor_visible(current_user, a):
            continue
        for c in a.certificates:
            state, days_rem = _compute_expiry(c.expiry_date)
            if state in ("EXPIRED", "EXPIRING_SOON"):
                alerts.append(
                    CertificateAlertOut(
                        certificate_id=c.id,
                        auditor_id=a.id,
                        auditor_name=a.full_name,
                        cert_title=c.cert_title,
                        issuer=c.issuer,
                        expiry_date=c.expiry_date,
                        expiry_state=state,
                        days_remaining=days_rem,
                    )
                )
    alerts.sort(key=lambda x: (x.days_remaining if x.days_remaining is not None else 999999))
    return alerts
