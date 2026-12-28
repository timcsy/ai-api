"""059: budget arithmetic. Fictional round numbers only."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest

from ai_api.services import budget_math as bm

D = Decimal


def plan(**kw) -> bm.Plan:
    base = {"total_usd": D(1200), "start": date(2026, 1, 1), "end": date(2026, 12, 31),
            "weights": [100] * 12, "reserve_percent": 0, "borrow_percent": 0}
    return bm.Plan(**{**base, **kw})


def flat(start: date, end: date, usd: float, everyday: float | None = None) -> bm.Series:
    days, d = {}, start
    while d <= end:
        days[d] = bm.Day(D(str(usd)), D(str(usd if everyday is None else everyday)))
        d += timedelta(days=1)
    return bm.Series(days)


# --- allotment ---

def test_equal_months_split_the_total() -> None:
    assert bm.month_allotment(plan(), date(2026, 1, 10), D(0)) == pytest.approx(D(100))


def test_unspent_money_spreads_over_the_rest() -> None:
    # Nothing spent in the first 6 months: 1200 over the last 6.
    assert bm.month_allotment(plan(), date(2026, 7, 1), D(0)) == pytest.approx(D(200))


def test_overspending_shrinks_later_months_but_never_negative() -> None:
    assert bm.month_allotment(plan(), date(2026, 7, 1), D(900)) == pytest.approx(D(50))
    assert bm.month_allotment(plan(), date(2026, 7, 1), D(5000)) == 0


def test_weights() -> None:
    w = [100] * 12
    w[6] = w[7] = 0
    assert bm.month_allotment(plan(weights=w), date(2026, 1, 1), D(0)) == pytest.approx(D(120))
    assert bm.month_allotment(plan(weights=w), date(2026, 7, 5), D(0)) == 0


def test_partial_first_month_is_prorated() -> None:
    # 16-31 Jan is 16/31 of a month, then Feb-Mar whole.
    p = plan(start=date(2026, 1, 16), end=date(2026, 3, 31), total_usd=D(100))
    share = D(16) / D(31)
    assert bm.month_allotment(p, date(2026, 1, 20), D(0)) == pytest.approx(D(100) * share / (share + 2))


def test_reserve_is_held_then_released_in_the_last_two_months() -> None:
    p = plan(reserve_percent=10)
    assert bm.month_allotment(p, date(2026, 1, 1), D(0)) == pytest.approx(D(90))
    assert bm.reserve(p, date(2026, 10, 31)) == D(120)
    assert bm.reserve(p, date(2026, 11, 1)) == 0
    assert bm.month_allotment(p, date(2026, 11, 1), D(1000)) == pytest.approx(D(100))


# --- forecast ---

def test_forecast_is_spent_plus_recent_average_times_days_left() -> None:
    s = flat(date(2026, 3, 1), date(2026, 3, 11), 2)
    assert bm.forecast(plan(), s, date(2026, 3, 11)) == pytest.approx(D(62))


def test_forecast_needs_three_days_of_data() -> None:
    s = flat(date(2026, 3, 10), date(2026, 3, 11), 2)
    assert bm.forecast(plan(), s, date(2026, 3, 11)) is None
    s = flat(date(2026, 3, 9), date(2026, 3, 11), 2)
    assert bm.forecast(plan(), s, date(2026, 3, 11)) is not None


def test_quiet_days_count_as_zero_in_the_average() -> None:
    s = bm.Series({date(2026, 3, 1): bm.Day(D(7), D(7))})
    assert bm.daily_average(s, date(2026, 3, 7), 7) == pytest.approx(D(1))


# --- states: allotment is 100 a month (3.23/day in March) ---

def state(s: bm.Series, today: date, everyday: bool = True, **kw) -> str:
    return bm.current_state(plan(start=date(2026, 3, 1), end=date(2027, 2, 28), **kw), s, today, everyday)


def test_ample_when_on_track() -> None:
    assert state(flat(date(2026, 3, 1), date(2026, 3, 20), 2), date(2026, 3, 21)) == "ample"


def test_tight_needs_three_days_in_a_row() -> None:
    s = flat(date(2026, 3, 1), date(2026, 3, 4), 3.2, everyday=0.1)
    # Days 1 and 2 have no forecast (too little data); 3, 4, 5 are over.
    assert state(s, date(2026, 3, 5)) == "ample"
    s = flat(date(2026, 3, 1), date(2026, 3, 5), 3.2, everyday=0.1)
    assert state(s, date(2026, 3, 6)) == "tight"


def test_leaving_tight_also_needs_three_days() -> None:
    days = dict(flat(date(2026, 3, 1), date(2026, 3, 6), 3.2, everyday=0.1).days)
    days.update(flat(date(2026, 3, 7), date(2026, 3, 31), 0, everyday=0).days)
    s = bm.Series(days)
    got = [state(s, date(2026, 3, d)) for d in range(7, 14)]
    assert got[0] == "tight"
    assert got[-1] == "ample"
    first_ample = got.index("ample")
    over = [bm.forecast(plan(start=date(2026, 3, 1), end=date(2027, 2, 28)), s, date(2026, 3, 6 + i)) for i in range(first_ample + 1)]
    assert sum(f <= 90 for f in over) == 3


def test_saving_when_only_enough_for_everyday_models_and_stays_until_month_end() -> None:
    days = {date(2026, 3, d): bm.Day(D(15), D(3)) for d in range(1, 6)}
    s = bm.Series(days)
    assert state(s, date(2026, 3, 6)) == "saving"
    assert state(s, date(2026, 3, 31)) == "saving"
    assert state(s, date(2026, 4, 1)) != "saving"
    # The admin raises the budget: recomputed from scratch, no longer saving.
    assert state(s, date(2026, 3, 31), total_usd=D(12000)) == "ample"


def test_borrowing_postpones_saving() -> None:
    s = bm.Series({date(2026, 3, d): bm.Day(D(15), D("0.4")) for d in range(1, 7)})
    assert state(s, date(2026, 3, 7)) == "saving"
    assert state(s, date(2026, 3, 7), borrow_percent=50) == "tight"


def test_without_an_everyday_model_there_is_no_saving() -> None:
    s = bm.Series({date(2026, 3, d): bm.Day(D(40), D(0)) for d in range(1, 6)})
    assert state(s, date(2026, 3, 6), everyday=False) == "tight"


def test_nothing_left_is_tight_at_once_without_an_everyday_model() -> None:
    s = bm.Series({date(2026, 3, 1): bm.Day(D(5000), D(0))})
    assert state(s, date(2026, 3, 2), everyday=False) == "tight"


# --- how long the year lasts ---

def test_runs_out_month() -> None:
    p = plan(end=date(2026, 12, 31))
    s = flat(date(2026, 1, 1), date(2026, 2, 28), 10)
    # 590 spent, 610 left. February cost 280 and months weigh the same → March, April, then May.
    assert bm.runs_out_month(p, s, date(2026, 3, 1)) == "2026-05"


def test_runs_out_none_when_it_lasts_or_data_is_thin() -> None:
    assert bm.runs_out_month(plan(), flat(date(2026, 1, 1), date(2026, 2, 28), 1), date(2026, 3, 1)) is None
    assert bm.runs_out_month(plan(), flat(date(2026, 2, 25), date(2026, 2, 28), 500), date(2026, 3, 1)) is None


# --- who would be affected ---

@pytest.mark.parametrize(("money", "demands", "level"), [
    (100, [1, 2, 3], None), (12, [1, 2, 30], 9), (6, [5, 5, 5], 2), (0, [1, 0], 0), (10, [], None),
])
def test_fair_share_level(money: int, demands: list[int], level: int | None) -> None:
    """The cap that spends exactly `money`; None when everyone can have what they need."""
    assert bm.fair_share_level(D(money), [D(d) for d in demands]) == level
