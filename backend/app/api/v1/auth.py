from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.api.deps import AuthenticatedUser, get_current_user, get_db, record_audit_event
from backend.app.core.config import get_settings
from backend.app.core.rate_limit import login_rate_limiter
from backend.app.core.security import create_access_token, verify_secret
from backend.app.models.entities import RevokedToken, User
from backend.app.schemas.common import LoginRequest, LogoutResponse, TokenResponse, UserProfileOut

router = APIRouter(tags=["auth"])


@router.post("/auth/login", response_model=TokenResponse)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    if not get_settings().allow_local_auth:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Local password login is disabled in this environment; use OIDC SSO.",
        )
    client_ip = request.client.host if request.client else "unknown"
    rate_key = f"{client_ip}:{payload.organization_id}:{payload.username.strip().lower()}"
    allowed, retry_after = login_rate_limiter.check_and_record(rate_key)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts; please try again later.",
            headers={"Retry-After": str(retry_after)},
        )
    user = db.execute(
        select(User).where(
            User.organization_id == payload.organization_id,
            User.username == payload.username.strip(),
        )
    ).scalar_one_or_none()

    if user is None or not user.is_active or not verify_secret(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials.")

    token = create_access_token(user.id, user.organization_id, user.role_key)
    record_audit_event(
        db,
        organization_id=user.organization_id,
        actor_user_id=user.id,
        action="USER_LOGIN",
        entity_type="user",
        entity_id=user.id,
    )
    db.commit()
    return TokenResponse(access_token=token)


@router.get("/me", response_model=UserProfileOut)
def read_me(current_user: AuthenticatedUser = Depends(get_current_user)):
    return UserProfileOut(
        id=current_user.id,
        organization_id=current_user.organization_id,
        username=current_user.username,
        display_name=current_user.display_name,
        email=current_user.email,
        role_key=current_user.role_key,
        scope_mode=current_user.scope_mode,
        is_active=current_user.is_active,
        allowed_factory_ids=list(current_user.allowed_factory_ids),
        allowed_department_ids=list(current_user.allowed_department_ids),
    )


@router.post("/auth/logout", response_model=LogoutResponse)
def logout(
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.token_jti:
        existing = db.execute(
            select(RevokedToken.id).where(RevokedToken.jti == current_user.token_jti)
        ).scalar_one_or_none()
        if existing is None:
            db.add(RevokedToken(jti=current_user.token_jti, user_id=current_user.id))
    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="USER_LOGOUT",
        entity_type="user",
        entity_id=current_user.id,
    )
    db.commit()
    return LogoutResponse(status="revoked")
