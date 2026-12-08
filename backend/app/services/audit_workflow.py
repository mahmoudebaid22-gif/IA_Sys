"""Centralized Audit Workflow State Machine, Canonical Snapshot Hashing, and Integrity Guards (Phase P4)."""

import hashlib
import json
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import delete, insert, literal, select, update
from sqlalchemy.orm import Session

from backend.app.models.entities import (
    Audit,
    AuditReopenLog,
    AuditResponse,
    AuditSignature,
    AuditSignatureHistory,
    StoredFile,
)

# Explicit state machine transitions
ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "DRAFT": {"IN_PROGRESS", "PENDING_SIGNATURES", "CLOSED"},
    "IN_PROGRESS": {"IN_PROGRESS", "PENDING_SIGNATURES", "CLOSED"},
    "PENDING_SIGNATURES": {"PENDING_SIGNATURES", "CLOSED"},
    "CLOSED": {"REOPENED"},
    "REOPENED": {"IN_PROGRESS", "PENDING_SIGNATURES", "CLOSED"},
}

# Single source of truth for mandatory (form_code -> role_keys) signatures before closing an audit
REQUIRED_SIGNATURES: dict[str, tuple[str, ...]] = {
    "IMP-IA-F04": ("auditor", "auditee", "qa_manager"),
}


def validate_transition(current_status: str, target_status: str) -> None:
    allowed = ALLOWED_TRANSITIONS.get(current_status, set())
    if target_status not in allowed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Invalid workflow transition: {current_status} -> {target_status}.",
        )


def has_active_signatures(db: Session, audit_id: int) -> bool:
    sig_id = db.execute(select(AuditSignature.id).where(AuditSignature.audit_id == audit_id).limit(1)).scalar_one_or_none()
    return sig_id is not None


def assert_audit_mutable(db: Session, audit: Audit) -> None:
    """Enforce immutability after close AND after any active signature has been recorded."""
    if audit.status == "CLOSED":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Closed audit cannot be modified.",
        )
    if has_active_signatures(db, audit.id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Audit has active signatures; signed payload is frozen against modification.",
        )


def build_canonical_audit_snapshot(db: Session, audit: Audit, form_code: str) -> dict[str, Any]:
    """
    Deterministic canonical snapshot of all signed audit content:
    - Audit header & version
    - Sorted checklist responses
    - Sorted attached audit evidence files (by id & sha256 checksum)
    """
    responses = (
        db.execute(
            select(AuditResponse)
            .where(AuditResponse.audit_id == audit.id)
            .order_by(AuditResponse.checklist_item_id.asc())
        )
        .scalars()
        .all()
    )
    files = (
        db.execute(
            select(StoredFile)
            .where(
                StoredFile.organization_id == audit.organization_id,
                StoredFile.entity_type == "audit",
                StoredFile.entity_id == str(audit.id),
            )
            .order_by(StoredFile.id.asc())
        )
        .scalars()
        .all()
    )

    return {
        "schema_version": 1,
        "form_code": form_code,
        "audit_id": audit.id,
        "organization_id": audit.organization_id,
        "factory_id": audit.factory_id,
        "department_id": audit.department_id,
        "audit_number": audit.audit_number,
        "summary_notes": audit.summary_notes,
        "version": audit.version,
        "checklist_responses": [
            {
                "checklist_item_id": r.checklist_item_id,
                "result": r.result,
                "evidence_note": r.evidence_note,
                "action_number": r.action_number,
            }
            for r in responses
        ],
        "attached_files": [
            {
                "id": f.id,
                "original_name": f.original_name,
                "sha256_checksum": f.sha256_checksum,
            }
            for f in files
        ],
    }


def compute_canonical_hash(snapshot: dict[str, Any]) -> str:
    raw = json.dumps(snapshot, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def get_signature_status(db: Session, audit_id: int) -> dict[str, Any]:
    """Compute required, signed, and missing signature slots from REQUIRED_SIGNATURES."""
    required = [
        {"form_code": form_code, "role_key": role_key}
        for form_code, roles in REQUIRED_SIGNATURES.items()
        for role_key in roles
    ]
    rows = db.execute(
        select(AuditSignature.form_code, AuditSignature.role_key).where(AuditSignature.audit_id == audit_id)
    ).all()
    signed_keys = {(str(fc), str(rk)) for fc, rk in rows}
    signed = [slot for slot in required if (slot["form_code"], slot["role_key"]) in signed_keys]
    missing = [slot for slot in required if (slot["form_code"], slot["role_key"]) not in signed_keys]
    return {
        "audit_id": audit_id,
        "required": required,
        "signed": signed,
        "missing": missing,
        "is_complete": len(missing) == 0,
    }


def verify_required_signatures(db: Session, audit: Audit) -> None:
    """Enforce that every slot in REQUIRED_SIGNATURES has been signed before closing."""
    sig_status = get_signature_status(db, audit.id)
    if sig_status["missing"]:
        missing_str = ", ".join(f"{m['form_code']}:{m['role_key']}" for m in sig_status["missing"])
        raise HTTPException(
            status_code=422,
            detail=f"Missing required signatures before closing: {missing_str}.",
        )


def verify_all_signatures_intact(db: Session, audit: Audit) -> list[AuditSignature]:
    sigs = (
        db.execute(select(AuditSignature).where(AuditSignature.audit_id == audit.id).order_by(AuditSignature.id.asc()))
        .scalars()
        .all()
    )
    if not sigs:
        raise HTTPException(
            status_code=422,
            detail="At least one signature is required before closing an audit.",
        )

    for sig in sigs:
        expected_hash = compute_canonical_hash(build_canonical_audit_snapshot(db, audit, sig.form_code))
        if sig.payload_hash != expected_hash:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Signature integrity mismatch for form {sig.form_code}/{sig.role_key}; content changed after signing.",
            )
    return list(sigs)


def verify_checklist_ready_for_close(db: Session, audit: Audit) -> None:
    responses = db.execute(select(AuditResponse).where(AuditResponse.audit_id == audit.id)).scalars().all()
    for r in responses:
        if r.result == "NON_COMPLIANT" and not str(r.action_number or "").strip():
            raise HTTPException(
                status_code=422,
                detail=f"Non-compliant checklist item #{r.checklist_item_id} requires an action_number before closing.",
            )


def transition_close_atomic(db: Session, audit: Audit) -> Audit:
    """
    Atomically close an audit using optimistic compare-and-swap on (status, version)
    to prevent double-close races under concurrent requests.
    """
    if audit.status == "CLOSED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Audit is already closed.")
    validate_transition(audit.status, "CLOSED")
    verify_checklist_ready_for_close(db, audit)
    verify_required_signatures(db, audit)
    verify_all_signatures_intact(db, audit)

    now = datetime.now(timezone.utc)
    expected_version = int(audit.version)
    res = db.execute(
        update(Audit)
        .where(
            Audit.id == audit.id,
            Audit.status != "CLOSED",
            Audit.version == expected_version,
        )
        .values(
            status="CLOSED",
            closed_at=now,
            version=expected_version + 1,
            updated_at=now,
        )
    )
    if res.rowcount != 1:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Concurrent modification detected while closing audit.",
        )
    db.expire(audit)
    refreshed = db.get(Audit, audit.id)
    assert refreshed is not None
    return refreshed


def transition_reopen_atomic(db: Session, audit: Audit, *, actor_user_id: int, reason: str) -> Audit:
    """Controlled reopen: requires CLOSED status, records AuditReopenLog, and invalidates all signatures."""
    if audit.status != "CLOSED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Only CLOSED audits can be reopened.")
    validate_transition(audit.status, "REOPENED")

    prev_ver = int(audit.version)
    now = datetime.now(timezone.utc)
    res = db.execute(
        update(Audit)
        .where(
            Audit.id == audit.id,
            Audit.status == "CLOSED",
            Audit.version == prev_ver,
        )
        .values(
            status="REOPENED",
            closed_at=None,
            version=prev_ver + 1,
            updated_at=now,
        )
    )
    if res.rowcount != 1:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Concurrent modification detected while reopening audit.",
        )

    reopen_log = AuditReopenLog(
        organization_id=audit.organization_id,
        audit_id=audit.id,
        reopened_by_user_id=actor_user_id,
        reason=reason.strip(),
        previous_version=prev_ver,
    )
    db.add(reopen_log)
    db.flush()

    db.execute(
        insert(AuditSignatureHistory).from_select(
            [
                "organization_id",
                "audit_id",
                "reopen_log_id",
                "form_code",
                "role_key",
                "signer_user_id",
                "payload_hash",
                "signed_at",
                "archived_at",
            ],
            select(
                AuditSignature.organization_id,
                AuditSignature.audit_id,
                literal(reopen_log.id),
                AuditSignature.form_code,
                AuditSignature.role_key,
                AuditSignature.signer_user_id,
                AuditSignature.payload_hash,
                AuditSignature.signed_at,
                literal(now),
            ).where(AuditSignature.audit_id == audit.id),
        )
    )
    db.execute(delete(AuditSignature).where(AuditSignature.audit_id == audit.id))
    db.expire(audit)
    refreshed = db.get(Audit, audit.id)
    assert refreshed is not None
    return refreshed
