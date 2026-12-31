"""Annual budget in shadow mode (spec 059): settings, overview, hourly check.

Only reads spending and writes its own tables. Nothing here is called while a
model request is being served, so it cannot block or slow one down.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select, true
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
from ai_api.services import habits, model_roles, org_budget, people, pricing, spending

# Shown in the form until an admin changes them. Weights: winter and summer breaks.
SUGGESTED: dict[str, Any] = {
    "currency": "TWD",
    "twd_per_usd": float(pricing.DEFAULT_TWD_PER_USD),
    "month_weights": [100, 60, 100, 100, 100, 100, 50, 50, 100, 100, 100, 100],
    "reserve_percent": 10,
    "borrow_percent": 20,
    "member_daily_alert_usd": None,
    "member_alerts_enabled": True,
    "enforce": False,
    "advanced_allowance_usd": None,
    "topup_max_usd": None,
    "topup_max_count": 2,
    "topup_pool_percent": 15,
    "member_daily_cap_usd": None,
}
USAGE_DAYS = 60
MIN_ALERT_USD = Decimal(1)
MIN_QUOTA_USD = Decimal(5)  # when worked out from usage alone
LEAST_QUOTA_USD = Decimal(1)  # however small the budget; 0 would mean nothing
DAILY_CAP_TIMES = 10  # runaway protection, far above any alert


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
        multiples={slug: habits.times_as_costly(p, base) for slug, p in price.items()},
        everyday=frozenset(m.slug for m in models if model_roles.effective_role(m) == "everyday"),
    )


def _as_date(v: date | str) -> date:
    return date.fromisoformat(v) if isinstance(v, str) else v


async def _school_series(
    db: AsyncSession, since: date, now: datetime, costs: ModelCosts, without: Collection[str]
) -> bm.Series:
    day = spending.local_day(db).label("day")
    rows = await db.execute(
        select(day, CallRecord.model, func.sum(CallRecord.cost_usd))
        .where(
            CallRecord.outcome == CallOutcome.success,
            CallRecord.started_at >= spending.local_midnight(since),
            CallRecord.started_at <= now,
            _on_the_platform(without),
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


def _on_the_platform(without: Collection[str]) -> ColumnElement[bool]:
    """Leaves out organisations with a limit of their own. Old calls name no organisation."""
    if not without:
        return true()
    return or_(CallRecord.org_id.is_(None), CallRecord.org_id.not_in(without))


# member → day → model → cost. Service allocations are nobody's personal spending.
MemberUsage = dict[str, dict[date, dict[str, Decimal]]]


async def member_usage(db: AsyncSession, now: datetime) -> MemberUsage:
    day = spending.local_day(db).label("day")
    since = spending.local_day_start(now).date() - timedelta(days=USAGE_DAYS)
    rows = await db.execute(
        select(Allocation.member_id, day, CallRecord.model, func.sum(CallRecord.cost_usd))
        .join(Allocation, Allocation.id == CallRecord.allocation_id)
        .where(
            CallRecord.outcome == CallOutcome.success,
            CallRecord.started_at >= spending.local_midnight(since),
            CallRecord.started_at <= now,
            Allocation.is_service_allocation.is_(False),
            Allocation.member_id.is_not(None),
            # Money granted to a group is not the person's own use.
            CallRecord.allowance_id.is_(None),
        )
        .group_by(Allocation.member_id, day, CallRecord.model)
    )
    out: MemberUsage = {}
    for member_id, d, model, cost in rows:
        by_model = out.setdefault(member_id, {}).setdefault(_as_date(d), {})
        by_model[model or ""] = Decimal(str(cost or 0))
    return out


def _p95(values: list[Decimal], at_least: Decimal) -> Decimal:
    """What only 1 in 20 exceeded. Stable whatever the prices are this year."""
    values = sorted(v for v in values if v > 0)
    top = values[int(len(values) * 0.95)] if values else at_least
    return max(top, at_least).quantize(Decimal("0.01"))


def alert_threshold(cfg: BudgetConfig, usage: MemberUsage, today: date) -> Decimal:
    """The admin's number, or what only 1 in 20 member-days exceeded recently."""
    if cfg.member_daily_alert_usd is not None:
        return Decimal(cfg.member_daily_alert_usd)
    return _p95(
        [sum(m.values(), bm.ZERO) for days in usage.values() for d, m in days.items() if d < today],
        MIN_ALERT_USD,
    )


def _spent(
    days: dict[date, dict[str, Decimal]],
    start: date,
    end: date,
    without: frozenset[str] = frozenset(),
) -> Decimal:
    return sum(
        (
            cost
            for d, by_model in days.items()
            if start <= d <= end
            for model, cost in by_model.items()
            if model not in without
        ),
        bm.ZERO,
    )


@dataclass(frozen=True)
class Limits:
    """The numbers in force this hour, or that would be if enforcement were on."""

    quota: Decimal  # per member this month, all models
    planned: Decimal  # what the settings and usage say now; next month's if lower
    daily_cap: Decimal
    would_affect: int  # a count, never a list


async def _quota_so_far(db: AsyncSession, today: date) -> Decimal | None:
    """The highest quota already announced this month."""
    v = await db.scalar(
        select(func.max(BudgetDay.quota_usd)).where(
            BudgetDay.day >= today.replace(day=1), BudgetDay.day <= today
        )
    )
    return None if v is None else Decimal(str(v))


def _limits(
    cfg: BudgetConfig,
    state: bm.State,
    usage: MemberUsage,
    costs: ModelCosts,
    today: date,
    last: date,
    allotment: Decimal,
    series: bm.Series,
    so_far: Decimal | None,
) -> Limits:
    yesterday = today - timedelta(days=1)
    month, week = today.replace(day=1), today - timedelta(days=bm.AVERAGE_DAYS)
    days_left = (last - yesterday).days
    spent = {m: _spent(d, month, today) for m, d in usage.items()}
    recent = {m: _spent(d, week, yesterday) for m, d in usage.items()}
    demand = {m: spent[m] + recent[m] / bm.AVERAGE_DAYS * days_left for m in usage}

    if cfg.advanced_allowance_usd is not None:
        planned = Decimal(cfg.advanced_allowance_usd)
    else:
        planned = _p95(
            [_spent(d, today - timedelta(days=30), yesterday) for d in usage.values()],
            MIN_QUOTA_USD,
        )
        # The month's money, less what service accounts will need, light users first.
        other = series.spent(month, today) - sum(spent.values(), bm.ZERO)
        pace = series.spent(week, yesterday) - sum(recent.values(), bm.ZERO)
        other += pace / bm.AVERAGE_DAYS * days_left
        money = allotment * (100 - cfg.topup_pool_percent) / 100 - other
        level = bm.fair_share_level(max(money, bm.ZERO), list(demand.values()))
        if level is not None:
            planned = max(min(planned, level), LEAST_QUOTA_USD)
        planned = planned.quantize(Decimal("0.01"))

    # Worked out once a month: a number people plan around must not shrink under them.
    # Only an admin's higher number changes it before the next month.
    if so_far is None:
        quota = planned
    elif cfg.advanced_allowance_usd is not None:
        quota = max(so_far, planned)
    else:
        quota = so_far

    others = {
        m: _spent(d, min(month, week), today, without=costs.everyday) for m, d in usage.items()
    }
    return Limits(
        quota=quota,
        planned=planned,
        daily_cap=Decimal(cfg.member_daily_cap_usd)
        if cfg.member_daily_cap_usd is not None
        else alert_threshold(cfg, usage, today) * DAILY_CAP_TIMES,
        # Everyday models are never limited, so only people who use others count.
        would_affect=sum(1 for m in usage if others[m] and (state == "saving" or demand[m] > quota)),
    )


def _usd(v: Decimal | None) -> float | None:
    return None if v is None else round(float(v), 2)


def usable_period(start: date, end: date) -> bool:
    """A month to two years."""
    return 28 <= (end - start).days + 1 <= 731


def follow(cfg: BudgetConfig, amount: Decimal | None, days: tuple[date, date] | None) -> bool:
    """How much and how long is decided where it is bought; None keeps the budget's
    own. True → something changed."""
    before = (Decimal(str(cfg.total_amount)), cfg.start_date, cfg.end_date)
    if amount:
        cfg.total_amount = amount
    if days:
        cfg.start_date, cfg.end_date = days
    return before != (Decimal(str(cfg.total_amount)), cfg.start_date, cfg.end_date)


def total_usd(cfg: BudgetConfig) -> Decimal:
    amount = Decimal(str(cfg.total_amount))
    return amount if cfg.currency == "USD" else amount / Decimal(str(cfg.twd_per_usd))


async def get_config(db: AsyncSession) -> BudgetConfig | None:
    return await db.get(BudgetConfig, 1)


async def overview(
    db: AsyncSession, cfg: BudgetConfig, usage: MemberUsage | None = None
) -> dict[str, Any]:
    """Everything the budget page, the preview and the hourly check need.

    Organisations with a limit are a pool of their own (spec 064 R4): the money set
    aside for them is not part of the total here, and neither is what they spend.
    """
    now = spending.utcnow()
    today = spending.local_day_start(now).date()
    costs = await model_costs(db, now)
    usage = await member_usage(db, now) if usage is None else usage
    apart = await org_budget.every(db, cfg)
    without = {b.org_id for b in apart}
    if without:
        theirs = await people.ids_in(db, without)
        usage = {m: days for m, days in usage.items() if m not in theirs}
    plan = bm.Plan(
        total_usd=max(total_usd(cfg) - org_budget.set_aside(apart), bm.ZERO),
        start=cfg.start_date,
        end=cfg.end_date,
        weights=cfg.month_weights,
        reserve_percent=cfg.reserve_percent,
        borrow_percent=cfg.borrow_percent,
    )
    series = await _school_series(
        db, min(plan.start, today - timedelta(days=USAGE_DAYS)), now, costs, without
    )
    unpriced = await db.scalar(
        select(func.count()).where(
            CallRecord.outcome == CallOutcome.success,
            CallRecord.cost_usd.is_(None),
            CallRecord.started_at >= spending.local_midnight(plan.start),
            CallRecord.started_at <= now,
            _on_the_platform(without),
        )
    )
    out: dict[str, Any] = {
        "phase": "active",
        "state": None,
        "total_usd": _usd(plan.total_usd),
        "organizations_usd": _usd(org_budget.set_aside(apart)),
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
        "quota_usd": None,
        "planned_quota_usd": None,
        "exhausted": False,
        "in_force": None,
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
    limits = _limits(
        cfg, state, usage, costs, today, last, allotment, series, await _quota_so_far(db, today)
    )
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
        would_affect=limits.would_affect,
        quota_usd=_usd(limits.quota),
        planned_quota_usd=_usd(limits.planned),
        exhausted=series.spent(plan.start, today) >= plan.total_usd,
        in_force={
            "topup_max_usd": _usd(
                limits.quota if cfg.topup_max_usd is None else Decimal(cfg.topup_max_usd)
            ),
            "member_daily_cap_usd": _usd(limits.daily_cap),
        },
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
            "quota_usd": _usd(r.quota_usd),
        }
        for r in rows
    ]


def _dec(v: float | None) -> Decimal | None:
    return None if v is None else Decimal(str(v))


async def record_day(
    db: AsyncSession, cfg: BudgetConfig, usage: MemberUsage | None = None
) -> tuple[dict[str, Any], BudgetDay | None]:
    """Compute now and keep it as today's record; admins hear about a changed state."""
    now = spending.utcnow()
    today = spending.local_day_start(now).date()
    o = await overview(db, cfg, usage)
    if o["phase"] != "active":
        return o, None
    latest = (
        await db.execute(select(BudgetDay).order_by(BudgetDay.day.desc()).limit(1))
    ).scalar_one_or_none()
    previous = latest.state if latest else "ample"
    row = latest if latest and latest.day == today else BudgetDay(day=today, alerted_members=0)
    row.state = o["state"]
    row.allotment_usd = Decimal(str(o["month_allotment_usd"]))
    row.spent_usd = Decimal(str(o["month_spent_usd"]))
    row.forecast_usd = _dec(o["month_forecast_usd"])
    row.quota_usd = row.advanced_limit_usd = row.allowance_usd = _dec(o["quota_usd"])
    row.daily_cap_usd = _dec(o["in_force"]["member_daily_cap_usd"])
    row.exhausted = o["exhausted"]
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
    return o, row


async def run_check(db: AsyncSession) -> str:
    """Hourly job: record the day, then alert members who spend unusually much."""
    from ai_api.services import spending_alerts, suppliers

    await spending_alerts.alert_organizations(db)
    await suppliers.alert(db)
    cfg = await get_config(db)
    if cfg is None:
        return "not configured"
    now = spending.utcnow()
    today = spending.local_day_start(now).date()
    usage = await member_usage(db, now)
    o, row = await record_day(db, cfg, usage)
    if row is None:
        return str(o["phase"])
    alerted = 0
    if cfg.member_alerts_enabled:
        alerted = await spending_alerts.alert_members(
            db, now, usage, alert_threshold(cfg, usage, today), await model_costs(db, now)
        )
        if alerted:
            row.alerted_members += alerted
            await db.commit()
    return f"state={o['state']} would_affect={o['would_affect']} alerted={alerted}"
