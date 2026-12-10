"""add dashboard_kpi_configs table for dynamic KPI catalog and saved filter cards

Revision ID: 0008_dashboard_kpi_configs
Revises: 0007_capa_v2_schema
Create Date: 2026-12-10
"""

from alembic import op
import sqlalchemy as sa

revision = "0008_dashboard_kpi_configs"
down_revision = "0007_capa_v2_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "dashboard_kpi_configs" not in existing_tables:
        op.create_table(
            "dashboard_kpi_configs",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id"), nullable=False),
            sa.Column("metric_key", sa.String(64), nullable=False),
            sa.Column("custom_title_ar", sa.String(200), nullable=False, server_default=""),
            sa.Column("custom_title_en", sa.String(200), nullable=False, server_default=""),
            sa.Column("is_visible", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("display_order", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("green_threshold", sa.Float(), nullable=True),
            sa.Column("yellow_threshold", sa.Float(), nullable=True),
            sa.Column("filters_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("updated_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_dashboard_kpi_configs_organization_id", "dashboard_kpi_configs", ["organization_id"])
        op.create_index("ix_dashboard_kpi_configs_metric_key", "dashboard_kpi_configs", ["metric_key"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "dashboard_kpi_configs" in existing_tables:
        op.drop_index("ix_dashboard_kpi_configs_metric_key", table_name="dashboard_kpi_configs")
        op.drop_index("ix_dashboard_kpi_configs_organization_id", table_name="dashboard_kpi_configs")
        op.drop_table("dashboard_kpi_configs")
