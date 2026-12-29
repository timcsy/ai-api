"""062 US2: one day's work, priced on any model."""
from __future__ import annotations

from decimal import Decimal

import pytest

from ai_api.services import habits

CHEAP = {"input_per_1k": "0.0001", "cached_input_per_1k": "0.00001", "output_per_1k": "0.0005"}
DEAR = {"input_per_1k": "0.001", "cached_input_per_1k": "0.0001", "output_per_1k": "0.005"}
DAY = habits.Day(input_tokens=1_000_000, cached_tokens=900_000, output_tokens=10_000)


def test_cost_of_a_day_by_hand() -> None:
    # 100k fresh + 900k cached + 10k output
    assert habits.day_cost(DAY, CHEAP) == Decimal("0.024")


def test_without_a_cached_price_everything_is_full_price() -> None:
    assert habits.day_cost(DAY, {"input_per_1k": "0.0001", "output_per_1k": "0.0005"}) == Decimal("0.105")


@pytest.mark.parametrize("price", [
    None,
    {"input_per_1k": "0", "output_per_1k": "0"},
    {"input_per_1k": "0", "output_per_1k": "0", "price_unit": "page", "price_per_unit": "0.01"},
])
def test_no_estimate_when_not_priced_by_token(price: dict[str, str] | None) -> None:
    assert habits.day_cost(DAY, price) is None
    assert habits.times_as_costly(price, CHEAP) is None
    assert habits.times_as_costly(DEAR, price) is None


def test_times_as_costly_uses_the_same_sum() -> None:
    assert habits.times_as_costly(DEAR, CHEAP) == pytest.approx(10.0)
    assert habits.times_as_costly(CHEAP, CHEAP) == 1.0


def test_median_day_ignores_one_huge_day() -> None:
    days = [habits.Day(100, 50, 10), habits.Day(300, 200, 30), habits.Day(200, 100, 20), habits.Day(10**9, 10**9, 10**6)]
    assert habits.median_day(days) == habits.Day(250, 150, 25)
