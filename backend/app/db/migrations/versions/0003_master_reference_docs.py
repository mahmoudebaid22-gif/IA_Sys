"""add reference_documents table and factory/department master metadata columns

Revision ID: 0003_master_reference_docs
Revises: 0002_sessions_reopen_outbox
Create Date: 2026-12-07
"""

from alembic import op
import sqlalchemy as sa

revision = "0003_master_reference_docs"
down_revision = "0002_sessions_reopen_outbox"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "factories" in existing_tables:
        fac_cols = {c["name"] for c in inspector.get_columns("factories")}
        if "name_en" not in fac_cols:
            op.add_column("factories", sa.Column("name_en", sa.String(200), nullable=False, server_default=""))
        if "notes" not in fac_cols:
            op.add_column("factories", sa.Column("notes", sa.Text(), nullable=False, server_default=""))

    if "departments" in existing_tables:
        dept_cols = {c["name"] for c in inspector.get_columns("departments")}
        if "manager_name" not in dept_cols:
            op.add_column("departments", sa.Column("manager_name", sa.String(200), nullable=False, server_default=""))
        if "manager_email" not in dept_cols:
            op.add_column("departments", sa.Column("manager_email", sa.String(200), nullable=False, server_default=""))

    if "reference_documents" not in existing_tables:
        op.create_table(
            "reference_documents",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id"), nullable=False),
            sa.Column("factory_id", sa.Integer(), sa.ForeignKey("factories.id"), nullable=False),
            sa.Column("department_id", sa.Integer(), sa.ForeignKey("departments.id"), nullable=False),
            sa.Column("doc_code", sa.String(120), nullable=False),
            sa.Column("doc_title", sa.String(300), nullable=False),
            sa.Column("issue_no", sa.String(32), nullable=False, server_default="1"),
            sa.Column("rev_no", sa.String(32), nullable=False, server_default="0"),
            sa.Column("status", sa.String(32), nullable=False, server_default="active"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("factory_id", "department_id", "doc_code", name="uq_refdoc_dept_code"),
        )
        op.create_index("ix_reference_documents_organization_id", "reference_documents", ["organization_id"])
        op.create_index("ix_reference_documents_factory_id", "reference_documents", ["factory_id"])
        op.create_index("ix_reference_documents_department_id", "reference_documents", ["department_id"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "reference_documents" in existing_tables:
        op.drop_table("reference_documents")

    if "departments" in existing_tables:
        dept_cols = {c["name"] for c in inspector.get_columns("departments")}
        with op.batch_alter_table("departments") as batch_op:
            if "manager_email" in dept_cols:
                batch_op.drop_column("manager_email")
            if "manager_name" in dept_cols:
                batch_op.drop_column("manager_name")

    if "factories" in existing_tables:
        fac_cols = {c["name"] for c in inspector.get_columns("factories")}
        with op.batch_alter_table("factories") as batch_op:
            if "notes" in fac_cols:
                batch_op.drop_column("notes")
            if "name_en" in fac_cols:
                batch_op.drop_column("name_en")
