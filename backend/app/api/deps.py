import json
from dataclasses import dataclass
from typing import Callable, Generator

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.permissions import has_role_permission, scope_allows
from backend.app.core.security import decode_access_token
from backend.app.db.session import SessionLocal
from backend.app.models.entities import AuditEvent, RevokedToken, User

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class AuthenticatedUser:
    id: int
    organization_id: int
    username: str
    display_name: str
    email: str
    role_key: str
    scope_mode: str
    is_active: bool
    allowed_factory_ids: tuple[int, ...]
    allowed_department_ids: tuple[int, ...]
    allowed_scope_pairs: tuple[tuple[int | None, int | None], ...] = ()
    token_jti: str = ""


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> AuthenticatedUser:
    if credentials is None or not credentials.credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing authentication token.")
    try:
        payload = decode_access_token(credentials.credentials)
        uid = int(payload["sub"])
        org_id = int(payload["org_id"])
        jti = str(payload.get("jti") or "")
    except (jwt.PyJWTError, KeyError, ValueError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token.")

    if jti:
        revoked = db.execute(select(RevokedToken.id).where(RevokedToken.jti == jti)).scalar_one_or_none()
        if revoked is not None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session token has been revoked.")

    user = db.get(User, uid)
    if user is None or not user.is_active or int(user.organization_id) != org_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User is inactive or unauthorized.")

    fac_ids = tuple(sorted({s.factory_id for s in user.scopes if s.factory_id is not None}))
    dept_ids = tuple(sorted({s.department_id for s in user.scopes if s.department_id is not None}))
    scope_pairs = tuple(
        sorted(
            {(s.factory_id, s.department_id) for s in user.scopes},
            key=lambda p: (p[0] if p[0] is not None else -1, p[1] if p[1] is not None else -1),
        )
    )
    return AuthenticatedUser(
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
        allowed_scope_pairs=scope_pairs,
        token_jti=jti,
    )


def require_permission(permission: str) -> Callable:
    def _checker(current_user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
        if not has_role_permission(current_user.role_key, permission):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Missing permission: {permission}")
        return current_user

    return _checker


def user_in_scope(
    user: AuthenticatedUser,
    *,
    target_org_id: int,
    target_factory_id: int | None = None,
    target_department_id: int | None = None,
    require_department_for_factory_dept: bool = False,
) -> bool:
    return scope_allows(
        user_org_id=user.organization_id,
        scope_mode=user.scope_mode,
        allowed_factory_ids=user.allowed_factory_ids,
        allowed_department_ids=user.allowed_department_ids,
        allowed_scope_pairs=user.allowed_scope_pairs,
        target_org_id=target_org_id,
        target_factory_id=target_factory_id,
        target_department_id=target_department_id,
        require_department_for_factory_dept=require_department_for_factory_dept,
    )


def assert_in_scope(
    user: AuthenticatedUser,
    *,
    target_org_id: int,
    target_factory_id: int | None = None,
    target_department_id: int | None = None,
    require_department_for_factory_dept: bool = False,
) -> None:
    if not user_in_scope(
        user,
        target_org_id=target_org_id,
        target_factory_id=target_factory_id,
        target_department_id=target_department_id,
        require_department_for_factory_dept=require_department_for_factory_dept,
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Resource is outside your authorized scope.")


def record_audit_event(
    db: Session,
    *,
    organization_id: int,
    actor_user_id: int | None,
    action: str,
    entity_type: str,
    entity_id: str | int,
    details: dict | None = None,
) -> None:
    evt = AuditEvent(
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id),
        details_json=json.dumps(details or {}, ensure_ascii=False),
    )
    db.add(evt)
