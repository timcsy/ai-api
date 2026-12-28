"""Budget enforcement: switch and limits (off by default), self-service top-ups."""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0029_budget_enforcement"
down_revision: str | Sequence[str] | None = "0028_annual_budget"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CONFIG = (
    sa.Column("enforce", sa.Boolean(), nullable=False, server_default=sa.false()),
    sa.Column("advanced_allowance_usd", sa.Numeric(10, 2), nullable=True),
    sa.Column("topup_max_usd", sa.Numeric(10, 2), nullable=True),
    sa.Column("topup_max_count", sa.Integer(), nullable=False, server_default="2"),
    sa.Column("topup_pool_percent", sa.Integer(), nullable=False, server_default="15"),
    sa.Column("member_daily_cap_usd", sa.Numeric(10, 2), nullable=True),
)
_DAYS = (
    sa.Column("advanced_limit_usd", sa.Numeric(14, 6), nullable=True),
    sa.Column("allowance_usd", sa.Numeric(14, 6), nullable=True),
    sa.Column("daily_cap_usd", sa.Numeric(14, 6), nullable=True),
    sa.Column("exhausted", sa.Boolean(), nullable=False, server_default=sa.false()),
)


def upgrade() -> None:
    for table, columns in (("budget_config", _CONFIG), ("budget_days", _DAYS)):
        for column in columns:
            op.add_column(table, column.copy())
    op.create_table(
        "budget_topups",
        sa.Column("id", sa.String(26), primary_key=True),
        sa.Column(
            "member_id", sa.String(26), sa.ForeignKey("members.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("month", sa.Date(), nullable=False),
        sa.Column("amount_usd", sa.Numeric(10, 2), nullable=False),
        sa.Column("purpose", sa.String(200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_budget_topups_month_member", "budget_topups", ["month", "member_id"])


def downgrade() -> None:
    op.drop_table("budget_topups")
    for table, columns in (("budget_days", _DAYS), ("budget_config", _CONFIG)):
        for column in reversed(columns):
            op.drop_column(table, column.name)
