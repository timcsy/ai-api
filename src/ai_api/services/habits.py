"""What one ordinary day of someone's own work would cost on each model (spec 062).

The only place that turns token prices into something comparable: the catalogue's
daily estimate and the budget's "same work on another model" both use `day_cost`.
"""
from __future__ import annotations

import statistics
import time
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ai_api.models import CallOutcome, CallRecord
from ai_api.services import pricing, spending

WINDOW_DAYS = 30
MIN_DAYS = 3  # fewer active days than this is not a habit yet
MIN_PEOPLE = 5  # fewer than this and "everybody" could point at somebody
CACHE_SECONDS = 3600


@dataclass(frozen=True)
class Day:
    input_tokens: int  # includes cached_tokens, as in call records
    cached_tokens: int
    output_tokens: int


# An ordinary day with a coding assistant: almost everything is the conversation
# being re-read from cache. Used until enough people have a history of their own.
GENERAL = Day(input_tokens=5_000_000, cached_tokens=4_900_000, output_tokens=30_000)

_everybody: tuple[float, Day] | None = None


def reset_cache() -> None:
    global _everybody
    _everybody = None


def day_cost(day: Day, price: Mapping[str, str] | None) -> Decimal | None:
    """None when the model is unpriced, free, or not billed by token."""
    if price is None or price.get("price_unit"):
        return None
    cached = price.get("cached_input_per_1k")
    cost = pricing.calculate_cost(
        price=pricing.Price(
            input_per_1k=Decimal(price["input_per_1k"]),
            output_per_1k=Decimal(price["output_per_1k"]),
            cached_input_per_1k=None if cached is None else Decimal(cached),
            provider="",
            model="",
            effective_from=datetime.min.replace(tzinfo=UTC),
        ),
        prompt_tokens=day.input_tokens,
        cached_tokens=day.cached_tokens,
        completion_tokens=day.output_tokens,
    )
    return cost or None


def times_as_costly(
    price: Mapping[str, str] | None, base: Mapping[str, str] | None
) -> float | None:
    a, b = day_cost(GENERAL, price), day_cost(GENERAL, base)
    return None if a is None or b is None else float(a / b)


def median_day(days: Sequence[Day]) -> Day:
    return Day(
        int(statistics.median(d.input_tokens for d in days)),
        int(statistics.median(d.cached_tokens for d in days)),
        int(statistics.median(d.output_tokens for d in days)),
    )


async def _active_days(db: AsyncSession, member_id: str | None = None) -> dict[str, list[Day]]:
    """Each person's finished days with text generated; services and embeddings left out."""
    today = spending.local_day_start(spending.utcnow())
    day = spending.local_day(db)
    stmt = (
        select(
            CallRecord.member_id,
            func.sum(CallRecord.prompt_tokens),
            func.sum(func.coalesce(CallRecord.cached_tokens, 0)),
            func.sum(CallRecord.completion_tokens),
        )
        .where(
            CallRecord.member_id == member_id if member_id else CallRecord.member_id.is_not(None),
            CallRecord.allowance_source.in_(("personal", "group")),
            CallRecord.outcome == CallOutcome.success,
            CallRecord.completion_tokens > 0,
            CallRecord.prompt_tokens > 0,
            CallRecord.started_at >= (today - timedelta(days=WINDOW_DAYS)).astimezone(UTC),
            CallRecord.started_at < today.astimezone(UTC),
        )
        .group_by(CallRecord.member_id, day)
    )
    out: dict[str, list[Day]] = defaultdict(list)
    for who, prompt, cached, output in await db.execute(stmt):
        out[who].append(Day(int(prompt), int(cached), int(output)))
    return out


async def _everybodys_day(db: AsyncSession) -> Day:
    global _everybody
    if _everybody is None or time.monotonic() - _everybody[0] > CACHE_SECONDS:
        people = [median_day(d) for d in (await _active_days(db)).values() if len(d) >= MIN_DAYS]
        _everybody = (
            time.monotonic(),
            median_day(people) if len(people) >= MIN_PEOPLE else GENERAL,
        )
    return _everybody[1]


async def typical_day(db: AsyncSession, member_id: str) -> tuple[Literal["own", "typical"], Day]:
    mine = (await _active_days(db, member_id)).get(member_id, [])
    if len(mine) >= MIN_DAYS:
        return "own", median_day(mine)
    return "typical", await _everybodys_day(db)
