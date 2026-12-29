"""062 US2: whose habits an estimate is based on, and what the API shows. Postgres."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import update
from ulid import ULID

from ai_api.db import get_sessionmaker
from ai_api.models import CallOutcome, CallRecord, ModelCatalog, PriceList
from ai_api.services import budget_gate, habits
from tests.contract.test_me_usage import _login
from tests.integration.test_budget_check import NOW, _setup, mails  # noqa: F401
from tests.integration.test_budget_gate import ON, _day


@pytest.fixture(autouse=True)
def _fresh(mails: list) -> Any:  # noqa: F811
    habits.reset_cache()
    budget_gate.reset_cache()
    yield
    habits.reset_cache()
    budget_gate.reset_cache()


async def _use(member: str, days: list[int], prompt: int, cached: int = 0, output: int = 100, **kw: Any) -> None:
    async with get_sessionmaker()() as s:
        for d in days:
            at = NOW - timedelta(days=d)
            s.add(CallRecord(
                id=str(ULID()), request_id=str(ULID()), subject="x", model="azure/day", started_at=at,
                finished_at=at, status_code=200, outcome=CallOutcome.success, prompt_tokens=prompt,
                cached_tokens=cached, completion_tokens=output, total_tokens=prompt + output,
                cost_usd=Decimal("0.01"), member_id=member, **{"allowance_source": "personal", **kw}))
        await s.commit()


async def _typical(member: str) -> tuple[str, habits.Day]:
    async with get_sessionmaker()() as s:
        return await habits.typical_day(s, member)


async def test_own_habits_after_three_days(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any) -> None:
    ids = await _setup(app_client, admin_headers, make_member, total=0)
    a = ids["a@x.com"]
    await _use(a, [1, 2], 1000)
    await _use(a, [1], 1000)  # same day adds up
    assert (await _typical(a))[0] == "typical"
    await _use(a, [3], 5000, cached=4000)
    # None of these are a day of this person's own model work:
    await _use(a, [0, 40], 10**8)  # today is not over; too long ago
    await _use(a, [4, 5, 6], 10**8, output=0)  # embeddings
    await _use(a, [7, 8, 9], 10**8, allowance_source="service")
    assert await _typical(a) == ("own", habits.Day(2000, 0, 100))


async def test_everybody_else_needs_five_people(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any) -> None:
    ids = await _setup(app_client, admin_headers, make_member, total=0)
    for i in range(4):
        await _use(await make_member(f"m{i}@x.com"), [1, 2, 3], 1000 * (i + 1))
    assert await _typical(ids["a@x.com"]) == ("typical", habits.GENERAL)
    habits.reset_cache()
    await _use(await make_member("m9@x.com"), [1, 2, 3], 10**9)
    assert await _typical(ids["a@x.com"]) == ("typical", habits.Day(3000, 0, 100))


async def test_estimates_api(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any) -> None:
    assert (await app_client.get("/me/estimates")).status_code == 401
    await _setup(app_client, admin_headers, make_member, **ON)
    r = await app_client.post("/admin/catalog/models", headers=admin_headers, json={
        "slug": "azure/pages", "provider": "azure", "display_name": "Pages", "description": "d",
        "suggested_price": {"input_per_1k": "0", "output_per_1k": "0", "price_unit": "page", "price_per_unit": "0.01"}})
    assert r.status_code == 201, r.text
    for slug, mode in (("azure/embed", "embedding"), ("azure/agent", "responses")):
        r = await app_client.post("/admin/catalog/models", headers=admin_headers, json={
            "slug": slug, "provider": "azure", "display_name": slug, "description": "d",
            "suggested_price": {"input_per_1k": "0.001", "output_per_1k": "0.001"}})
        assert r.status_code == 201, r.text
        async with get_sessionmaker()() as s:
            await s.execute(update(ModelCatalog).where(ModelCatalog.slug == slug).values(litellm_sync={"raw": {"mode": mode}}))
            await s.commit()
    async with get_sessionmaker()() as s:
        await s.execute(update(ModelCatalog).values(self_service_enabled=True))
        await s.execute(update(PriceList).values(effective_from=NOW - timedelta(days=365)))
        await s.commit()
    me = await _login(app_client, admin_headers, "me@x.com")
    await _use(me, [1, 2, 3], 1_000_000, cached=900_000, output=10_000)
    b = (await app_client.get("/me/estimates")).json()
    assert (b["basis"], b["twd_per_usd"]) == ("own", 32)
    assert set(b["models"]) == {"azure/day", "azure/big", "azure/agent"}
    # 100k at 0.1 + 900k at 0.01 + 10k at 0.5 per million → 0.024 a day; no quota known yet.
    assert b["models"]["azure/day"] == {
        "daily_usd": 0.024, "percent_per_day": None, "days_left": None, "enough_for_month": None}
    await _day(quota_usd=Decimal(1))
    m = (await app_client.get("/me/estimates")).json()["models"]
    assert m["azure/day"] == {"daily_usd": 0.024, "percent_per_day": 2.4, "days_left": 41, "enough_for_month": True}
    assert m["azure/big"] == {"daily_usd": 0.24, "percent_per_day": 24.0, "days_left": 4, "enough_for_month": False}
