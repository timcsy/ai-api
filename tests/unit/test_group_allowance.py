"""063 R3/R6: which allowance pays, and the one percentage a person sees."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from ai_api.services.group_allowance import Allowance, combined_percent, in_order

T = datetime(2026, 3, 20, tzinfo=UTC)


def pot(name: str, *, days: int | None = 1, share: int = 10, mine: float = 0, total: int = 100, everyone: float = 0) -> Allowance:
    return Allowance(
        group_id=name, name=name, ends_at=None if days is None else T + timedelta(days=days),
        share=Decimal(share), mine=Decimal(str(mine)), total=Decimal(total), everyone=Decimal(str(everyone)),
    )


def test_soonest_to_end_pays_first_and_open_ended_last() -> None:
    assert [a.name for a in in_order([pot("open", days=None), pot("late", days=9), pot("soon", days=1)])] == ["soon", "late", "open"]


def test_what_is_left_is_capped_by_the_whole_group() -> None:
    assert pot("a", mine=3).left == 7
    assert pot("a", mine=3, everyone=98).left == 2
    assert pot("a", mine=3, everyone=101).left == 0  # calls that were running when it ran out
    assert pot("a", mine=12).left == 0


def test_one_percentage_for_everything() -> None:
    assert combined_percent([(Decimal(10), Decimal(5))]) == 50
    # Personal 5 of 10, group 1 of 10 → 6 of 20.
    assert combined_percent([(Decimal(10), Decimal(5)), (pot("a", mine=1).size, Decimal(1))]) == 30
    # Over on one does not hide what is left on another.
    assert combined_percent([(Decimal(10), Decimal(50)), (Decimal(10), Decimal(0))]) == 50
    assert combined_percent([(Decimal(10), Decimal("9.999")), (Decimal(10), Decimal(10))]) == 99
    assert combined_percent([(Decimal(0), Decimal(0))]) == 100
    assert combined_percent([(Decimal(10), Decimal(15))]) == 150  # alone: as before


def test_someone_elses_use_moves_mine_only_when_the_group_is_short() -> None:
    before, after, short = pot("a", mine=5), pot("a", mine=5, everyone=60), pot("a", mine=5, everyone=99)
    assert before.size == after.size == 10
    assert short.size == 6
