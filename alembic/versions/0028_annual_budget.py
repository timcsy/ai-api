"""Annual budget settings, daily shadow record, member spending alerts (new tables only)."""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0028_annual_budget"
down_revision: str | Sequence[str] | None = "0027_model_role"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "budget_config",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("total_amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("twd_per_usd", sa.Numeric(8, 4), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("month_weights", sa.JSON(), nullable=False),
        sa.Column("reserve_percent", sa.Integer(), nullable=False),
        sa.Column("borrow_percent", sa.Integer(), nullable=False),
        sa.Column("member_daily_alert_usd", sa.Numeric(10, 2), nullable=True),
        sa.Column("member_alerts_enabled", sa.Boolean(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(64), nullable=True),
        sa.CheckConstraint("id = 1", name="ck_budget_config_singleton"),
    )
    op.create_table(
        "budget_days",
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("allotment_usd", sa.Numeric(14, 6), nullable=False),
        sa.Column("spent_usd", sa.Numeric(14, 6), nullable=False),
        sa.Column("forecast_usd", sa.Numeric(14, 6), nullable=True),
        sa.Column("would_affect", sa.Integer(), nullable=False),
        sa.Column("alerted_members", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "spending_alerts",
        sa.Column("id", sa.String(26), primary_key=True),
        sa.Column(
            "member_id", sa.String(26), sa.ForeignKey("members.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("today_usd", sa.Numeric(14, 6), nullable=False),
        sa.Column("reasons", sa.JSON(), nullable=False),
        sa.Column("suggested_model", sa.String(128), nullable=True),
        sa.Column("times_cheaper", sa.Numeric(8, 1), nullable=True),
        sa.Column("emailed", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("member_id", "day", name="uq_spending_alert_member_day"),
    )


def downgrade() -> None:
    op.drop_table("spending_alerts")
    op.drop_table("budget_days")
    op.drop_table("budget_config")
