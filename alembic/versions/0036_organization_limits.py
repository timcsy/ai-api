"""What an organisation may spend, and what happens after that (additions only)."""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0036_organization_limits"
down_revision: str | Sequence[str] | None = "0035_organizations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("organizations", sa.Column("limit_usd", sa.Numeric(12, 4), nullable=True))
    op.add_column(
        "organizations",
        sa.Column("when_used_up", sa.String(16), nullable=False, server_default="everyday"),
    )
    op.add_column("organizations", sa.Column("member_quota_usd", sa.Numeric(12, 4), nullable=True))
    op.create_index("idx_callrecord_org_time", "call_records", ["org_id", "started_at"])


def downgrade() -> None:
    op.drop_index("idx_callrecord_org_time", table_name="call_records")
    for name in ("member_quota_usd", "when_used_up", "limit_usd"):
        op.drop_column("organizations", name)
