"""add CAPA v2 columns (owner_user_id, voe_due_date, implemented_at, reopen_count) and capa_action_items table

Revision ID: 0007_capa_v2_schema
Revises: 0006_audit_signature_history
Create Date: 2026-12-08
"""

from alembic import op
import sqlalchemy as sa

revision = "0007_capa_v2_schema"
down_revision = "0006_audit_signature_history"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "capa_actions" in existing_tables:
        capa_cols = {c["name"] for c in inspector.get_columns("capa_actions")}
        if "owner_user_id" not in capa_cols:
            if bind.dialect.name == "sqlite":
                op.add_column("capa_actions", sa.Column("owner_user_id", sa.Integer(), nullable=True))
            else:
                op.add_column(
                    "capa_actions",
                    sa.Column("owner_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
                )
            op.create_index("ix_capa_actions_owner_user_id", "capa_actions", ["owner_user_id"])
        if "voe_due_date" not in capa_cols:
            op.add_column("capa_actions", sa.Column("voe_due_date", sa.String(20), nullable=False, server_default=""))
        if "implemented_at" not in capa_cols:
            op.add_column("capa_actions", sa.Column("implemented_at", sa.DateTime(timezone=True), nullable=True))
        if "reopen_count" not in capa_cols:
            op.add_column("capa_actions", sa.Column("reopen_count", sa.Integer(), nullable=False, server_default="0"))

    if "capa_action_items" not in existing_tables:
        op.create_table(
            "capa_action_items",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id"), nullable=False),
            sa.Column("capa_id", sa.Integer(), sa.ForeignKey("capa_actions.id"), nullable=False),
            sa.Column("title", sa.String(300), nullable=False),
            sa.Column("assignee_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("due_date", sa.String(20), nullable=False, server_default=""),
            sa.Column("status", sa.String(32), nullable=False, server_default="OPEN"),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_capa_action_items_organization_id", "capa_action_items", ["organization_id"])
        op.create_index("ix_capa_action_items_capa_id", "capa_action_items", ["capa_id"])
        op.create_index("ix_capa_action_items_assignee_user_id", "capa_action_items", ["assignee_user_id"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "capa_action_items" in existing_tables:
        op.drop_table("capa_action_items")

    if "capa_actions" in existing_tables:
        capa_cols = {c["name"] for c in inspector.get_columns("capa_actions")}
        capa_indexes = {idx["name"] for idx in inspector.get_indexes("capa_actions")}
        if "ix_capa_actions_owner_user_id" in capa_indexes:
            op.drop_index("ix_capa_actions_owner_user_id", table_name="capa_actions")
        with op.batch_alter_table("capa_actions") as batch_op:
            for col in ("reopen_count", "implemented_at", "voe_due_date", "owner_user_id"):
                if col in capa_cols:
                    batch_op.drop_column(col)
