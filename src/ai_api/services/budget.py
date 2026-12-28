"""Annual budget in shadow mode (spec 059): settings, overview, hourly check.

Only reads spending and writes its own tables. Nothing here is called while a
model request is being served, so it cannot block or slow one down.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import Date, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from ai_api.auth import audit
from ai_api.models import (
    ActorType,
    Allocation,
    AuditEventType,
    BudgetConfig,
    BudgetDay,
    CallOutcome,
    CallRecord,
    ModelCatalog,
)
from ai_api.services import budget_math as bm
from ai_api.services import model_roles, pricing, spending

# Shown in the form until an admin changes them. Weights: winter and summer breaks.
SUGGESTED: dict[str, Any] = {
    "currency": "TWD",
    "twd_per_usd": 32.0,
    "month_weights": [100, 60, 100, 100, 100, 100, 50, 50, 100, 100, 100, 100],
    "reserve_percent": 10,
    "borrow_percent": 20,
    "member_daily_alert_usd": None,
    "member_alerts_enabled": True,
}
USAGE_DAYS = 60
MIN_ALERT_USD = Decimal(1)


@dataclass(frozen=True)
class ModelCosts:
    """Role and relative cost per model, from the one place that defines them."""

    default: ModelCatalog | None
    multiples: dict[str, float | None]
    everyday: frozenset[str]

    def as_everyday(self, model: str | None, cost: Decimal) -> Decimal:
        """What the same work costs on the default model. Zero when it cannot be
        compared (images, unpriced): everyday work does not include those."""
        if model in self.everyday:
            return cost
        times = self.multiples.get(model or "")
        return cost / Decimal(str(times)) if times else bm.ZERO


async def model_costs(db: AsyncSession, now: datetime) -> ModelCosts:
    models = list((await db.execute(select(ModelCatalog))).scalars())
    prices = await pricing.current_price_map(db, now)
    price = {m.slug: pricing.price_for_slug(prices, m.provider, m.slug) for m in models}
    default = model_roles.install_default(models)
    base = price[default.slug] if default else None
    return ModelCosts(
        default=default,
        multiples={slug: model_roles.cost_multiple(p, base) for slug, p in price.items()},
        everyday=frozenset(m.slug for m in models if model_roles.effective_role(m) == "everyday"),
    )


def _local_day(db: AsyncSession) -> ColumnElement[Any]:
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        return cast(func.timezone("UTC", CallRecord.started_at) + timedelta(hours=8), Date)
    return func.date(CallRecord.started_at, "+8 hours")


def _as_date(v: date | str) -> date:
    return date.fromisoformat(v) if isinstance(v, str) else v


def local_midnight(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=spending.LOCAL_TZ).astimezone(UTC)


async def _school_series(
    db: AsyncSession, since: date, now: datetime, costs: ModelCosts
) -> bm.Series:
    day = _local_day(db).label("day")
    rows = await db.execute(
        select(day, CallRecord.model, func.sum(CallRecord.cost_usd))
        .where(
            CallRecord.outcome == CallOutcome.success,
            CallRecord.started_at >= local_midnight(since),
            CallRecord.started_at <= now,
        )
        .group_by(day, CallRecord.model)
    )
    spent: dict[date, Decimal] = defaultdict(Decimal)
    everyday: dict[date, Decimal] = defaultdict(Decimal)
    for d, model, cost in rows:
        cost = Decimal(str(cost or 0))
        spent[_as_date(d)] += cost
        everyday[_as_date(d)] += costs.as_everyday(model, cost)
    return bm.Series({d: bm.Day(v, everyday[d]) for d, v in spent.items()})


# member → day → model → cost. Service allocations are nobody's personal spending.
MemberUsage = dict[str, dict[date, dict[str, Decimal]]]


async def member_usage(db: AsyncSession, now: datetime) -> MemberUsage:
    day = _local_day(db).label("day")
    since = spending.local_day_start(now).date() - timedelta(days=USAGE_DAYS)
    rows = await db.execute(
        select(Allocation.member_id, day, CallRecord.model, func.sum(CallRecord.cost_usd))
        .join(Allocation, Allocation.id == CallRecord.allocation_id)
        .where(
            CallRecord.outcome == CallOutcome.success,
            CallRecord.started_at >= local_midnight(since),
            CallRecord.started_at <= now,
            Allocation.is_service_allocation.is_(False),
            Allocation.member_id.is_not(None),
        )
        .group_by(Allocation.member_id, day, CallRecord.model)
    )
    out: MemberUsage = {}
    for member_id, d, model, cost in rows:
        by_model = out.setdefault(member_id, {}).setdefault(_as_date(d), {})
        by_model[model or ""] = Decimal(str(cost or 0))
    return out


def alert_threshold(cfg: BudgetConfig, usage: MemberUsage, today: date) -> Decimal:
    """The admin's number, or what only 1 in 20 member-days exceeded recently."""
    if cfg.member_daily_alert_usd is not None:
        return Decimal(cfg.member_daily_alert_usd)
    totals = sorted(
        t for days in usage.values() for d, m in days.items() if d < today and (t := sum(m.values())) > 0
    )
    if not totals:
        return MIN_ALERT_USD
    return max(Decimal(totals[int(len(totals) * 0.95)]), MIN_ALERT_USD).quantize(Decimal("0.01"))


def _would_affect(
    state: bm.State, usage: MemberUsage, costs: ModelCosts, today: date, days_left: int, money: Decimal
) -> int:
    """How many people step 3 would have limited. A count, never a list."""
    week = [today - timedelta(days=i) for i in range(1, bm.AVERAGE_DAYS + 1)]
    if state == "tight":
        demands = [
            sum((sum(days[d].values(), bm.ZERO) for d in week if d in days), bm.ZERO) / len(week) * days_left
            for days in usage.values()
        ]
        return bm.count_over_fair_share(money, demands)
    if state == "saving":
        return sum(
            any(m not in costs.everyday for d in [*week, today] for m in days.get(d, {}))
            for days in usage.values()
        )
    return 0


def _usd(v: Decimal | None) -> float | None:
    return None if v is None else round(float(v), 2)


def total_usd(cfg: BudgetConfig) -> Decimal:
    amount = Decimal(str(cfg.total_amount))
    return amount if cfg.currency == "USD" else amount / Decimal(str(cfg.twd_per_usd))


async def get_config(db: AsyncSession) -> BudgetConfig | None:
    return await db.get(BudgetConfig, 1)


async def overview(
    db: AsyncSession, cfg: BudgetConfig, usage: MemberUsage | None = None
) -> dict[str, Any]:
    """Everything the budget page, the preview and the hourly check need."""
    now = spending.utcnow()
    today = spending.local_day_start(now).date()
    costs = await model_costs(db, now)
    usage = await member_usage(db, now) if usage is None else usage
    plan = bm.Plan(
        total_usd=total_usd(cfg),
        start=cfg.start_date,
        end=cfg.end_date,
        weights=cfg.month_weights,
        reserve_percent=cfg.reserve_percent,
        borrow_percent=cfg.borrow_percent,
    )
    series = await _school_series(
        db, min(plan.start, today - timedelta(days=USAGE_DAYS)), now, costs
    )
    unpriced = await db.scalar(
        select(func.count()).where(
            CallRecord.outcome == CallOutcome.success,
            CallRecord.cost_usd.is_(None),
            CallRecord.started_at >= local_midnight(plan.start),
            CallRecord.started_at <= now,
        )
    )
    out: dict[str, Any] = {
        "phase": "active",
        "state": None,
        "total_usd": _usd(plan.total_usd),
        "spent_usd": _usd(series.spent(plan.start, min(today, plan.end))),
        "reserve_usd": 0.0,
        "month_allotment_usd": 0.0,
        "month_spent_usd": 0.0,
        "month_forecast_usd": None,
        "borrow_limit_usd": 0.0,
        "everyday_reserve_usd": None,
        "would_affect": 0,
        "runs_out_on": None,
        "enough_data": False,
        "everyday_configured": costs.default is not None,
        "unpriced_calls": int(unpriced or 0),
        "alert_threshold_usd": _usd(alert_threshold(cfg, usage, today)),
    }
    if today < plan.start or today > plan.end:
        out["phase"] = "not_started" if today < plan.start else "ended"
        return out

    first, last = bm.month_bounds(plan, today)
    yesterday = today - timedelta(days=1)
    allotment = bm.month_allotment(plan, today, series.spent(plan.start, first - timedelta(days=1)))
    month_spent = series.spent(first, today)
    average = bm.daily_average(series, yesterday)
    state = bm.current_state(plan, series, today, costs.default is not None)
    days_left = (last - yesterday).days
    today_spent = series.spent(today, today)
    out.update(
        state=state,
        reserve_usd=_usd(bm.reserve(plan, today)),
        month_allotment_usd=_usd(allotment),
        month_spent_usd=_usd(month_spent),
        # Today counts as at least an average day, or as what it already cost.
        month_forecast_usd=None
        if average is None
        else _usd(month_spent + max(average - today_spent, bm.ZERO) + average * (days_left - 1)),
        borrow_limit_usd=_usd(allotment * plan.borrow_percent / 100),
        everyday_reserve_usd=_usd(bm.everyday_reserve(plan, series, yesterday))
        if costs.default
        else None,
        would_affect=_would_affect(
            state, usage, costs, today, days_left, max(allotment - month_spent, bm.ZERO)
        ),
        runs_out_on=bm.runs_out_month(plan, series, today),
        enough_data=average is not None,
    )
    return out


async def recent_days(db: AsyncSession, limit: int = 60) -> list[dict[str, Any]]:
    rows = (await db.execute(select(BudgetDay).order_by(BudgetDay.day.desc()).limit(limit))).scalars()
    return [
        {
            "day": r.day.isoformat(),
            "state": r.state,
            "allotment_usd": _usd(r.allotment_usd),
            "spent_usd": _usd(r.spent_usd),
            "forecast_usd": _usd(r.forecast_usd),
            "would_affect": r.would_affect,
            "alerted_members": r.alerted_members,
        }
        for r in rows
    ]


async def run_check(db: AsyncSession) -> str:
    """Hourly job: record the day, tell admins when the state changes, alert members."""
    from ai_api.services import spending_alerts

    cfg = await get_config(db)
    if cfg is None:
        return "not configured"
    now = spending.utcnow()
    today = spending.local_day_start(now).date()
    usage = await member_usage(db, now)
    o = await overview(db, cfg, usage)
    if o["phase"] != "active":
        return str(o["phase"])

    latest = (
        await db.execute(select(BudgetDay).order_by(BudgetDay.day.desc()).limit(1))
    ).scalar_one_or_none()
    previous = latest.state if latest else "ample"
    row = latest if latest and latest.day == today else BudgetDay(day=today, alerted_members=0)
    row.state = o["state"]
    row.allotment_usd = Decimal(str(o["month_allotment_usd"]))
    row.spent_usd = Decimal(str(o["month_spent_usd"]))
    row.forecast_usd = (
        None if o["month_forecast_usd"] is None else Decimal(str(o["month_forecast_usd"]))
    )
    row.would_affect = o["would_affect"]
    row.updated_at = now
    db.add(row)
    if o["state"] != previous:
        await audit.record(
            db,
            event_type=AuditEventType.budget_state_changed,
            actor_type=ActorType.system,
            target_type="budget",
            target_id="1",
            details={"previous": previous, "state": o["state"], "would_affect": o["would_affect"]},
        )
    await db.commit()

    alerted = 0
    if cfg.member_alerts_enabled:
        alerted = await spending_alerts.alert_members(
            db, now, usage, alert_threshold(cfg, usage, today), await model_costs(db, now)
        )
        if alerted:
            row.alerted_members += alerted
            await db.commit()
    return f"state={o['state']} would_affect={o['would_affect']} alerted={alerted}"
