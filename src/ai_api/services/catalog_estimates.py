"""Daily cost, share of the quota and how long it lasts, per model (spec 062)."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai_api.models import ModelCatalog
from ai_api.services import habits, model_kind, pricing, spending
from ai_api.services.access import AccessService


async def for_member(
    db: AsyncSession,
    member_id: str,
    *,
    position: tuple[Decimal, Decimal] | None,
    twd_per_usd: float | None,
) -> dict[str, Any]:
    now = spending.utcnow()
    basis, day = await habits.typical_day(db, member_id)
    slugs = await AccessService(db).models_for(member_id)
    models = (await db.execute(select(ModelCatalog).where(ModelCatalog.slug.in_(slugs)))).scalars()
    prices = await pricing.current_price_map(db, now)
    today = spending.local_day_start(now)
    month_days_left = (
        (spending.local_month_start(now) + timedelta(days=32)).replace(day=1) - today
    ).days

    out: dict[str, Any] = {}
    for m in models:
        # Only text generation has a "day of work" to compare; others show a unit price.
        # "unknown" includes models that only speak the Responses API.
        if model_kind.model_kind(m) not in ("chat", "unknown"):
            continue
        cost = habits.day_cost(day, pricing.price_for_slug(prices, m.provider, m.slug))
        if cost is None:
            continue
        percent = days_left = None
        if position is not None:
            quota, used = position
            percent = round(float(cost * 100 / quota), 1)
            days_left = int(max(quota - used, Decimal(0)) / cost)
        out[m.slug] = {
            "daily_usd": round(float(cost), 4),
            "percent_per_day": percent,
            "days_left": days_left,
            "enough_for_month": None if days_left is None else days_left >= month_days_left,
        }
    return {"basis": basis, "twd_per_usd": twd_per_usd, "models": out}
