"""CallRecord ORM model — one row per proxy call (success or reject)."""
from __future__ import annotations

import enum
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from ai_api.db import Base


class CallOutcome(enum.StrEnum):
    success = "success"
    rejected_unauthenticated = "rejected_unauthenticated"
    rejected_revoked = "rejected_revoked"
    rejected_model_mismatch = "rejected_model_mismatch"
    rejected_provider = "rejected_provider"
    rejected_quarantined = "rejected_quarantined"
    rejected_paused = "rejected_paused"
    rejected_quota_exceeded = "rejected_quota_exceeded"
    rejected_cost_quota_exceeded = "rejected_cost_quota_exceeded"
    rejected_budget = "rejected_budget"
    rejected_too_fast = "rejected_too_fast"
    rejected_model_forbidden = "rejected_model_forbidden"
    rejected_model_unsupported = "rejected_model_unsupported"
    rejected_response_forbidden = "rejected_response_forbidden"
    rejected_response_not_found = "rejected_response_not_found"
    # Provider returned a 4xx meaning the CLIENT's request was invalid (e.g. too
    # many images, bad params) — distinct from upstream_error (a real upstream/
    # gateway failure) so it is surfaced as a 4xx and kept OUT of the upstream
    # error-burst health signal. VARCHAR enum (native_enum=False) → no migration.
    upstream_invalid_request = "upstream_invalid_request"
    upstream_error = "upstream_error"
    gateway_error = "gateway_error"


class CallRecord(Base):
    __tablename__ = "call_records"

    id: Mapped[str] = mapped_column(String(26), primary_key=True)
    request_id: Mapped[str] = mapped_column(String(64), nullable=False)
    allocation_id: Mapped[str | None] = mapped_column(
        String(26), ForeignKey("allocations.id", ondelete="SET NULL"), nullable=True
    )
    subject: Mapped[str | None] = mapped_column(String(256), nullable=True)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status_code: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    outcome: Mapped[CallOutcome] = mapped_column(
        Enum(CallOutcome, native_enum=False, length=32), nullable=False
    )
    prompt_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    completion_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Phase 11: Responses API token breakdown. reasoning_tokens is a subset of
    # completion/output tokens (kept for analytics; not double-counted in billing).
    # cached_tokens is a subset of prompt/input tokens (billed at a discount).
    reasoning_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cached_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Phase 3a: point-in-time cost. NULL when no PriceList match was found.
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 6), nullable=True)
    # Phase 29 ②: non-token metering. unit NULL ⇒ token (use *_tokens columns).
    # For non-token calls (e.g. OCR) unit="page" + quantity=pages; token cols NULL.
    quantity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    unit: Mapped[str | None] = mapped_column(String(16), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Spec 061: who, with which key, from which allowance. Plain ids, so deleting a
    # member or key never rewrites history. NULL = not attributable, or (key) unknown.
    org_id: Mapped[str | None] = mapped_column(String(26), nullable=True)
    member_id: Mapped[str | None] = mapped_column(String(26), nullable=True)
    credential_id: Mapped[str | None] = mapped_column(String(26), nullable=True)
    # Who was paid for it (spec 070).
    supplier_id: Mapped[str | None] = mapped_column(String(26), nullable=True)
    allowance_source: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # The group that paid, when the source is "group" (spec 063).
    allowance_id: Mapped[str | None] = mapped_column(String(26), nullable=True)

    __table_args__ = (
        Index("idx_callrecord_allocation_time", "allocation_id", "started_at"),
        Index("idx_callrecord_outcome_time", "outcome", "started_at"),
        Index("idx_callrecord_member_time", "member_id", "started_at"),
        Index("idx_callrecord_org_time", "org_id", "started_at"),
        Index("idx_callrecord_supplier_time", "supplier_id", "started_at"),
        Index("idx_callrecord_allowance", "allowance_id", "member_id"),
    )
