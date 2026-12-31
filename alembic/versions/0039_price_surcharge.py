"""When a call costs more than the listed price. One new column, no row is touched."""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0039_price_surcharge"
down_revision: str | Sequence[str] | None = "0038_mark_unused_tables"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("price_list", sa.Column("surcharge", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("price_list", "surcharge")
