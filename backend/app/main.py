from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

from backend.app.api.deps import get_db
from backend.app.api.v1.router import api_v1_router
from backend.app.core.config import get_settings
from backend.app.db.session import check_db_ready
from backend.app.schemas.common import HealthResponse


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title=settings.app_name, version="0.2.0")

    @app.get("/health/live", response_model=HealthResponse, tags=["health"])
    def health_live():
        return HealthResponse(status="ok")

    @app.get("/health/ready", response_model=HealthResponse, tags=["health"])
    def health_ready(db: Session = Depends(get_db)):
        if not check_db_ready(db):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Database is not ready.",
            )
        return HealthResponse(status="ready")

    app.include_router(api_v1_router)

    frontend_dir = Path(__file__).resolve().parents[2] / "frontend"
    if frontend_dir.is_dir():
        app.mount("/portal", StaticFiles(directory=str(frontend_dir), html=True), name="portal")

    return app


app = create_app()
