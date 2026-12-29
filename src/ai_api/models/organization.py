"""Organization (spec 061): the outermost owner of members, keys and calls."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from ai_api.db import Base

DEFAULT_ORG_ID = "default"


class Organization(Base):
    __tablename__ = "organizations"

    id: Mapped[str] = mapped_column(String(26), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    # Set → its members can neither sign in nor call models (see Member.org_disabled).
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Of the platform's annual budget. None → no limit of its own: it shares the platform's.
    limit_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    # "everyday": ordinary members keep everyday models; "stop": nothing works.
    when_used_up: Mapped[str] = mapped_column(
        String(16), nullable=False, default="everyday", server_default="everyday"
    )
    # Per member and month, set by its own admins. None → the platform's.
    member_quota_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class OrgRule(Base):
    """New accounts whose verified email fits belong to this organisation. Lowest position first."""

    __tablename__ = "org_rules"

    id: Mapped[str] = mapped_column(String(26), primary_key=True)
    org_id: Mapped[str] = mapped_column(
        String(26), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    conditions: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by: Mapped[str] = mapped_column(String(64), nullable=False)
