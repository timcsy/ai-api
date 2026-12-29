"""Groups (spec 063): a set of people, optionally with a period, an allowance and managers."""
from __future__ import annotations

import enum
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column

from ai_api.db import Base
from ai_api.models.organization import DEFAULT_ORG_ID


class JoinedBy(enum.StrEnum):
    manual = "manual"
    rule = "rule"
    code = "code"
    tag = "tag"  # converted from a tag in 0033


class Group(Base):
    __tablename__ = "groups"
    __table_args__ = (UniqueConstraint("org_id", "name", name="uq_groups_org_name"),)

    id: Mapped[str] = mapped_column(String(26), primary_key=True)
    org_id: Mapped[str] = mapped_column(String(26), nullable=False, default=DEFAULT_ORG_ID)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    total_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    share_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    # Members of this group may open groups of their own, within these limits.
    open_max_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    open_max_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    opened_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by: Mapped[str] = mapped_column(String(64), nullable=False)


class GroupMember(Base):
    """A row with `removed_at` says: taken out by hand, rules must not add them back."""

    __tablename__ = "group_members"
    __table_args__ = (Index("idx_group_members_member", "member_id"),)

    group_id: Mapped[str] = mapped_column(
        String(26), ForeignKey("groups.id", ondelete="CASCADE"), primary_key=True
    )
    member_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("members.id", ondelete="CASCADE"), primary_key=True
    )
    is_manager: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    source_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    share_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    added_by: Mapped[str] = mapped_column(String(64), nullable=False)
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    removed_by: Mapped[str | None] = mapped_column(String(64), nullable=True)


class JoinCode(Base):
    """Lets whoever has it join one group. The code itself is only kept encrypted."""

    __tablename__ = "join_codes"
    __table_args__ = (
        UniqueConstraint("code_hash", name="uq_join_codes_hash"),
        Index("idx_join_codes_group", "group_id"),
    )

    id: Mapped[str] = mapped_column(String(26), primary_key=True)
    group_id: Mapped[str] = mapped_column(
        String(26), ForeignKey("groups.id", ondelete="CASCADE"), nullable=False
    )
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    code_enc: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    max_uses: Mapped[int] = mapped_column(Integer, nullable=False)
    uses: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by: Mapped[str] = mapped_column(String(64), nullable=False)


class JoinRule(Base):
    """Every enabled rule whose conditions all hold adds its groups, at each sign-in."""

    __tablename__ = "join_rules"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    # Its groups are of this organisation, and it only looks at people of it.
    org_id: Mapped[str] = mapped_column(
        String(26), nullable=False, default=DEFAULT_ORG_ID, server_default=DEFAULT_ORG_ID
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    conditions: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    group_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    description: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
