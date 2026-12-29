"""Member ORM model — represents an authenticated user or external service."""
from __future__ import annotations

import enum
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    ColumnElement,
    DateTime,
    Enum,
    Index,
    String,
    Text,
    and_,
    false,
    or_,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ai_api.db import Base
from ai_api.models.organization import DEFAULT_ORG_ID

if TYPE_CHECKING:
    from ai_api.models.allocation import Allocation
    from ai_api.models.credential import Credential
    from ai_api.models.session import Session


class MemberProvider(enum.StrEnum):
    google_oidc = "google_oidc"
    local_password = "local_password"
    external = "external"


class MemberStatus(enum.StrEnum):
    active = "active"
    disabled = "disabled"


class Member(Base):
    __tablename__ = "members"

    id: Mapped[str] = mapped_column(String(26), primary_key=True)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    provider: Mapped[MemberProvider] = mapped_column(
        Enum(MemberProvider, native_enum=False, length=32), nullable=False
    )
    external_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    display_name: Mapped[str] = mapped_column(String(256), nullable=False)
    status: Mapped[MemberStatus] = mapped_column(
        Enum(MemberStatus, native_enum=False, length=16),
        nullable=False,
        default=MemberStatus.active,
    )
    password_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    # Phase 3b.2: admin role flag (c-β additive — session-based admin OR X-Admin-Token)
    is_admin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    org_id: Mapped[str] = mapped_column(
        String(26), nullable=False, default=DEFAULT_ORG_ID, server_default=DEFAULT_ORG_ID
    )

    # Runs this person's own organisation: its people, groups, rules and usage.
    is_org_admin: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    # A copy of "the organisation is switched off", kept by OrganizationService, so
    # that checking an account needs no second query on every call.
    org_disabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )

    # Made with a join code: no email, and it stops at `expires_at`, when the last of
    # its groups ends (kept up to date by GroupService).
    is_temporary: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    @property
    def usable(self) -> bool:
        """Whether this account may sign in and call models right now. Every place
        that lets someone in asks this or `usable_now`, never `status` alone."""
        end = self.expires_at
        if end is not None and end.tzinfo is None:
            end = end.replace(tzinfo=UTC)
        return (
            self.status == MemberStatus.active
            and not self.org_disabled
            and (end is None or end > datetime.now(UTC))
        )

    @classmethod
    def usable_now(cls) -> ColumnElement[bool]:
        return and_(
            cls.status == MemberStatus.active,
            cls.org_disabled.is_(False),
            or_(cls.expires_at.is_(None), cls.expires_at > datetime.now(UTC)),
        )

    allocations: Mapped[list[Allocation]] = relationship(back_populates="member")
    # Phase 20: member-owned application keys (scoped to a set of allocations).
    credentials: Mapped[list[Credential]] = relationship(
        back_populates="member", cascade="all, delete-orphan"
    )
    sessions: Mapped[list[Session]] = relationship(
        back_populates="member", cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index("idx_member_email", "email", unique=True),
        Index("idx_member_provider_external", "provider", "external_id"),
        Index("idx_member_status", "status"),
        Index("idx_member_org", "org_id"),
    )
