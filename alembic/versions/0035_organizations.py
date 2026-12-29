"""More than one organisation: who runs it, whether it is on, whose rules and audit rows."""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0035_organizations"
down_revision: str | Sequence[str] | None = "0034_group_allowances"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Server defaults, so the previous version can still write these tables.
    op.add_column("organizations", sa.Column("disabled_at", sa.DateTime(timezone=True), nullable=True))
    for name in ("is_org_admin", "org_disabled"):
        op.add_column("members", sa.Column(name, sa.Boolean, nullable=False, server_default=sa.false()))
    op.create_index("idx_member_org", "members", ["org_id"])
    op.add_column(
        "join_rules", sa.Column("org_id", sa.String(26), nullable=False, server_default="default")
    )
    op.add_column("auth_audit_log", sa.Column("org_id", sa.String(26), nullable=True))
    op.create_index("idx_audit_org_time", "auth_audit_log", ["org_id", "created_at"])


def downgrade() -> None:
    op.drop_index("idx_audit_org_time", table_name="auth_audit_log")
    op.drop_column("auth_audit_log", "org_id")
    op.drop_column("join_rules", "org_id")
    op.drop_index("idx_member_org", table_name="members")
    op.drop_column("members", "org_disabled")
    op.drop_column("members", "is_org_admin")
    op.drop_column("organizations", "disabled_at")
