"""060: enforcement (off by default), self-service top-ups. Postgres."""
from __future__ import annotations

import asyncio
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, select, update

from ai_api.config import get_settings
from ai_api.db import get_sessionmaker
from ai_api.models import Allocation, BudgetConfig, BudgetDay, BudgetTopup, CallOutcome, PriceList
from ai_api.proxy.preflight import PreflightRejection, PreflightSuccess, run_preflight
from ai_api.proxy.router import _outcome_for_code
from ai_api.services import budget_gate, spending
from ai_api.services.members import MemberService
from tests.integration.test_budget_check import NOW, _calls, _check, _setup, mails  # noqa: F401

A, B = "a@x.com", "b@x.com"
ON = {"enforce": True, "advanced_allowance_usd": Decimal(5), "member_alerts_enabled": False}


@pytest.fixture(autouse=True)
def _fresh(mails: list) -> Any:  # noqa: F811
    budget_gate.reset_cache()
    yield
    budget_gate.reset_cache()


async def _day(**kw: Any) -> None:
    """Put the latest hourly result straight in place."""
    async with get_sessionmaker()() as s:
        await s.execute(delete(BudgetDay))
        s.add(BudgetDay(**{
            "day": date(2026, 3, 20), "state": "ample", "allotment_usd": Decimal(100), "spent_usd": Decimal(0),
            "forecast_usd": None, "would_affect": 0, "alerted_members": 0, "updated_at": NOW,
            "quota_usd": Decimal(5), "exhausted": False, **kw}))
        await s.commit()
    budget_gate.reset_cache()


async def _try(ids: dict[str, str], who: str, model: str) -> str | None:
    """None when allowed, otherwise the message."""
    async with get_sessionmaker()() as s:
        alloc = await s.get(Allocation, ids[f"{who}:{model}"])
        assert alloc is not None
        return await budget_gate.check(s, alloc, model)


async def _quota(member_id: str) -> dict[str, Any]:
    async with get_sessionmaker()() as s:
        return await budget_gate.quota(s, member_id)


async def test_without_an_annual_budget_each_person_has_a_fixed_quota(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any) -> None:
    """Off, over or never set: the budget's own state is ignored, one person's limit is not."""
    ids = await _setup(app_client, admin_headers, make_member, **{**ON, "enforce": False})
    await _day(state="saving", exhausted=True)
    await _calls(ids[f"{A}:azure/big"], "azure/big", [(NOW - timedelta(hours=1), 29)])
    assert await _try(ids, A, "azure/big") is None
    await _calls(ids[f"{A}:azure/day"], "azure/day", [(NOW - timedelta(hours=1), 1)])
    msg = await _try(ids, A, "azure/big")
    assert msg and "本月的額度已用完" in msg and "Day" in msg
    assert await _try(ids, A, "azure/day") is None and await _try(ids, B, "azure/big") is None
    q = await _quota(ids[A])
    assert (q["status"], q["percent"], q["topup"]) == ("counting", 100, {"max_percent": 100, "left": 2})
    await _topup(ids[A], 3)  # nothing is shared, so nobody else's pool can be empty
    assert await _try(ids, A, "azure/big") is None

    async def change(**values: Any) -> None:
        async with get_sessionmaker()() as s:
            await s.execute(update(BudgetConfig).values(**values))
            await s.commit()
        budget_gate.reset_cache()

    await change(fallback_quota_usd=Decimal(10))
    assert await _try(ids, A, "azure/big") is not None
    await change(enforce=True, end_date=date(2026, 3, 19), fallback_quota_usd=None)  # over since yesterday
    assert await _try(ids, A, "azure/big") is None
    async with get_sessionmaker()() as s:
        await s.execute(delete(BudgetConfig))
        await s.commit()
    budget_gate.reset_cache()
    assert (await _quota(ids[A]))["percent"] == 90  # 30 of 30 + 3


async def test_quota_counts_every_model_then_everyday_still_works(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any) -> None:
    ids = await _setup(app_client, admin_headers, make_member, **ON, member_daily_cap_usd=Decimal(500))
    await _day()
    big = ids[f"{A}:azure/big"]
    await _calls(big, "azure/big", [(NOW - timedelta(days=2), 0.9), (NOW - timedelta(days=25), 100)])
    await _calls(ids[f"{A}:azure/day"], "azure/day", [(NOW - timedelta(days=2), 4.0)])
    assert await _try(ids, A, "azure/big") is None
    assert (await _quota(ids[A]))["percent"] == 98
    await _calls(ids[f"{A}:azure/day"], "azure/day", [(NOW - timedelta(days=1), 0.099)])
    assert (await _quota(ids[A]))["percent"] == 99 and await _try(ids, A, "azure/big") is None
    await _calls(ids[f"{A}:azure/day"], "azure/day", [(NOW - timedelta(days=1), 0.001)])
    assert (await _quota(ids[A]))["percent"] == 100
    msg = await _try(ids, A, "azure/big")
    assert msg and "本月的額度已用完" in msg and "Day" in msg and "加額" in msg and "進階" not in msg
    assert await _try(ids, A, "azure/day") is None
    assert await _try(ids, B, "azure/big") is None


async def test_saving_pauses_advanced_only(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any) -> None:
    ids = await _setup(app_client, admin_headers, make_member, **ON)
    await _day(state="saving")
    msg = await _try(ids, A, "azure/big")
    assert msg and "下個月" in msg and "Day" in msg and "加額" not in msg
    assert await _try(ids, A, "azure/day") is None


async def test_year_used_up_stops_everything_except_service(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any) -> None:
    ids = await _setup(app_client, admin_headers, make_member, **ON)
    await _day(exhausted=True)
    msg = await _try(ids, A, "azure/day")
    assert msg and "年度" in msg
    async with get_sessionmaker()() as s:
        await s.execute(update(Allocation).where(Allocation.id == ids[f"{A}:azure/day"]).values(is_service_allocation=True))
        await s.commit()
    assert await _try(ids, A, "azure/day") is None


async def test_daily_cap_covers_every_model(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any) -> None:
    ids = await _setup(app_client, admin_headers, make_member, **ON, member_daily_cap_usd=Decimal(3))
    await _day()
    await _calls(ids[f"{A}:azure/day"], "azure/day", [(NOW - timedelta(days=1), 50), (NOW - timedelta(hours=1), 3)])
    msg = await _try(ids, A, "azure/day")
    assert msg and "今天" in msg and "明天" in msg and "金鑰" in msg
    assert await _try(ids, B, "azure/day") is None


async def test_unpriced_model_is_refused(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any) -> None:
    ids = await _setup(app_client, admin_headers, make_member, **ON)
    async with get_sessionmaker()() as s:
        await s.execute(delete(PriceList).where(PriceList.model == "big"))
        await s.commit()
    await _day()
    msg = await _try(ids, A, "azure/big")
    assert msg and "定價" in msg and "管理員" in msg


async def test_stale_or_missing_result_does_not_limit_by_state(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any) -> None:
    ids = await _setup(app_client, admin_headers, make_member, **ON)
    await _day(state="saving", day=date(2026, 3, 18), updated_at=NOW - timedelta(days=2))
    assert await _try(ids, A, "azure/big") is None
    # Last month's "saving" must not leak into the first minutes of this month.
    await _day(state="saving", day=date(2026, 2, 28), updated_at=NOW - timedelta(minutes=20))
    assert await _try(ids, A, "azure/big") is None


async def test_failure_lets_the_call_through(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    ids = await _setup(app_client, admin_headers, make_member, **ON)
    await _day(exhausted=True)

    async def boom(*_: Any) -> None:
        raise RuntimeError("db")
    monkeypatch.setattr(budget_gate, "_load_policy", boom)
    assert await _try(ids, A, "azure/big") is None


async def test_preflight_uses_it(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any) -> None:
    ids = await _setup(app_client, admin_headers, make_member, **ON)
    await _day(state="saving")
    r = await app_client.post("/admin/allocations", headers=admin_headers, json={"member_id": ids[B], "resource_model": "azure/big"})
    token = r.json()["token"]

    async def go() -> Any:
        async with get_sessionmaker()() as s:
            return await run_preflight(s, settings=get_settings(), token=token, requested_model="azure/big")
    res = await go()
    assert isinstance(res, PreflightRejection)
    assert (res.code, res.http_status) == ("budget_limited", 403) and res.allocation is not None
    assert _outcome_for_code("budget_limited") == CallOutcome.rejected_budget
    async with get_sessionmaker()() as s:
        await s.execute(update(BudgetConfig).values(enforce=False))
        await s.commit()
    budget_gate.reset_cache()
    assert isinstance(await go(), PreflightSuccess)


@pytest.mark.parametrize("enforce", [True, False])
async def test_old_limits_per_model_no_longer_count(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any, enforce: bool) -> None:
    """The numbers stay in the database; nothing reads them, for people or for services."""
    ids = await _setup(app_client, admin_headers, make_member, **{**ON, "enforce": enforce})
    await _day()
    r = await app_client.post(
        "/admin/allocations", headers=admin_headers, json={"member_id": ids[B], "resource_model": "azure/big"})
    alloc_id, token = r.json()["id"], r.json()["token"]
    for service in (False, True):
        async with get_sessionmaker()() as s:
            await s.execute(update(Allocation).where(Allocation.id == alloc_id).values(
                quota_tokens_per_month=0, quota_cost_usd_per_month=Decimal(0), is_service_allocation=service))
            await s.commit()
        async with get_sessionmaker()() as s:
            got = await run_preflight(s, settings=get_settings(), token=token, requested_model="azure/big")
        assert isinstance(got, PreflightSuccess), got


async def _month_quota(day: date) -> Decimal:
    async with get_sessionmaker()() as s:
        return (await s.execute(select(BudgetDay.quota_usd).where(BudgetDay.day == day))).scalar_one()


async def test_quota_is_set_from_the_budget_and_only_grows_within_the_month(
    app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = await _setup(app_client, admin_headers, make_member, total=600, **{**ON, "advanced_allowance_usd": None})
    days = [NOW - timedelta(days=d) for d in range(1, 9)]
    await _calls(ids[f"{A}:azure/big"], "azure/big", [(d, 8) for d in days])
    await _calls(ids[f"{B}:azure/day"], "azure/day", [(d, 0.1) for d in days])
    await _check()
    # 50 for the month, 15% kept for top-ups, the light member needs 2 → 40.5 for the heavy one.
    assert await _month_quota(date(2026, 3, 20)) == Decimal("40.50")

    async def earlier(day: date) -> Decimal:
        await _day(day=day, quota_usd=Decimal(70), updated_at=NOW - timedelta(days=1))
        await _check()
        return await _month_quota(date(2026, 3, 20))
    assert await earlier(date(2026, 2, 28)) == Decimal("40.50")  # last month does not bind
    assert await earlier(date(2026, 3, 19)) == Decimal(70)  # this month it does

    async def admin_sets(usd: int) -> None:
        async with get_sessionmaker()() as s:
            await s.execute(update(BudgetConfig).values(advanced_allowance_usd=Decimal(usd)))
            await s.commit()
        await _check()
    await admin_sets(90)
    assert await _month_quota(date(2026, 3, 20)) == Decimal(90)
    await admin_sets(10)  # lower: from next month
    assert await _month_quota(date(2026, 3, 20)) == Decimal(90)
    monkeypatch.setattr(spending, "utcnow", lambda: NOW + timedelta(days=12))
    await _check()
    assert await _month_quota(date(2026, 4, 1)) == Decimal(10)


async def test_a_tiny_budget_still_gives_a_quota_above_zero(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any) -> None:
    ids = await _setup(app_client, admin_headers, make_member, total=1, **{**ON, "advanced_allowance_usd": None})
    await _calls(ids[f"{A}:azure/big"], "azure/big", [(NOW - timedelta(days=1), 8)])
    await _check()
    assert await _month_quota(date(2026, 3, 20)) == Decimal(1)


async def test_quota_status(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    ids = await _setup(app_client, admin_headers, make_member, **ON)
    q = await _quota(ids[A])  # no hourly result this month yet: unknown, never a made-up number
    assert (q["status"], q["percent"]) == ("not_started", None)
    await _day(state="saving")
    q = await _quota(ids[A])
    assert (q["status"], q["percent"], q["topup"]) == ("saving", 0, None)
    await _day(exhausted=True)
    assert (await _quota(ids[A]))["status"] == "exhausted"
    # The quota was promised for the month; a late hourly job must not take it away.
    await _day(updated_at=NOW - timedelta(days=3), day=date(2026, 3, 17))
    await _spent_out(ids, A)
    assert (await _quota(ids[A]))["percent"] == 120 and await _try(ids, A, "azure/big") is not None
    monkeypatch.setattr(spending, "utcnow", lambda: NOW - timedelta(days=30))
    q = await _quota(ids[A])
    assert (q["status"], q["percent"]) == ("counting", 20)  # before the budget starts: the fixed quota


# --- top-ups ---

async def _topup(who: str, amount: float, purpose: str = "期末專題報告") -> dict[str, Any]:
    async with get_sessionmaker()() as s:
        return await budget_gate.add_topup(s, who, purpose, amount=Decimal(str(amount)))


async def _spent_out(ids: dict[str, str], *who: str) -> None:
    for w in who:
        await _calls(ids[f"{w}:azure/big"], "azure/big", [(NOW - timedelta(days=1), 6)])


async def test_topup_works_at_once_and_ends_with_the_month(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    ids = await _setup(app_client, admin_headers, make_member, **ON)
    await _day()
    await _spent_out(ids, A)
    assert await _try(ids, A, "azure/big") is not None
    out = await _topup(ids[A], 3)
    assert out["percent"] == 75 and out["topup"] == {"max_percent": 100, "left": 1}
    assert await _try(ids, A, "azure/big") is None
    april = NOW + timedelta(days=20)
    monkeypatch.setattr(spending, "utcnow", lambda: april)
    await _day(day=date(2026, 4, 9), updated_at=april)
    await _calls(ids[f"{A}:azure/big"], "azure/big", [(april - timedelta(days=1), 6)])
    assert await _try(ids, A, "azure/big") is not None


async def test_topup_limits(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any) -> None:
    ids = await _setup(app_client, admin_headers, make_member, **ON)
    await _day()
    with pytest.raises(budget_gate.TopupUnavailableError, match="一次最多"):
        await _topup(ids[A], 5.01)
    await _topup(ids[A], 1)
    await _topup(ids[A], 1)
    with pytest.raises(budget_gate.TopupUnavailableError, match="次數"):
        await _topup(ids[A], 1)
    await _day(state="saving")
    with pytest.raises(budget_gate.TopupUnavailableError, match="下個月"):
        await _topup(ids[B], 1)


async def test_topup_pool_is_shared_and_safe_under_concurrency(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any) -> None:
    # 15% of 40 = 6 for everybody.
    ids = await _setup(app_client, admin_headers, make_member, **ON)
    await _day(allotment_usd=Decimal(40))
    got = await asyncio.gather(_topup(ids[A], 4), _topup(ids[B], 4), return_exceptions=True)
    assert sorted(type(g).__name__ for g in got) == ["TopupUnavailableError", "dict"]
    async with get_sessionmaker()() as s:
        assert len((await s.execute(select(BudgetTopup))).scalars().all()) == 1


async def test_admin_sees_topups_members_see_only_their_own(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any) -> None:
    ids = await _setup(app_client, admin_headers, make_member, **ON)
    await _day()
    await _topup(ids[A], 2, "科展資料分析")
    [t] = (await app_client.get("/admin/budget", headers=admin_headers)).json()["topups"]
    assert (t["email"], t["amount_usd"], t["purpose"]) == (A, 2, "科展資料分析")
    async with get_sessionmaker()() as s:
        mine = (await spending.member_spending(s, ids[A]))["quota"]
        other = (await spending.member_spending(s, ids[B]))["quota"]
    assert mine == {
        "status": "counting", "percent": 0, "resets_on": "2026-04-01",
        "topup": {"max_percent": 100, "left": 1},
        "sources": [{"kind": "personal", "name": None, "percent": 0, "expires_on": "2026-04-01", "note": None}],
    }
    assert other["topup"]["left"] == 2 and "科展" not in str(other)
    async with get_sessionmaker()() as s:
        assert await MemberService(s).delete(ids[A])
        await s.commit()
        assert (await s.execute(select(BudgetTopup))).scalars().all() == []
