"""add audit_signature_history append-only archive table

Revision ID: 0006_audit_signature_history
Revises: 0005_auditors_and_certificates
Create Date: 2026-12-08
"""

from alembic import op
import sqlalchemy as sa

revision = "0006_audit_signature_history"
down_revision = "0005_auditors_and_certificates"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing = set(inspector.get_table_names())

    if "audit_signature_history" not in existing:
        op.create_table(
            "audit_signature_history",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id"), nullable=False),
            sa.Column("audit_id", sa.Integer(), sa.ForeignKey("audits.id"), nullable=False),
            sa.Column("reopen_log_id", sa.Integer(), sa.ForeignKey("audit_reopen_logs.id"), nullable=False),
            sa.Column("form_code", sa.String(32), nullable=False),
            sa.Column("role_key", sa.String(32), nullable=False),
            sa.Column("signer_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("payload_hash", sa.String(128), nullable=False),
            sa.Column("signed_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("archived_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_audit_signature_history_organization_id", "audit_signature_history", ["organization_id"])
        op.create_index("ix_audit_signature_history_audit_id", "audit_signature_history", ["audit_id"])
        op.create_index("ix_audit_signature_history_reopen_log_id", "audit_signature_history", ["reopen_log_id"])
        op.create_index("ix_audit_signature_history_signer_user_id", "audit_signature_history", ["signer_user_id"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing = set(inspector.get_table_names())
    if "audit_signature_history" in existing:
        op.drop_table("audit_signature_history")
