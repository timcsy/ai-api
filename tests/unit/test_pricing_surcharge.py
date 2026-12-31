"""Higher prices for very long inputs and for writing to the prompt cache."""
from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from ai_api.services import litellm_registry
from ai_api.services.pricing import Price, billable, calculate_cost

TERRA = {
    "input_cost_per_token": 1e-06, "output_cost_per_token": 5e-06,
    "cache_read_input_token_cost": 5e-08, "cache_creation_input_token_cost": 1.25e-06,
    "input_cost_per_token_above_272k_tokens": 2e-06,
    "output_cost_per_token_above_272k_tokens": 7.5e-06,
    "cache_read_input_token_cost_above_272k_tokens": 1e-07,
    "input_cost_per_token_above_272k_tokens_priority": 4e-06,
}
RULES = {"cache_write": "1.25", "long": {"over": 272000, "input": "2", "cached": "2", "output": "1.5"}}


def _price(surcharge: dict | None) -> Price:
    return Price(
        input_per_1k=Decimal("0.001"), output_per_1k=Decimal("0.005"), provider="azure",
        model="gpt-6.1-terra", effective_from=datetime.now(UTC),
        cached_input_per_1k=Decimal("0.00005"), surcharge=surcharge,
    )


def test_rules_come_from_the_public_price_list() -> None:
    assert litellm_registry.surcharge_from_entry(TERRA) == RULES
    assert litellm_registry.surcharge_from_entry({"input_cost_per_token": 1e-06}) is None
    assert litellm_registry.surcharge_from_entry({"ocr_cost_per_page": 0.003}) is None


@pytest.mark.parametrize(
    ("prompt", "cached", "written", "expected"),
    [
        # 272,000 is still the usual price: 2,000 new + 270,000 cached + 1,000 out
        (272_000, 270_000, 0, "0.0205"),
        # one more token and the whole call costs more, not only what is above
        (272_001, 270_001, 0, "0.0385001"),
        (4_000, 0, 4_000, "0.010"),  # 4,000 written at 1.25
        (302_000, 300_000, 1_000, "0.042"),  # both: 1,000 x2 + 1,000 x2.5 + 300,000 x2
    ],
)
def test_cost(prompt: int, cached: int, written: int, expected: str) -> None:
    cost = calculate_cost(
        price=_price(RULES), prompt_tokens=prompt, completion_tokens=1_000,
        cached_tokens=cached, cache_write_tokens=written,
    )
    assert cost == Decimal(expected)


def test_without_rules_nothing_changes() -> None:
    cost = calculate_cost(
        price=_price(None), prompt_tokens=302_000, completion_tokens=1_000,
        cached_tokens=300_000, cache_write_tokens=1_000,
    )
    assert cost == Decimal("0.022")


def test_more_cached_than_sent_is_never_negative() -> None:
    cost = calculate_cost(
        price=_price(RULES), prompt_tokens=100, completion_tokens=0,
        cached_tokens=80, cache_write_tokens=90,
    )
    assert cost == Decimal("0.000029")  # 80 cached, 20 written


@pytest.mark.parametrize(
    "usage",
    [
        {"input_tokens": 9, "output_tokens": 2,
         "input_tokens_details": {"cached_tokens": 5, "cache_write_tokens": 3}},
        {"prompt_tokens": 9, "completion_tokens": 2,
         "prompt_tokens_details": {"cached_tokens": 5, "cache_creation_tokens": 3}},
    ],
)
def test_reads_both_kinds_of_usage(usage: dict) -> None:
    assert billable(usage) == {
        "prompt_tokens": 9, "completion_tokens": 2, "cached_tokens": 5, "cache_write_tokens": 3,
    }


def test_usage_may_leave_things_out() -> None:
    assert billable({"prompt_tokens": 9, "prompt_tokens_details": None}) == {
        "prompt_tokens": 9, "completion_tokens": None, "cached_tokens": None, "cache_write_tokens": None,
    }
