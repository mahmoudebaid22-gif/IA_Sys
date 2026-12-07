from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from backend.app.api.deps import AuthenticatedUser, get_db, record_audit_event, require_permission
from backend.app.core.security import hash_secret
from backend.app.models.entities import Department, Factory, User, UserScopeAssignment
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

    if payload.display_name is not None:
        target.display_name = payload.display_name.strip()
    if payload.email is not None:
        target.email = payload.email.strip()
    if payload.role_key is not None:
        target.role_key = payload.role_key
    if payload.scope_mode is not None:
        target.scope_mode = payload.scope_mode
    if payload.is_active is not None:
        target.is_active = payload.is_active

    if payload.scopes is not None:
        validated_scopes = _validate_scopes(db, organization_id=current_user.organization_id, scopes=payload.scopes)
        db.execute(delete(UserScopeAssignment).where(UserScopeAssignment.user_id == target.id))
        for fac_id, dept_id in validated_scopes:
            db.add(UserScopeAssignment(user_id=target.id, factory_id=fac_id, department_id=dept_id))

    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="UPDATE_USER",
        entity_type="user",
        entity_id=target.id,
        details={
            "role_key": target.role_key,
            "scope_mode": target.scope_mode,
            "is_active": target.is_active,
        },
    )
    db.commit()
    db.refresh(target)
    return _to_profile(target)
