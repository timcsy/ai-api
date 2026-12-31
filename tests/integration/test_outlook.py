"""Will the month's quota last, and the one thing worth changing."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import update

from ai_api.db import get_sessionmaker
from ai_api.models import CallRecord
from ai_api.services import outlook, spending
from tests.integration.test_budget_check import NOW, _calls, _setup, mails  # noqa: F401

A = "a@x.com"


async def _ask(ids: dict[str, str], size: float, used: float) -> dict[str, Any] | None:
    async with get_sessionmaker()() as s:
        await s.execute(update(CallRecord).values(member_id=ids[A], allowance_source="personal"))
        await s.commit()
        return await outlook.for_member(s, ids[A], Decimal(str(size)), Decimal(str(used)))


@pytest.fixture
async def ids(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any, mails: list) -> dict[str, str]:  # noqa: F811
    return await _setup(app_client, admin_headers, make_member)


def _days(n: int, usd: float) -> list:
    return [(NOW - timedelta(days=i), usd) for i in range(n)]


async def test_one_busy_day_predicts_nothing(ids: dict[str, str]) -> None:
    await _calls(ids[f"{A}:azure/big"], "azure/big", _days(2, 5))
    assert await _ask(ids, 20, 10) is None


async def test_lasts_until_the_month_ends(ids: dict[str, str]) -> None:
    await _calls(ids[f"{A}:azure/day"], "azure/day", _days(4, 0.7))  # 0.4 a day, 12 days left
    assert await _ask(ids, 10, 5) == {"runs_out_on": None, "advice": None, "suggested_model": None}


async def test_an_expensive_model_is_the_one_thing_to_change(ids: dict[str, str]) -> None:
    await _calls(ids[f"{A}:azure/big"], "azure/big", _days(4, 1.75), prompt=200_000)  # 1 a day
    assert await _ask(ids, 10, 5) == {
        "runs_out_on": "2026-03-25", "advice": "expensive_model", "suggested_model": "Day"}


async def test_long_conversations_on_the_everyday_model(ids: dict[str, str]) -> None:
    await _calls(ids[f"{A}:azure/day"], "azure/day", _days(4, 1.75), prompt=200_000)
    out = await _ask(ids, 10, 5)
    assert out and (out["advice"], out["suggested_model"]) == ("long_context", None)


async def test_nothing_left_is_not_a_prediction(ids: dict[str, str]) -> None:
    await _calls(ids[f"{A}:azure/big"], "azure/big", _days(4, 5))
    assert await _ask(ids, 10, 10) is None
    assert spending.utcnow() == NOW
