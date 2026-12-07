from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.api.deps import AuthenticatedUser, get_db, require_permission
from backend.app.models.entities import AuditEvent, NotificationOutbox
from backend.app.schemas.common import AuditEventOut, OutboxItemOut

router = APIRouter(prefix="/audit-events", tags=["audit-events"])


@router.get("", response_model=list[AuditEventOut])
def list_audit_events(
    limit: int = Query(default=50, ge=1, le=200),
    current_user: AuthenticatedUser = Depends(require_permission("audit_log.view")),
    db: Session = Depends(get_db),
):
    rows = (
        db.execute(
            select(AuditEvent)
            .where(AuditEvent.organization_id == current_user.organization_id)
            .order_by(AuditEvent.id.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )
    return list(rows)


@router.get("/outbox", response_model=list[OutboxItemOut])
def list_notification_outbox(
    limit: int = Query(default=50, ge=1, le=200),
    current_user: AuthenticatedUser = Depends(require_permission("audit_log.view")),
    db: Session = Depends(get_db),
):
    """Org-isolated notification outbox status for authorized audit administrators."""
    rows = (
        db.execute(
            select(NotificationOutbox)
            .where(NotificationOutbox.organization_id == current_user.organization_id)
            .order_by(NotificationOutbox.id.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )
    return list(rows)
