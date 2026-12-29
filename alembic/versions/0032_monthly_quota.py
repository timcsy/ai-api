"""Each member's quota for the month, kept with the daily budget record (addition only)."""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0032_monthly_quota"
down_revision: str | Sequence[str] | None = "0031_key_lifetime"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("budget_days", sa.Column("quota_usd", sa.Numeric(14, 6), nullable=True))


def downgrade() -> None:
    op.drop_column("budget_days", "quota_usd")
