"""add auditors and auditor_certificates tables

Revision ID: 0005_auditors_and_certificates
Revises: 0004_plan_items_capa_voe
Create Date: 2026-12-07
"""

from alembic import op
import sqlalchemy as sa

revision = "0005_auditors_and_certificates"
down_revision = "0004_plan_items_capa_voe"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing = set(inspector.get_table_names())

    if "auditors" not in existing:
        op.create_table(
            "auditors",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id"), nullable=False),
            sa.Column("factory_id", sa.Integer(), sa.ForeignKey("factories.id"), nullable=True),
            sa.Column("full_name", sa.String(200), nullable=False),
            sa.Column("emp_code", sa.String(64), nullable=False, server_default=""),
            sa.Column("job_title", sa.String(200), nullable=False, server_default=""),
            sa.Column("auditor_dept", sa.String(200), nullable=False, server_default=""),
            sa.Column("team_role", sa.String(64), nullable=False, server_default="عضو"),
            sa.Column("qualification_degree", sa.String(200), nullable=False, server_default=""),
            sa.Column("approval_date", sa.String(20), nullable=False, server_default=""),
            sa.Column("audit_scopes", sa.Text(), nullable=False, server_default=""),
            sa.Column("qualification_status", sa.String(64), nullable=False, server_default="مؤهل"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("organization_id", "full_name", name="uq_auditor_org_name"),
        )
        op.create_index("ix_auditors_organization_id", "auditors", ["organization_id"])
        op.create_index("ix_auditors_factory_id", "auditors", ["factory_id"])

    if "auditor_certificates" not in existing:
        op.create_table(
            "auditor_certificates",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id"), nullable=False),
            sa.Column("auditor_id", sa.Integer(), sa.ForeignKey("auditors.id"), nullable=False),
            sa.Column("cert_title", sa.String(300), nullable=False),
            sa.Column("issuer", sa.String(200), nullable=False, server_default=""),
            sa.Column("issue_date", sa.String(20), nullable=False, server_default=""),
            sa.Column("expiry_date", sa.String(20), nullable=False, server_default=""),
            sa.Column("stored_file_id", sa.Integer(), sa.ForeignKey("stored_files.id"), nullable=True),
            sa.Column("uploaded_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_auditor_certificates_organization_id", "auditor_certificates", ["organization_id"])
        op.create_index("ix_auditor_certificates_auditor_id", "auditor_certificates", ["auditor_id"])
        op.create_index("ix_auditor_certificates_stored_file_id", "auditor_certificates", ["stored_file_id"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing = set(inspector.get_table_names())
    if "auditor_certificates" in existing:
        op.drop_table("auditor_certificates")
    if "auditors" in existing:
        op.drop_table("auditors")
