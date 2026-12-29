"""Mark tables nothing uses with a prefix. Names only: no row is touched.

The maintainer decided on 2026-12-29 to keep them until they say otherwise.
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0038_mark_unused_tables"
down_revision: str | Sequence[str] | None = "0037_org_rules"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UNUSED = (
    "anomaly_config",
    "member_tags",
    "pool_config",
    "rebalance_log",
    "self_service_reclaim_locks",
    "source_restrictions",
    "tag_rules",
)


def upgrade() -> None:
    for name in UNUSED:
        op.rename_table(name, f"unused_{name}")


def downgrade() -> None:
    for name in UNUSED:
        op.rename_table(f"unused_{name}", name)
