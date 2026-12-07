"""add audit_plan_items table and CAPA due_date/VoE columns

Revision ID: 0004_plan_items_capa_voe
Revises: 0003_master_reference_docs
Create Date: 2026-12-07
"""

from alembic import op
import sqlalchemy as sa

revision = "0004_plan_items_capa_voe"
down_revision = "0003_master_reference_docs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "audit_plan_items" not in existing_tables:
        op.create_table(
            "audit_plan_items",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id"), nullable=False),
            sa.Column("plan_id", sa.Integer(), sa.ForeignKey("audit_plans.id"), nullable=False),
            sa.Column("factory_id", sa.Integer(), sa.ForeignKey("factories.id"), nullable=False),
            sa.Column("department_id", sa.Integer(), sa.ForeignKey("departments.id"), nullable=False),
            sa.Column("auditor_name", sa.String(200), nullable=False, server_default=""),
            sa.Column("auditor_dept", sa.String(200), nullable=False, server_default=""),
            sa.Column("audit_number", sa.String(64), nullable=False, server_default=""),
            sa.Column("planned_date", sa.String(20), nullable=False, server_default=""),
            sa.Column("actual_date", sa.String(20), nullable=False, server_default=""),
            sa.Column("status", sa.String(32), nullable=False, server_default="PLANNED"),
            sa.Column("linked_audit_id", sa.Integer(), sa.ForeignKey("audits.id"), nullable=True),
            sa.Column("notes", sa.Text(), nullable=False, server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_audit_plan_items_organization_id", "audit_plan_items", ["organization_id"])
        op.create_index("ix_audit_plan_items_plan_id", "audit_plan_items", ["plan_id"])
        op.create_index("ix_audit_plan_items_factory_id", "audit_plan_items", ["factory_id"])
        op.create_index("ix_audit_plan_items_department_id", "audit_plan_items", ["department_id"])
        op.create_index("ix_audit_plan_items_linked_audit_id", "audit_plan_items", ["linked_audit_id"])

    if "capa_actions" in existing_tables:
        capa_cols = {c["name"] for c in inspector.get_columns("capa_actions")}
        if "responsible_person" not in capa_cols:
            op.add_column("capa_actions", sa.Column("responsible_person", sa.String(200), nullable=False, server_default=""))
        if "due_date" not in capa_cols:
            op.add_column("capa_actions", sa.Column("due_date", sa.String(20), nullable=False, server_default=""))
        if "voe_status" not in capa_cols:
            op.add_column("capa_actions", sa.Column("voe_status", sa.String(32), nullable=False, server_default="PENDING"))
        if "voe_notes" not in capa_cols:
            op.add_column("capa_actions", sa.Column("voe_notes", sa.Text(), nullable=False, server_default=""))
        if "voe_verified_by_user_id" not in capa_cols:
            if bind.dialect.name == "sqlite":
                op.add_column("capa_actions", sa.Column("voe_verified_by_user_id", sa.Integer(), nullable=True))
            else:
                op.add_column(
                    "capa_actions",
                    sa.Column("voe_verified_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
                )
        if "voe_verified_at" not in capa_cols:
            op.add_column("capa_actions", sa.Column("voe_verified_at", sa.DateTime(timezone=True), nullable=True))
        if "closed_at" not in capa_cols:
            op.add_column("capa_actions", sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "audit_plan_items" in existing_tables:
        op.drop_table("audit_plan_items")

    if "capa_actions" in existing_tables:
        capa_cols = {c["name"] for c in inspector.get_columns("capa_actions")}
        with op.batch_alter_table("capa_actions") as batch_op:
            for col in (
                "closed_at",
                "voe_verified_at",
                "voe_verified_by_user_id",
                "voe_notes",
                "voe_status",
                "due_date",
                "responsible_person",
            ):
                if col in capa_cols:
                    batch_op.drop_column(col)
