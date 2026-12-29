"""What a key is for, when it expires, and whether disuse switched it off (additions only)."""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0031_key_lifetime"
down_revision: str | Sequence[str] | None = "0030_open_access"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("credentials", sa.Column("kind", sa.String(16), nullable=True))
    op.add_column("credentials", sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("credentials", sa.Column("disabled_at", sa.DateTime(timezone=True), nullable=True))
    # Keys handed out by the Codex sign-in, not keys that merely mention Codex.
    op.execute(
        """
        UPDATE credentials SET kind = 'own_device' WHERE id IN (
          SELECT credential_id FROM device_authorizations WHERE credential_id IS NOT NULL
        )
        """
    )


def downgrade() -> None:
    for column in ("disabled_at", "expires_at", "kind"):
        op.drop_column("credentials", column)
