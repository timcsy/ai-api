"""Join codes, temporary accounts, and which group paid for a call (additions only)."""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0034_group_allowances"
down_revision: str | Sequence[str] | None = "0033_groups"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TIME = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "join_codes",
        sa.Column("id", sa.String(26), primary_key=True),
        sa.Column(
            "group_id", sa.String(26), sa.ForeignKey("groups.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("code_enc", sa.LargeBinary, nullable=False),
        sa.Column("max_uses", sa.Integer, nullable=False),
        sa.Column("uses", sa.Integer, nullable=False, server_default="0"),
        sa.Column("expires_at", _TIME, nullable=False),
        sa.Column("disabled_at", _TIME, nullable=True),
        sa.Column("created_at", _TIME, nullable=False),
        sa.Column("created_by", sa.String(64), nullable=False),
        sa.UniqueConstraint("code_hash", name="uq_join_codes_hash"),
    )
    op.create_index("idx_join_codes_group", "join_codes", ["group_id"])
    # A server default, so the previous version can still create members.
    op.add_column(
        "members", sa.Column("is_temporary", sa.Boolean, nullable=False, server_default=sa.false())
    )
    op.add_column("members", sa.Column("expires_at", _TIME, nullable=True))
    op.add_column("call_records", sa.Column("allowance_id", sa.String(26), nullable=True))
    op.create_index("idx_callrecord_allowance", "call_records", ["allowance_id", "member_id"])


def downgrade() -> None:
    op.drop_index("idx_callrecord_allowance", table_name="call_records")
    op.drop_column("call_records", "allowance_id")
    op.drop_column("members", "expires_at")
    op.drop_column("members", "is_temporary")
    op.drop_index("idx_join_codes_group", table_name="join_codes")
    op.drop_table("join_codes")
