"""Annual budget (spec 059): settings, one record per day, and member alerts."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column

from ai_api.db import Base


class BudgetConfig(Base):
    """Singleton (CHECK id = 1). No row means the school has not set a budget."""

    __tablename__ = "budget_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    twd_per_usd: Mapped[Decimal] = mapped_column(Numeric(8, 4), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    month_weights: Mapped[list[int]] = mapped_column(JSON, nullable=False)
    reserve_percent: Mapped[int] = mapped_column(Integer, nullable=False)
    borrow_percent: Mapped[int] = mapped_column(Integer, nullable=False)
    # NULL → worked out from recent usage.
    member_daily_alert_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    member_alerts_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Spec 060. Off: only computed and shown. NULL amounts → worked out from usage.
    enforce: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    advanced_allowance_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    topup_max_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    topup_max_count: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    topup_pool_percent: Mapped[int] = mapped_column(Integer, nullable=False, default=15)
    member_daily_cap_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    # Per person and month while no budget is in force. NULL → the built-in amount.
    fallback_quota_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)

    __table_args__ = (CheckConstraint("id = 1", name="ck_budget_config_singleton"),)


class BudgetDay(Base):
    """What the budget looked like on one (Taiwan) day. Counts only, never names."""

    __tablename__ = "budget_days"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    allotment_usd: Mapped[Decimal] = mapped_column(Numeric(14, 6), nullable=False)
    spent_usd: Mapped[Decimal] = mapped_column(Numeric(14, 6), nullable=False)
    forecast_usd: Mapped[Decimal | None] = mapped_column(Numeric(14, 6), nullable=True)
    would_affect: Mapped[int] = mapped_column(Integer, nullable=False)
    alerted_members: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Spec 062: what each member may use this month, all models. Never lower than
    # on an earlier day of the same month. NULL on older rows.
    quota_usd: Mapped[Decimal | None] = mapped_column(Numeric(14, 6), nullable=True)
    # Spec 060: read only by the previous version; both equal quota_usd now.
    advanced_limit_usd: Mapped[Decimal | None] = mapped_column(Numeric(14, 6), nullable=True)
    allowance_usd: Mapped[Decimal | None] = mapped_column(Numeric(14, 6), nullable=True)
    daily_cap_usd: Mapped[Decimal | None] = mapped_column(Numeric(14, 6), nullable=True)
    exhausted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class SpendingAlert(Base):
    """One member spent unusually much on one day. At most one per member per day."""

    __tablename__ = "spending_alerts"

    id: Mapped[str] = mapped_column(String(26), primary_key=True)
    member_id: Mapped[str] = mapped_column(
        String(26), ForeignKey("members.id", ondelete="CASCADE"), nullable=False
    )
    day: Mapped[date] = mapped_column(Date, nullable=False)
    today_usd: Mapped[Decimal] = mapped_column(Numeric(14, 6), nullable=False)
    reasons: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    suggested_model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    times_cheaper: Mapped[Decimal | None] = mapped_column(Numeric(8, 1), nullable=True)
    emailed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (UniqueConstraint("member_id", "day", name="uq_spending_alert_member_day"),)


class BudgetTopup(Base):
    """Extra quota for one month: a member took it, or an admin gave it."""

    __tablename__ = "budget_topups"

    id: Mapped[str] = mapped_column(String(26), primary_key=True)
    member_id: Mapped[str] = mapped_column(
        String(26), ForeignKey("members.id", ondelete="CASCADE"), nullable=False
    )
    month: Mapped[date] = mapped_column(Date, nullable=False)  # first day of the month
    amount_usd: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    purpose: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # Given by an admin: uses up neither the member's own turns nor the shared pool.
    by_admin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())

    __table_args__ = (Index("ix_budget_topups_month_member", "month", "member_id"),)
