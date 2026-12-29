"""Organizations, and who/which key/which allowance on every call (additions only)."""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0030_open_access"
down_revision: str | Sequence[str] | None = "0029_budget_enforcement"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    orgs = op.create_table(
        "organizations",
        sa.Column("id", sa.String(26), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.execute(orgs.insert().values(id="default", name="預設組織", created_at=sa.func.now()))
    # A server default, so the previous version can still insert members. No foreign
    # key: SQLite cannot add one to an existing table, and orgs are never deleted yet.
    op.add_column(
        "members", sa.Column("org_id", sa.String(26), nullable=False, server_default="default")
    )
    for column in ("org_id", "member_id", "credential_id"):
        op.add_column("call_records", sa.Column(column, sa.String(26), nullable=True))
    op.add_column("call_records", sa.Column("allowance_source", sa.String(16), nullable=True))
    op.execute(
        """
        UPDATE call_records SET
          org_id = 'default',
          member_id = (SELECT a.member_id FROM allocations a WHERE a.id = call_records.allocation_id),
          allowance_source = (SELECT CASE WHEN a.is_service_allocation THEN 'service' ELSE 'personal' END
                              FROM allocations a WHERE a.id = call_records.allocation_id)
        WHERE allocation_id IS NOT NULL
        """
    )
    op.create_index("idx_callrecord_member_time", "call_records", ["member_id", "started_at"])


def downgrade() -> None:
    op.drop_index("idx_callrecord_member_time", "call_records")
    for column in ("allowance_source", "credential_id", "member_id", "org_id"):
        op.drop_column("call_records", column)
    op.drop_column("members", "org_id")
    op.drop_table("organizations")
