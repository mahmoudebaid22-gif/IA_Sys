"""Transactional Notification Outbox service (idempotent, retry-safe, env-only SMTP)."""

import os
import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.entities import NotificationOutbox


def build_env_smtp_sender() -> Callable[[str, str, str], None]:
    """Build an SMTP sender strictly from environment variables (never reads DB or logs password)."""
    host = os.environ.get("SMTP_HOST", "").strip()
    port = int(os.environ.get("SMTP_PORT", "587").strip() or "587")
    user = os.environ.get("SMTP_USER", "").strip()
    password = os.environ.get("SMTP_PASSWORD", "")
    if not host:
        raise RuntimeError("SMTP_HOST environment variable is not configured.")

    def _send(recipient_email: str, subject: str, body_html: str) -> None:
        msg = EmailMessage()
        msg["From"] = user or "noreply@ia-sys.local"
        msg["To"] = recipient_email
        msg["Subject"] = subject
        msg.set_content("This notification requires an HTML-capable email client.")
        msg.add_alternative(body_html, subtype="html")
        with smtplib.SMTP(host, port, timeout=15) as smtp:
            smtp.starttls()
            if user and password:
                smtp.login(user, password)
            smtp.send_message(msg)

    return _send


def enqueue_notification(
    db: Session,
    *,
    organization_id: int,
    event_type: str,
    recipient_email: str,
    subject: str,
    body_html: str,
    idempotency_key: str,
) -> NotificationOutbox:
    """Enqueue a notification inside the active DB transaction (idempotent by key)."""
    existing = db.execute(
        select(NotificationOutbox).where(NotificationOutbox.idempotency_key == idempotency_key)
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    rec = NotificationOutbox(
        organization_id=organization_id,
        event_type=event_type,
        recipient_email=recipient_email.strip().lower(),
        subject=subject.strip()[:255],
        body_html=body_html,
        idempotency_key=idempotency_key.strip()[:128],
        status="PENDING",
        attempts=0,
        last_error="",
    )
    db.add(rec)
    db.flush()
    return rec


def dispatch_pending_outbox(
    db: Session,
    sender_fn: Callable[[str, str, str], None],
    *,
    max_attempts: int = 3,
    batch_size: int = 50,
) -> dict[str, int]:
    """Process PENDING/FAILED outbox rows without rolling back domain transactions."""
    rows = (
        db.execute(
            select(NotificationOutbox)
            .where(
                NotificationOutbox.status.in_(["PENDING", "FAILED"]),
                NotificationOutbox.attempts < max_attempts,
            )
            .order_by(NotificationOutbox.id.asc())
            .limit(batch_size)
        )
        .scalars()
        .all()
    )

    sent = 0
    failed = 0
    for rec in rows:
        rec.attempts += 1
        try:
            sender_fn(rec.recipient_email, rec.subject, rec.body_html)
            rec.status = "SENT"
            rec.last_error = ""
            rec.sent_at = datetime.now(timezone.utc)
            sent += 1
        except Exception as ex:
            rec.status = "FAILED"
            rec.last_error = str(ex)[:500]
            failed += 1
    db.commit()
    return {"sent": sent, "failed": failed}
