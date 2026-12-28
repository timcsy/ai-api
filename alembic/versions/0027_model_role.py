"""Model role (everyday / advanced) and the default model for new installs.

Additive: model_catalog.role (NULL ⇒ not classified yet, treated as advanced) and
model_catalog.is_install_default (false everywhere ⇒ installs behave as before).
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0027_model_role"
down_revision: str | Sequence[str] | None = "0026_model_provider_credential"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("model_catalog", sa.Column("role", sa.String(16), nullable=True))
    op.add_column(
        "model_catalog",
        sa.Column("is_install_default", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("model_catalog", "is_install_default")
    op.drop_column("model_catalog", "role")
