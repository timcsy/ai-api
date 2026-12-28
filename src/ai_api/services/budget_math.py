"""Annual budget arithmetic (spec 059). Pure functions: no database, no clock.

The state is always replayed from the settings and the daily spending, never
stored, so changing a setting takes effect at once and a missed job run cannot
leave a wrong state behind.
"""
from __future__ import annotations

import calendar
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

State = Literal["ample", "tight", "saving"]

ZERO = Decimal(0)
_ONE_DAY = timedelta(days=1)
TIGHT_SHARE = Decimal("0.9")  # of the month's allotment
STREAK_DAYS = 3  # to enter and to leave "tight"
AVERAGE_DAYS = 7
MIN_DATA_DAYS = 3
SAFETY = Decimal("1.5")  # margin on what everyday models need until month end
YEAR_RATE_DAYS = 28
YEAR_RATE_MIN_DAYS = 7


@dataclass(frozen=True)
class Plan:
    total_usd: Decimal
    start: date
    end: date
    weights: Sequence[int]  # January … December
    reserve_percent: int
    borrow_percent: int


@dataclass(frozen=True)
class Day:
    spent: Decimal
    everyday: Decimal  # the same usage, had it been done with everyday models


@dataclass(frozen=True)
class Series:
    days: Mapping[date, Day]
    first: date | None = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "first", min(self.days, default=None))

    def spent(self, start: date, end: date) -> Decimal:
        """Both ends included."""
        return sum((v.spent for d, v in self.days.items() if start <= d <= end), ZERO)


def _dates(start: date, end: date) -> Iterable[date]:
    while start <= end:
        yield start
        start += _ONE_DAY


def _month_end(d: date) -> date:
    return d.replace(day=calendar.monthrange(d.year, d.month)[1])


def _weight(plan: Plan, start: date, end: date) -> Decimal:
    """Weight of a span: a whole month counts its weight, part of one its share."""
    return sum(
        (Decimal(plan.weights[d.month - 1]) / _month_end(d).day for d in _dates(start, end)), ZERO
    )


def month_bounds(plan: Plan, today: date) -> tuple[date, date]:
    return max(today.replace(day=1), plan.start), min(_month_end(today), plan.end)


def reserve(plan: Plan, today: date) -> Decimal:
    """Held back until the last two calendar months, then released."""
    months_left = (plan.end.year - today.year) * 12 + plan.end.month - today.month
    return ZERO if months_left <= 1 else plan.total_usd * plan.reserve_percent / 100


def month_allotment(plan: Plan, today: date, spent_before_month: Decimal) -> Decimal:
    """What is left of the year (minus the reserve) shared out by month weight."""
    first, last = month_bounds(plan, today)
    left = max(plan.total_usd - spent_before_month - reserve(plan, today), ZERO)
    whole = _weight(plan, first, plan.end)
    return left * _weight(plan, first, last) / whole if whole else ZERO


def daily_average(
    series: Series, last: date, days: int = AVERAGE_DAYS, *, everyday: bool = False
) -> Decimal | None:
    """Mean per day over the `days` days ending with `last`; quiet days count as zero."""
    if series.first is None:
        return None
    have = min(days, (last - series.first).days + 1)
    if have < MIN_DATA_DAYS:
        return None
    window = (series.days.get(d) for d in _dates(last - timedelta(days=have - 1), last))
    return sum((v.everyday if everyday else v.spent for v in window if v), ZERO) / have


def forecast(plan: Plan, series: Series, last: date) -> Decimal | None:
    """Month-end spending as seen at the end of day `last`."""
    avg = daily_average(series, last)
    if avg is None:
        return None
    first, end = month_bounds(plan, last)
    return series.spent(first, last) + avg * (end - last).days


def everyday_reserve(plan: Plan, series: Series, last: date) -> Decimal | None:
    """Money needed so that everyday models keep working until the month ends."""
    avg = daily_average(series, last, everyday=True)
    if avg is None:
        return None
    return avg * (month_bounds(plan, last)[1] - last).days * SAFETY


def current_state(plan: Plan, series: Series, today: date, everyday_configured: bool) -> State:
    """Replay the month up to yesterday's close, plus whatever was spent today."""
    first, _ = month_bounds(plan, today)
    allotment = month_allotment(plan, today, series.spent(plan.start, first - _ONE_DAY))
    limit = allotment * (100 + plan.borrow_percent) / 100
    state: State = "ample"
    over = under = 0
    spent = ZERO
    for d in _dates(first, today):
        spent += series.days[d].spent if d in series.days else ZERO
        # Today is not over yet: its average would be too low, so judge by yesterday's.
        basis = d if d < today else d - _ONE_DAY
        if everyday_configured:
            need = everyday_reserve(plan, series, basis)
            if limit - spent <= (need or ZERO):
                return "saving"  # stays until the month ends
        elif limit - spent <= 0:
            return "tight"
        if d == today:
            break
        f = forecast(plan, series, d)
        is_over = f is not None and f > allotment * TIGHT_SHARE
        over, under = (over + 1, 0) if is_over else (0, under + 1)
        if over >= STREAK_DAYS:
            state = "tight"
        elif under >= STREAK_DAYS:
            state = "ample"
    return state


def runs_out_month(plan: Plan, series: Series, today: date) -> str | None:
    """Month in which the whole year's money runs out at the recent pace; None if it lasts."""
    if series.first is None:
        return None
    yesterday = today - _ONE_DAY
    since = max(series.first, today - timedelta(days=YEAR_RATE_DAYS))
    if (today - since).days < YEAR_RATE_MIN_DAYS:
        return None
    weight = _weight(plan, since, yesterday)
    if not weight:
        return None
    rate = series.spent(since, yesterday) / weight
    left = plan.total_usd - series.spent(plan.start, today)
    for d in _dates(today, plan.end):
        if left <= 0:
            return f"{d:%Y-%m}"
        left -= rate * _weight(plan, d, d)
    return None


def fair_share_level(money: Decimal, demands: Sequence[Decimal]) -> Decimal | None:
    """Share `money` from the smallest demand up. The cap everybody else gets, or
    None when all demands fit: light users are met first, heavy ones share the rest."""
    wanted = sorted(d for d in demands if d > 0)
    for i, d in enumerate(wanted):
        share = money / (len(wanted) - i)
        if d > share:
            return share
        money -= d
    return None
