"""Groups replace tags. Additions only: the tag tables and columns stay readable by the previous version."""
from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

import sqlalchemy as sa
from ulid import ULID

from alembic import op

revision: str = "0033_groups"
down_revision: str | Sequence[str] | None = "0032_monthly_quota"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ORG = "default"
_TIME = sa.DateTime(timezone=True)
_USD = sa.Numeric(12, 4)

groups = sa.table(
    "groups",
    *(sa.column(c) for c in ("id", "org_id", "name", "created_by")),
    sa.column("created_at", _TIME),
)
members = sa.table(
    "group_members",
    *(sa.column(c) for c in ("group_id", "member_id", "source", "source_id", "added_by")),
    sa.column("is_manager", sa.Boolean),
    sa.column("added_at", _TIME),
)
rules = sa.table(
    "join_rules",
    *(sa.column(c) for c in ("id", "name", "created_by")),
    sa.column("conditions", sa.JSON),
    sa.column("group_ids", sa.JSON),
    sa.column("enabled", sa.Boolean),
    sa.column("created_at", _TIME),
    sa.column("updated_at", _TIME),
)
catalog = sa.table(
    "model_catalog",
    sa.column("slug"),
    *(sa.column(c, sa.JSON) for c in ("allowed_tags", "denied_tags", "allowed_groups", "denied_groups")),
)
member_tags = sa.table(
    "member_tags",
    *(sa.column(c) for c in ("member_id", "tag", "added_by", "rule_id")),
    sa.column("added_at", _TIME),
)
tag_rules = sa.table(
    "tag_rules",
    *(sa.column(c) for c in ("id", "matcher_type", "pattern", "tag", "created_by", "order_index")),
    sa.column("enabled", sa.Boolean),
    sa.column("created_at", _TIME),
)

# Old matcher → new condition. `always` has no pattern.
_CONDITION = {
    "email_localpart_regex": "name_pattern",
    "identifier_regex": "login_pattern",
    "email_suffix": "email_suffix",
    "email_domain": "email_domain",
}


def _list(value: Any) -> list[str]:
    return list(json.loads(value) if isinstance(value, str) else value or [])


def convert(conn: sa.Connection) -> None:
    """Tags → groups of the same name. Safe to repeat."""
    now = datetime.now(UTC)
    old_rules = conn.execute(sa.select(tag_rules).order_by(tag_rules.c.order_index)).all()
    models = conn.execute(sa.select(catalog)).all()
    names = set(conn.execute(sa.select(member_tags.c.tag)).scalars()) | {r.tag for r in old_rules}
    for m in models:
        names |= {*_list(m.allowed_tags), *_list(m.denied_tags)}

    ids = dict(conn.execute(
        sa.select(groups.c.name, groups.c.id).where(groups.c.org_id == ORG)
    ).tuples().all())
    for name in sorted(names - ids.keys()):
        ids[name] = str(ULID())
        conn.execute(groups.insert().values(
            id=ids[name], org_id=ORG, name=name, created_at=now, created_by="tag-conversion"
        ))

    present = set(conn.execute(sa.select(members.c.group_id, members.c.member_id)).tuples().all())
    for t in conn.execute(sa.select(member_tags)).all():
        if (ids[t.tag], t.member_id) not in present:
            conn.execute(members.insert().values(
                group_id=ids[t.tag], member_id=t.member_id, is_manager=False,
                source="rule" if t.rule_id else "tag", source_id=t.rule_id,
                added_at=t.added_at, added_by=t.added_by,
            ))

    for m in models:
        for old, new in (("allowed_tags", "allowed_groups"), ("denied_tags", "denied_groups")):
            wanted = [ids[t] for t in _list(getattr(m, old))]
            if wanted and not _list(getattr(m, new)):
                conn.execute(catalog.update().where(catalog.c.slug == m.slug).values({new: wanted}))

    # First-match becomes every-match, so several live rules could change who joins
    # what: an admin has to look at the preview and switch those on.
    single = sum(bool(r.enabled) for r in old_rules) == 1
    done = set(conn.execute(sa.select(rules.c.id)).scalars())
    for r in old_rules:
        if r.id not in done:
            key = _CONDITION.get(r.matcher_type)
            conn.execute(rules.insert().values(
                id=r.id, name=r.tag, conditions={key: r.pattern} if key else {"everyone": True},
                group_ids=[ids[r.tag]], enabled=bool(r.enabled) and single,
                created_at=r.created_at, created_by=r.created_by, updated_at=now,
            ))


def upgrade() -> None:
    op.create_table(
        "groups",
        sa.Column("id", sa.String(26), primary_key=True),
        sa.Column("org_id", sa.String(26), nullable=False),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("note", sa.String(500), nullable=True),
        sa.Column("starts_at", _TIME, nullable=True),
        sa.Column("ends_at", _TIME, nullable=True),
        sa.Column("total_usd", _USD, nullable=True),
        sa.Column("share_usd", _USD, nullable=True),
        sa.Column("open_max_usd", _USD, nullable=True),
        sa.Column("open_max_count", sa.Integer, nullable=True),
        sa.Column("opened_by", sa.String(32), nullable=True),
        sa.Column("created_at", _TIME, nullable=False),
        sa.Column("created_by", sa.String(64), nullable=False),
        sa.UniqueConstraint("org_id", "name", name="uq_groups_org_name"),
    )
    op.create_table(
        "group_members",
        sa.Column(
            "group_id", sa.String(26), sa.ForeignKey("groups.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column(
            "member_id", sa.String(32), sa.ForeignKey("members.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("is_manager", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("source_id", sa.String(32), nullable=True),
        sa.Column("share_usd", _USD, nullable=True),
        sa.Column("added_at", _TIME, nullable=False),
        sa.Column("added_by", sa.String(64), nullable=False),
        sa.Column("removed_at", _TIME, nullable=True),
        sa.Column("removed_by", sa.String(64), nullable=True),
    )
    op.create_index("idx_group_members_member", "group_members", ["member_id"])
    op.create_table(
        "join_rules",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("conditions", sa.JSON, nullable=False),
        sa.Column("group_ids", sa.JSON, nullable=False),
        sa.Column("description", sa.String(1000), nullable=True),
        sa.Column("enabled", sa.Boolean, nullable=False),
        sa.Column("created_at", _TIME, nullable=False),
        sa.Column("created_by", sa.String(64), nullable=False),
        sa.Column("updated_at", _TIME, nullable=False),
    )
    # Server defaults, so the previous version can still insert models.
    for column in ("allowed_groups", "denied_groups"):
        op.add_column("model_catalog", sa.Column(column, sa.JSON, nullable=False, server_default="[]"))
    convert(op.get_bind())


def downgrade() -> None:
    for column in ("denied_groups", "allowed_groups"):
        op.drop_column("model_catalog", column)
    op.drop_table("join_rules")
    op.drop_table("group_members")
    op.drop_table("groups")
