"""RecordsService: persist + query CallRecord rows."""
from __future__ import annotations

import logging
from datetime import UTC, datetime
from decimal import Decimal
from typing import cast

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from ulid import ULID

from ai_api.models import Allocation, CallOutcome, CallRecord, Credential, Member
from ai_api.observability.logging import redact_string
from ai_api.services import group_allowance, spending

logger = logging.getLogger(__name__)


class RecordsService:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def record_call(
        self,
        *,
        request_id: str,
        allocation_id: str | None,
        subject: str | None,
        model: str | None,
        started_at: datetime,
        status_code: int,
        outcome: CallOutcome,
        prompt_tokens: int | None = None,
        completion_tokens: int | None = None,
        total_tokens: int | None = None,
        reasoning_tokens: int | None = None,
        cached_tokens: int | None = None,
        quantity: int | None = None,
        unit: str | None = None,
        error_message: str | None = None,
        cost_usd: Decimal | None = None,
        credential_id: str | None = None,
        supplier_id: str | None = None,
    ) -> CallRecord:
        member_id, org_id, source = await self._owner(credential_id, allocation_id)
        allowance_id = None
        if source == "personal" and member_id is not None and cost_usd:
            allowance_id = await self._paying_group(member_id)
        record = CallRecord(
            id=str(ULID()),
            request_id=request_id or "unknown",
            allocation_id=allocation_id,
            subject=subject,
            model=model,
            started_at=started_at,
            finished_at=datetime.now(UTC),
            status_code=status_code,
            outcome=outcome,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            reasoning_tokens=reasoning_tokens,
            cached_tokens=cached_tokens,
            quantity=quantity,
            unit=unit,
            cost_usd=cost_usd,
            error_message=redact_string(error_message) if error_message else None,
            org_id=org_id,
            member_id=member_id,
            credential_id=credential_id,
            supplier_id=supplier_id,
            allowance_source="group" if allowance_id else source,
            allowance_id=allowance_id,
        )
        self._s.add(record)
        await self._s.flush()
        return record

    async def _owner(
        self, credential_id: str | None, allocation_id: str | None
    ) -> tuple[str | None, str | None, str | None]:
        """(member, organization, allowance) a call belongs to; all None when anonymous."""
        source = member_id = None
        if allocation_id is not None:
            row = (
                await self._s.execute(
                    select(Allocation.member_id, Allocation.is_service_allocation).where(
                        Allocation.id == allocation_id
                    )
                )
            ).one_or_none()
            if row is not None:
                member_id = row.member_id
                source = "service" if row.is_service_allocation else "personal"
        elif credential_id is not None:
            member_id = await self._s.scalar(
                select(Credential.member_id).where(Credential.id == credential_id)
            )
        if member_id is None:
            return None, None, None
        org_id = await self._s.scalar(select(Member.org_id).where(Member.id == member_id))
        return member_id, org_id, source

    async def _paying_group(self, member_id: str) -> str | None:
        """Chosen when the cost is known. Never loses the record: falls back to personal."""
        try:
            async with self._s.begin_nested():
                pots = await group_allowance.of_member(self._s, member_id, spending.utcnow())
        except Exception:
            logger.exception("group allowance unavailable; recording as personal use")
            return None
        first = group_allowance.payer(pots)
        return first.group_id if first else None

    async def list_for_allocation(
        self,
        allocation_id: str,
        limit: int = 100,
        before: str | None = None,
    ) -> list[CallRecord]:
        stmt = (
            select(CallRecord)
            .where(CallRecord.allocation_id == allocation_id)
            .order_by(CallRecord.started_at.desc(), CallRecord.id.desc())
            .limit(limit)
        )
        if before:
            # Keyset cursor MUST match the sort key (started_at DESC, id DESC).
            # Filtering on `id` alone is wrong: ULIDs minted in the same
            # millisecond order by their random suffix, not by started_at, so an
            # `id < before` boundary returns a non-deterministic row count. Page
            # strictly *after* the pivot row in (started_at, id) order instead.
            pivot_started_at = (
                select(CallRecord.started_at).where(CallRecord.id == before).scalar_subquery()
            )
            stmt = stmt.where(
                or_(
                    CallRecord.started_at < pivot_started_at,
                    and_(
                        CallRecord.started_at == pivot_started_at,
                        CallRecord.id < before,
                    ),
                )
            )
        result = await self._s.execute(stmt)
        return cast(list[CallRecord], list(result.scalars().all()))

    async def list_records(
        self,
        *,
        member_id: str | None = None,
        allocation_id: str | None = None,
        subject: str | None = None,
        from_: datetime | None = None,
        to: datetime | None = None,
        outcome: str | None = None,
        limit: int = 100,
        before: str | None = None,
    ) -> list[CallRecord]:
        """Per-call records across allocations/members (admin, spec 056). Same
        keyset as list_for_allocation: (started_at DESC, id DESC)."""
        stmt = (
            select(CallRecord)
            .order_by(CallRecord.started_at.desc(), CallRecord.id.desc())
            .limit(limit)
        )
        if allocation_id is not None:
            stmt = stmt.where(CallRecord.allocation_id == allocation_id)
        if member_id is not None:
            member_alloc_ids = select(Allocation.id).where(Allocation.member_id == member_id)
            stmt = stmt.where(CallRecord.allocation_id.in_(member_alloc_ids))
        if subject is not None:
            stmt = stmt.where(CallRecord.subject == subject)
        if from_ is not None:
            stmt = stmt.where(CallRecord.started_at >= from_)
        if to is not None:
            stmt = stmt.where(CallRecord.started_at < to)
        if outcome is not None:
            stmt = stmt.where(CallRecord.outcome == outcome)
        if before:
            pivot = (
                select(CallRecord.started_at).where(CallRecord.id == before).scalar_subquery()
            )
            stmt = stmt.where(
                or_(
                    CallRecord.started_at < pivot,
                    and_(CallRecord.started_at == pivot, CallRecord.id < before),
                )
            )
        result = await self._s.execute(stmt)
        return cast(list[CallRecord], list(result.scalars().all()))
