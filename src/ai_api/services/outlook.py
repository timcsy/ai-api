"""Will this month's quota last at my recent pace, and the one thing that would help most.

Use comes in bursts, so nothing is predicted from fewer than three active days.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import UTC, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ai_api.models import CallOutcome, CallRecord
from ai_api.services import budget, people, spending
from ai_api.services.model_access import ModelAccessService

PACE_DAYS = 7
MIN_ACTIVE_DAYS = 3
LONG_CONTEXT_TOKENS = 100_000  # average input per call
MIN_TIMES_CHEAPER = 2


async def for_member(db: AsyncSession, member_id: str, size: Decimal, used: Decimal) -> dict[str, Any] | None:
    """None when there is too little to go on, or nothing left to last."""
    now = spending.utcnow()
    day = spending.local_day(db)
    rows = (
        await db.execute(
            select(day, CallRecord.model, func.sum(CallRecord.cost_usd), func.sum(CallRecord.prompt_tokens), func.count())
            .where(
                CallRecord.member_id == member_id,
                CallRecord.allowance_source.in_(("personal", "group")),
                CallRecord.outcome == CallOutcome.success,
                CallRecord.started_at >= (now - timedelta(days=PACE_DAYS)).astimezone(UTC),
            )
            .group_by(day, CallRecord.model)
        )
    ).all()
    cost: dict[str, Decimal] = defaultdict(Decimal)
    for _, model, usd, _, _ in rows:
        cost[model or ""] += Decimal(str(usd or 0))
    total = sum(cost.values(), Decimal(0))
    if used >= size or total <= 0 or len({r[0] for r in rows}) < MIN_ACTIVE_DAYS:
        return None

    today = spending.local_day_start(now).date()
    next_month = (today.replace(day=1) + timedelta(days=32)).replace(day=1)
    days = (size - used) * PACE_DAYS / total
    if days >= (next_month - today).days:
        return {"runs_out_on": None, "advice": None, "suggested_model": None}

    advice = suggested = None
    costs = await budget.model_costs(db, now)
    pricey = sum(
        (c for m, c in cost.items() if m not in costs.everyday and (costs.multiples.get(m) or 0) >= MIN_TIMES_CHEAPER),
        Decimal(0),
    )
    if pricey * 2 > total and costs.default is not None:
        me = (await people.by_ids(db, {member_id})).get(member_id)
        if me and await ModelAccessService(db).is_accessible(me, costs.default):
            advice, suggested = "expensive_model", costs.default.display_name
    if advice is None and sum(r[3] or 0 for r in rows) >= LONG_CONTEXT_TOKENS * sum(r[4] for r in rows):
        advice = "long_context"
    return {"runs_out_on": (today + timedelta(days=int(days))).isoformat(), "advice": advice, "suggested_model": suggested}
