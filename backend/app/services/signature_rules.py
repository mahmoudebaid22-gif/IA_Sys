"""Server-side signature slot eligibility and non-overwrite enforcement (Task 1)."""

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.api.deps import AuthenticatedUser, record_audit_event, user_in_scope
from backend.app.models.entities import Audit, AuditSignature

# Strict 1-to-1 mapping between signature slot and eligible server-side user role_key.
SLOT_ALLOWED_ROLES: dict[str, frozenset[str]] = {
    "auditor": frozenset({"auditor"}),
    "auditee": frozenset({"auditee"}),
    "qa_manager": frozenset({"quality_manager"}),
}


def record_sign_denied(
    db: Session,
    *,
    user: AuthenticatedUser,
    audit: Audit,
    role_key: str,
    form_code: str | None,
    reason: str,
) -> None:
    """Persist a minimal, non-leaking SIGN_DENIED audit event before raising an error."""
    record_audit_event(
        db,
        organization_id=audit.organization_id,
        actor_user_id=user.id,
        action="SIGN_DENIED",
        entity_type="audit",
        entity_id=audit.id,
        details={
            "form_code": str(form_code or ""),
            "role_key": str(role_key or ""),
            "reason": reason,
        },
    )
    db.commit()


def assert_can_sign(
    db: Session,
    user: AuthenticatedUser,
    audit: Audit,
    role_key: str,
    *,
    form_code: str | None = None,
) -> None:
    """
    Server-side authorization and integrity guard for audit signatures.
    Must be called BEFORE any database write.

    Enforces:
    1. User scope covers the audit's organization, factory, and department (403).
    2. User's server-side role_key is eligible for the requested signature slot (403).
    3. Audit is not CLOSED (409).
    4. Requested (audit_id, form_code, role_key) slot is not already signed (409).
    5. Same user has not already signed another slot on the same (audit_id, form_code) (409).
    """
    slot = str(role_key or "").strip().lower()
    user_role = str(user.role_key or "").strip().lower()

    if not user_in_scope(
        user,
        target_org_id=audit.organization_id,
        target_factory_id=audit.factory_id,
        target_department_id=audit.department_id,
        require_department_for_factory_dept=(slot == "auditee"),
    ):
        record_sign_denied(
            db,
            user=user,
            audit=audit,
            role_key=slot,
            form_code=form_code,
            reason="OUT_OF_SCOPE",
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Resource is outside your authorized scope.",
        )

    allowed_roles = SLOT_ALLOWED_ROLES.get(slot)
    if not allowed_roles or user_role not in allowed_roles:
        record_sign_denied(
            db,
            user=user,
            audit=audit,
            role_key=slot,
            form_code=form_code,
            reason="ROLE_SLOT_MISMATCH",
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your role is not eligible to sign this signature slot.",
        )

    if audit.status == "CLOSED":
        record_sign_denied(
            db,
            user=user,
            audit=audit,
            role_key=slot,
            form_code=form_code,
            reason="AUDIT_CLOSED",
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Closed audit cannot be signed.",
        )

    if form_code is not None:
        existing_slot = db.execute(
            select(AuditSignature.id).where(
                AuditSignature.audit_id == audit.id,
                AuditSignature.form_code == form_code,
                AuditSignature.role_key == slot,
            )
        ).scalar_one_or_none()
        if existing_slot is not None:
            record_sign_denied(
                db,
                user=user,
                audit=audit,
                role_key=slot,
                form_code=form_code,
                reason="SLOT_ALREADY_SIGNED",
            )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Signature slot is already signed; reopen the audit to replace signatures.",
            )

        existing_by_user = db.execute(
            select(AuditSignature.id).where(
                AuditSignature.audit_id == audit.id,
                AuditSignature.form_code == form_code,
                AuditSignature.signer_user_id == user.id,
            )
        ).scalar_one_or_none()
        if existing_by_user is not None:
            record_sign_denied(
                db,
                user=user,
                audit=audit,
                role_key=slot,
                form_code=form_code,
                reason="DUPLICATE_SIGNER_ON_FORM",
            )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A user cannot sign more than one slot on the same form.",
            )
