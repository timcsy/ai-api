"""Who we buy from, and the models they have (spec 070).

A supplier is one purchase: its money, its period and how it charges. Its keys are
`ProviderCredential`s; each key reaches some models. A catalogue entry is the name we
offer and points at one of those models.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, Date, DateTime, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ai_api.db import Base


class Supplier(Base):
    __tablename__ = "suppliers"

    id: Mapped[str] = mapped_column(String(26), primary_key=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    # NULL → not followed, and not part of the annual total.
    amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="TWD")
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Off: not in the annual total, and no model can be switched to it.
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Sells points instead of charging the public price in dollars.
    points_per_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    twd_per_point: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class SupplierModel(Base):
    __tablename__ = "supplier_models"

    id: Mapped[str] = mapped_column(String(26), primary_key=True)
    provider_credential_id: Mapped[str] = mapped_column(String(32), nullable=False)
    # As it is called there, after the kind of API: "openai/gpt-6.1-terra".
    upstream_model: Mapped[str] = mapped_column(String(160), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        UniqueConstraint("provider_credential_id", "upstream_model", name="uq_supplier_models_key_model"),
    )
