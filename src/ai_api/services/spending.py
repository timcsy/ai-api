"""One member's own spending, by the local calendar (spec 058).

Built only from call records. Never returns anything that identifies another member.
"""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import Date, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from ai_api.models import CallRecord, ModelCatalog, SpendingAlert
from ai_api.services.usage import aggregate_usage, count_unpriced_calls

# Taiwan has no daylight saving; a fixed offset needs no tz database in the image.
LOCAL_TZ = timezone(timedelta(hours=8))


def utcnow() -> datetime:
    return datetime.now(UTC)


def local_day_start(now: datetime) -> datetime:
    return now.astimezone(LOCAL_TZ).replace(hour=0, minute=0, second=0, microsecond=0)


def local_month_start(now: datetime) -> datetime:
    return local_day_start(now).replace(day=1)


def local_midnight(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=LOCAL_TZ).astimezone(UTC)


def local_day(db: AsyncSession) -> ColumnElement[Any]:
    """The calendar day a call belongs to, for grouping."""
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        return cast(func.timezone("UTC", CallRecord.started_at) + timedelta(hours=8), Date)
    return func.date(CallRecord.started_at, "+8 hours")


def _percent(part: Decimal, whole: Decimal) -> int:
    return round(part * 100 / whole) if whole > 0 else 0


async def _todays_alert(db: AsyncSession, member_id: str, day: date) -> dict[str, Any] | None:
    row = (
        await db.execute(
            select(SpendingAlert, ModelCatalog.display_name)
            .outerjoin(ModelCatalog, ModelCatalog.slug == SpendingAlert.suggested_model)
            .where(SpendingAlert.member_id == member_id, SpendingAlert.day == day)
        )
    ).one_or_none()
    if row is None:
        return None
    alert, name = row
    return {
        "reasons": alert.reasons,
        "suggested_model": {
            "slug": alert.suggested_model,
            "display_name": name or alert.suggested_model,
        }
        if alert.suggested_model
        else None,
    }


async def member_spending(db: AsyncSession, member_id: str) -> dict[str, Any]:
    from ai_api.services import budget_gate, outlook, pace

    now = utcnow()
    month_start = local_month_start(now)
    month_from, day_from = month_start.astimezone(UTC), local_day_start(now).astimezone(UTC)

    items = await aggregate_usage(
        db, group_by="model", from_=month_from, to=now, member_id=member_id
    )
    today = await aggregate_usage(db, group_by="model", from_=day_from, to=now, member_id=member_id)
    mine = sum((i.total_cost_usd for i in items), Decimal(0))
    name_rows = await db.execute(
        select(ModelCatalog.slug, ModelCatalog.display_name).where(
            ModelCatalog.slug.in_([i.group_key for i in items])
        )
    )
    quota, position = await budget_gate.quota(db, member_id), await budget_gate.position(db, member_id)
    # What a group pays for may end on any day, so only a monthly quota is measured against the month.
    monthly = quota["status"] == "counting" and all(s["kind"] == "personal" for s in quota["sources"])
    names: dict[str, str] = {row.slug: row.display_name for row in name_rows}
    return {
        "today_usd": float(sum((i.total_cost_usd for i in today), Decimal(0))),
        "month_usd": float(mine),
        "month_start": month_start.isoformat(),
        "has_unpriced": await count_unpriced_calls(
            db, member_id=member_id, from_=month_from, to=now
        )
        > 0,
        "models": [
            {
                "model": i.group_key,
                "display_name": names.get(i.group_key),
                "cost_usd": float(i.total_cost_usd),
                "percent": _percent(i.total_cost_usd, mine),
                "call_count": i.call_count,
            }
            for i in sorted(items, key=lambda i: (-i.total_cost_usd, i.group_key))
        ],
        "alert": await _todays_alert(db, member_id, local_day_start(now).date()),
        "slowed": await pace.is_slowed(db, member_id),
        "quota": quota,
        "quota_usd": float(position[0]) if position else None,
        "outlook": await outlook.for_member(db, member_id, *position) if position and monthly else None,
        "twd_per_usd": await budget_gate.twd_per_usd(db),
    }
