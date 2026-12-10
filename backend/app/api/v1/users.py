from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from backend.app.api.deps import AuthenticatedUser, get_db, record_audit_event, require_permission
from backend.app.core.security import hash_secret
from backend.app.models.entities import (
    AuditEvent,
    AuditPlan,
    AuditReopenLog,
    AuditSignature,
    AuditSignatureHistory,
    AuditorCertificate,
    CapaAction,
    CapaActionItem,
    Department,
    Factory,
    RevokedToken,
    StoredFile,
    User,
    UserScopeAssignment,
)
from backend.app.schemas.common import ScopeAssignmentIn, UserCreate, UserProfileOut, UserUpdate

router = APIRouter(prefix="/users", tags=["users"])


def _to_profile(user: User) -> UserProfileOut:
    fac_ids = sorted({s.factory_id for s in user.scopes if s.factory_id is not None})
    dept_ids = sorted({s.department_id for s in user.scopes if s.department_id is not None})
    return UserProfileOut(
        id=user.id,
        organization_id=user.organization_id,
        username=user.username,
        display_name=user.display_name,
        email=user.email,
        role_key=user.role_key,
        scope_mode=user.scope_mode,
        is_active=user.is_active,
        allowed_factory_ids=fac_ids,
        allowed_department_ids=dept_ids,
    )


def _validate_scopes(
    db: Session,
    *,
    organization_id: int,
    scopes: list[ScopeAssignmentIn],
) -> list[tuple[int | None, int | None]]:
    validated: list[tuple[int | None, int | None]] = []
    for item in scopes:
        fac_id = item.factory_id
        dept_id = item.department_id
        if fac_id is not None:
            fac = db.get(Factory, fac_id)
            if fac is None or int(fac.organization_id) != int(organization_id):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Scope factory is missing or outside organization.",
                )
        if dept_id is not None:
            dept = db.get(Department, dept_id)
            if dept is None or int(dept.organization_id) != int(organization_id):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Scope department is missing or outside organization.",
                )
            if fac_id is not None and int(dept.factory_id) != int(fac_id):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Scope department does not belong to the specified factory.",
                )
            if fac_id is None:
                fac_id = dept.factory_id
        validated.append((fac_id, dept_id))
    return validated


@router.get("", response_model=list[UserProfileOut])
def list_users(
    current_user: AuthenticatedUser = Depends(require_permission("user.manage")),
    db: Session = Depends(get_db),
):
    rows = (
        db.execute(
            select(User)
            .where(User.organization_id == current_user.organization_id)
            .order_by(User.id.asc())
        )
        .scalars()
        .all()
    )
    return [_to_profile(u) for u in rows]


@router.post("", response_model=UserProfileOut, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: UserCreate,
    current_user: AuthenticatedUser = Depends(require_permission("user.manage")),
    db: Session = Depends(get_db),
):
    uname = payload.username.strip()
    existing = db.execute(
        select(User.id).where(User.organization_id == current_user.organization_id, User.username == uname)
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Username already exists in organization.")

    validated_scopes = _validate_scopes(db, organization_id=current_user.organization_id, scopes=payload.scopes)

    user = User(
        organization_id=current_user.organization_id,
        username=uname,
        display_name=payload.display_name.strip(),
        email=payload.email.strip(),
        role_key=payload.role_key,
        scope_mode=payload.scope_mode,
        password_hash=hash_secret(payload.password),
        is_active=True,
    )
    db.add(user)
    db.flush()

    for fac_id, dept_id in validated_scopes:
        db.add(UserScopeAssignment(user_id=user.id, factory_id=fac_id, department_id=dept_id))

    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="CREATE_USER",
        entity_type="user",
        entity_id=user.id,
        details={"role_key": user.role_key, "scope_mode": user.scope_mode},
    )
    db.commit()
    db.refresh(user)
    return _to_profile(user)


@router.patch("/{user_id}", response_model=UserProfileOut)
def update_user(
    user_id: int,
    payload: UserUpdate,
    current_user: AuthenticatedUser = Depends(require_permission("user.manage")),
    db: Session = Depends(get_db),
):
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    if int(target.organization_id) != int(current_user.organization_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Resource is outside your authorized scope.")

    if int(target.id) == int(current_user.id) and payload.is_active is False:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="لا يمكنك تعطيل حسابك الشخصي النشط (Cannot disable your own active account).",
        )
    if int(target.id) == int(current_user.id) and payload.role_key is not None and payload.role_key != target.role_key:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="لا يمكنك تغيير دور حسابك الشخصي بنفسك (Cannot change your own role).",
        )

    will_lose_admin = (
        target.role_key == "admin"
        and target.is_active
        and (
            payload.is_active is False
            or (payload.role_key is not None and payload.role_key != "admin")
        )
    )
    if will_lose_admin:
        other_active_admins = db.execute(
            select(func.count(User.id)).where(
                User.organization_id == target.organization_id,
                User.role_key == "admin",
                User.is_active.is_(True),
                User.id != target.id,
            )
        ).scalar_one()
        if int(other_active_admins) < 1:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="لا يمكن تعطيل أو تغيير دور آخر مدير نظام نشط في المؤسسة (Cannot remove the last active admin).",
            )

    changed_fields: list[str] = []
    if payload.display_name is not None:
        target.display_name = payload.display_name.strip()
        changed_fields.append("display_name")
    if payload.email is not None:
        target.email = payload.email.strip()
        changed_fields.append("email")
    if payload.role_key is not None:
        target.role_key = payload.role_key
        changed_fields.append("role_key")
    if payload.scope_mode is not None:
        target.scope_mode = payload.scope_mode
        changed_fields.append("scope_mode")
    if payload.is_active is not None:
        target.is_active = payload.is_active
        changed_fields.append("is_active")
    if payload.password is not None:
        target.password_hash = hash_secret(payload.password)
        changed_fields.append("password")

    if payload.scopes is not None:
        validated_scopes = _validate_scopes(db, organization_id=current_user.organization_id, scopes=payload.scopes)
        db.execute(delete(UserScopeAssignment).where(UserScopeAssignment.user_id == target.id))
        for fac_id, dept_id in validated_scopes:
            db.add(UserScopeAssignment(user_id=target.id, factory_id=fac_id, department_id=dept_id))
        changed_fields.append("scopes")

    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="USER_UPDATED",
        entity_type="user",
        entity_id=target.id,
        details={
            "changed_fields": changed_fields,
            "role_key": target.role_key,
            "scope_mode": target.scope_mode,
            "is_active": target.is_active,
        },
    )
    db.commit()
    db.refresh(target)
    return _to_profile(target)


def _user_has_historical_references(db: Session, user_id: int) -> bool:
    checks = (
        select(AuditSignature.id).where(AuditSignature.signer_user_id == user_id).limit(1),
        select(AuditSignatureHistory.id).where(AuditSignatureHistory.signer_user_id == user_id).limit(1),
        select(AuditReopenLog.id).where(AuditReopenLog.reopened_by_user_id == user_id).limit(1),
        select(AuditPlan.id).where(AuditPlan.approved_by_user_id == user_id).limit(1),
        select(CapaAction.id).where(CapaAction.owner_user_id == user_id).limit(1),
        select(CapaAction.id).where(CapaAction.voe_verified_by_user_id == user_id).limit(1),
        select(CapaActionItem.id).where(CapaActionItem.assignee_user_id == user_id).limit(1),
        select(StoredFile.id).where(StoredFile.uploaded_by_user_id == user_id).limit(1),
        select(AuditorCertificate.id).where(AuditorCertificate.uploaded_by_user_id == user_id).limit(1),
        select(AuditEvent.id).where(AuditEvent.actor_user_id == user_id).limit(1),
        select(RevokedToken.id).where(RevokedToken.user_id == user_id).limit(1),
    )
    for stmt in checks:
        if db.execute(stmt).scalar_one_or_none() is not None:
            return True
    return False


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(
    user_id: int,
    current_user: AuthenticatedUser = Depends(require_permission("user.manage")),
    db: Session = Depends(get_db),
):
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    if int(target.organization_id) != int(current_user.organization_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Resource is outside your authorized scope.")
    if int(target.id) == int(current_user.id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="لا يمكنك حذف حسابك الشخصي النشط (Cannot delete your own active account).",
        )
    if target.role_key == "admin" and target.is_active:
        other_active_admins = db.execute(
            select(func.count(User.id)).where(
                User.organization_id == target.organization_id,
                User.role_key == "admin",
                User.is_active.is_(True),
                User.id != target.id,
            )
        ).scalar_one()
        if int(other_active_admins) < 1:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="لا يمكن حذف آخر مدير نظام نشط في المؤسسة (Cannot delete the last active admin).",
            )
    if _user_has_historical_references(db, target.id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "لا يمكن حذف مستخدم مرتبط بسجلات أو توقيعات سابقة حفاظاً على سجل التدقيق — "
                "استخدم زر تعطيل (Disable) بدلاً من الحذف."
            ),
        )

    deleted_id = target.id
    deleted_username = target.username
    deleted_role = target.role_key
    db.delete(target)
    db.flush()
    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="USER_DELETED",
        entity_type="user",
        entity_id=deleted_id,
        details={"username": deleted_username, "role_key": deleted_role},
    )
    db.commit()
    return None
