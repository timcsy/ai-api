"""What each person may use a month while no annual budget is in force. One new column."""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0042_fallback_quota"
down_revision: str | Sequence[str] | None = "0041_admin_extra_quota"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("budget_config", sa.Column("fallback_quota_usd", sa.Numeric(10, 2), nullable=True))


def downgrade() -> None:
    op.drop_column("budget_config", "fallback_quota_usd")
