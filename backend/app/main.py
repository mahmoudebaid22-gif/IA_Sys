import json
import logging
import time
import uuid
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

from backend.app.api.deps import get_db
from backend.app.api.v1.router import api_v1_router
from backend.app.core.config import get_settings
from backend.app.db.session import check_db_ready
from backend.app.schemas.common import HealthResponse

MAX_REQUEST_BYTES = 20 * 1024 * 1024  # 20 MB hard cap (covers 15 MB upload + multipart overhead)
_access_logger = logging.getLogger("ia_sys.access")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title=settings.app_name, version="0.7.0")

    @app.middleware("http")
    async def security_and_observability_middleware(request: Request, call_next):
        content_len = request.headers.get("content-length")
        if content_len and content_len.isdigit() and int(content_len) > MAX_REQUEST_BYTES:
            return JSONResponse(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                content={"detail": "Request payload exceeds maximum allowed size."},
            )

        req_id = (request.headers.get("x-request-id") or uuid.uuid4().hex)[:64]
        t0 = time.perf_counter()
        response: Response = await call_next(request)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        response.headers["X-Request-ID"] = req_id
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=()")

        _access_logger.info(
            json.dumps(
                {
                    "request_id": req_id,
                    "method": request.method,
                    "path": request.url.path,
                    "status": response.status_code,
                    "duration_ms": elapsed_ms,
                }
            )
        )
        return response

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

    vendor_dir = Path(__file__).resolve().parents[2] / "assets" / "vendor"
    if vendor_dir.is_dir():
        app.mount("/assets/vendor", StaticFiles(directory=str(vendor_dir)), name="assets_vendor")

    fonts_dir = Path(__file__).resolve().parents[2] / "assets" / "fonts"
    if fonts_dir.is_dir():
        app.mount("/assets/fonts", StaticFiles(directory=str(fonts_dir)), name="assets_fonts")

    return app


app = create_app()
