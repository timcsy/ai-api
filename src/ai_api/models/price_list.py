"""PriceList ORM model — append-only point-in-time pricing for upstream calls."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import JSON, DateTime, Index, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ai_api.db import Base


class PriceList(Base):
    __tablename__ = "price_list"

    id: Mapped[str] = mapped_column(String(26), primary_key=True)
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    input_per_1k_tokens_usd: Mapped[Decimal] = mapped_column(Numeric(12, 8), nullable=False)
    output_per_1k_tokens_usd: Mapped[Decimal] = mapped_column(Numeric(12, 8), nullable=False)
    # Phase 11: discounted price for cached input tokens (Responses API prompt
    # caching). NULL → cached input is billed at the full input price.
    cached_input_per_1k_tokens_usd: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 8), nullable=True
    )
    # Phase 29 ②: non-token billing. price_unit NULL ⇒ token (use per-1k columns
    # above). For non-token models (e.g. OCR) price_unit="page" + per-unit price;
    # the token columns are then 0 (irrelevant for page-billed models).
    price_unit: Mapped[str | None] = mapped_column(String(16), nullable=True)
    price_per_unit_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 8), nullable=True)
    # When a call costs more than the prices above, as factors of them, e.g.
    # {"cache_write": "1.25", "long": {"over": 272000, "input": "2", "cached": "2", "output": "1.5"}}
    # "long" is for the whole call once its input has more tokens than "over".
    surcharge: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    source_note: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("provider", "model", "effective_from", name="uq_pricelist_pme"),
        Index("idx_pricelist_lookup", "provider", "model", "effective_from"),
    )
