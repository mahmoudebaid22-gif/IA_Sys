"""add revoked_tokens, audit_reopen_logs, and notification_outbox tables

Revision ID: 0002_sessions_reopen_outbox
Revises: 0001_initial_schema
Create Date: 2026-12-07
"""

from alembic import op
import sqlalchemy as sa

revision = "0002_sessions_reopen_outbox"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing = set(inspector.get_table_names())

    if "revoked_tokens" not in existing:
        op.create_table(
            "revoked_tokens",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("jti", sa.String(64), nullable=False, unique=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=False),
        )
    if "audit_reopen_logs" not in existing:
        op.create_table(
            "audit_reopen_logs",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id"), nullable=False),
            sa.Column("audit_id", sa.Integer(), sa.ForeignKey("audits.id"), nullable=False),
            sa.Column("reopened_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("reason", sa.Text(), nullable=False),
            sa.Column("previous_version", sa.Integer(), nullable=False),
            sa.Column("reopened_at", sa.DateTime(timezone=True), nullable=False),
        )
    if "notification_outbox" not in existing:
        op.create_table(
            "notification_outbox",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id"), nullable=False),
            sa.Column("event_type", sa.String(64), nullable=False),
            sa.Column("recipient_email", sa.String(255), nullable=False),
            sa.Column("subject", sa.String(255), nullable=False),
            sa.Column("body_html", sa.Text(), nullable=False),
            sa.Column("idempotency_key", sa.String(128), nullable=False, unique=True),
            sa.Column("status", sa.String(32), nullable=False),
            sa.Column("attempts", sa.Integer(), nullable=False),
            sa.Column("last_error", sa.Text(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        )


def downgrade() -> None:
    for tbl in ("notification_outbox", "audit_reopen_logs", "revoked_tokens"):
        op.drop_table(tbl)
