import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    app_name: str
    app_env: str
    database_url: str
    jwt_secret: str
    jwt_algorithm: str
    jwt_issuer: str
    jwt_audience: str
    access_token_expire_minutes: int
    allow_local_auth: bool
    oidc_issuer_url: str


def get_settings() -> Settings:
    """Load runtime configuration from environment variables (safe defaults for local dev/test only)."""
    app_env = os.environ.get("APP_ENV", "development").strip().lower()
    db_url = os.environ.get("DATABASE_URL", "sqlite:///./backend_dev.db").strip()
    jwt_secret = os.environ.get("JWT_SECRET", "").strip()
    if not jwt_secret:
        if app_env == "production":
            raise RuntimeError("JWT_SECRET must be set in production.")
        jwt_secret = "dev-only-insecure-secret-change-in-prod"

    jwt_issuer = os.environ.get("JWT_ISSUER", "ia-sys-api").strip() or "ia-sys-api"
    jwt_audience = os.environ.get("JWT_AUDIENCE", "ia-sys-clients").strip() or "ia-sys-clients"
    oidc_issuer_url = os.environ.get("OIDC_ISSUER_URL", "").strip()
    raw_local_auth = os.environ.get("ALLOW_LOCAL_AUTH", "").strip().lower()
    if raw_local_auth in ("1", "true", "yes"):
        allow_local_auth = True
    elif raw_local_auth in ("0", "false", "no"):
        allow_local_auth = False
    else:
        # In production with an enterprise OIDC issuer configured, disable local password auth by default.
        allow_local_auth = not (app_env == "production" and bool(oidc_issuer_url))

    expire_mins = int(os.environ.get("ACCESS_TOKEN_EXPIRE_MINUTES", "60"))
    return Settings(
        app_name="IA_Sys Enterprise Audit API",
        app_env=app_env,
        database_url=db_url,
        jwt_secret=jwt_secret,
        jwt_algorithm="HS256",
        jwt_issuer=jwt_issuer,
        jwt_audience=jwt_audience,
        access_token_expire_minutes=expire_mins,
        allow_local_auth=allow_local_auth,
        oidc_issuer_url=oidc_issuer_url,
    )
