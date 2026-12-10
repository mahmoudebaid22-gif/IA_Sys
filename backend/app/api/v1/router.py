from fastapi import APIRouter

from backend.app.api.v1 import (
    audit_events,
    audits,
    auth,
    capa,
    checklists,
    dashboard_kpis,
    files,
    organizations,
    plans,
    qualifications,
    reports,
    users,
)

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(auth.router)
api_v1_router.include_router(organizations.router)
api_v1_router.include_router(users.router)
api_v1_router.include_router(plans.router)
api_v1_router.include_router(audits.router)
api_v1_router.include_router(checklists.router)
api_v1_router.include_router(capa.router)
api_v1_router.include_router(qualifications.router)
api_v1_router.include_router(files.router)
api_v1_router.include_router(reports.router)
api_v1_router.include_router(dashboard_kpis.router)
api_v1_router.include_router(audit_events.router)
