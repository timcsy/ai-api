"""Which organisation a new account belongs to, and models kept to some (additions only)."""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0037_org_rules"
down_revision: str | Sequence[str] | None = "0036_organization_limits"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TIME = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "org_rules",
        sa.Column("id", sa.String(26), primary_key=True),
        sa.Column(
            "org_id", sa.String(26), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("conditions", sa.JSON, nullable=False),
        sa.Column("position", sa.Integer, nullable=False),
        sa.Column("created_at", _TIME, nullable=False),
        sa.Column("created_by", sa.String(64), nullable=False),
    )
    op.add_column("model_catalog", sa.Column("org_ids", sa.JSON, nullable=True))


def downgrade() -> None:
    op.drop_column("model_catalog", "org_ids")
    op.drop_table("org_rules")
