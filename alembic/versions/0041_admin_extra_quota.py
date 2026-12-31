"""Extra quota that an admin gave, next to what members take themselves. One new column."""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0041_admin_extra_quota"
down_revision: str | Sequence[str] | None = "0040_suppliers"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "budget_topups", sa.Column("by_admin", sa.Boolean(), nullable=False, server_default=sa.false())
    )


def downgrade() -> None:
    op.drop_column("budget_topups", "by_admin")
