import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    app_name: str
    app_env: str
    database_url: str
    jwt_secret: str
    jwt_algorithm: str
    access_token_expire_minutes: int


def get_settings() -> Settings:
    """Load runtime configuration from environment variables (safe defaults for local dev/test only)."""
    app_env = os.environ.get("APP_ENV", "development").strip().lower()
    db_url = os.environ.get("DATABASE_URL", "sqlite:///./backend_dev.db").strip()
    jwt_secret = os.environ.get("JWT_SECRET", "").strip()
    if not jwt_secret:
        if app_env == "production":
            raise RuntimeError("JWT_SECRET must be set in production.")
        jwt_secret = "dev-only-insecure-secret-change-in-prod"

    expire_mins = int(os.environ.get("ACCESS_TOKEN_EXPIRE_MINUTES", "60"))
    return Settings(
        app_name="IA_Sys Enterprise Audit API",
        app_env=app_env,
        database_url=db_url,
        jwt_secret=jwt_secret,
        jwt_algorithm="HS256",
        access_token_expire_minutes=expire_mins,
    )
