"""063 US3: group allowances on Postgres — what pays, what stops, what is shown."""
from __future__ import annotations

import asyncio
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, select, update

from ai_api.db import get_sessionmaker
from ai_api.models import CallOutcome, CallRecord, Member, PriceList
from ai_api.services import budget, budget_gate, spending
from ai_api.services.groups import GroupService
from ai_api.services.records import RecordsService
from tests.integration.test_budget_check import NOW, _calls, _setup, mails  # noqa: F401
from tests.integration.test_budget_gate import ON, A, B, _day, _quota, _try

OFF = {**ON, "enforce": False}


@pytest.fixture(autouse=True)
def _fresh(mails: list) -> Any:  # noqa: F811
    budget_gate.reset_cache()
    yield
    budget_gate.reset_cache()


async def _group(name: str, *member_ids: str, total: float = 20, share: float | None = 10, days: int | None = 3) -> str:
    async with get_sessionmaker()() as s:
        svc = GroupService(s)
        g = await svc.create({
            "name": name, "total_usd": Decimal(str(total)), "share_usd": share and Decimal(str(share)),
            "ends_at": days and NOW + timedelta(days=days)}, by=None)
        await svc.add(g.id, member_ids, by=None)
        await s.commit()
        return g.id


async def _use(ids: dict[str, str], who: str, model: str, cost: float) -> CallRecord:
    """Record a call the way the proxy does."""
    async with get_sessionmaker()() as s:
        row = await RecordsService(s).record_call(
            request_id="r", allocation_id=ids[f"{who}:{model}"], subject="x", model=model, started_at=NOW,
            status_code=200, outcome=CallOutcome.success, cost_usd=Decimal(str(cost)))
        await s.commit()
        return row


async def _temporary(member_id: str) -> None:
    async with get_sessionmaker()() as s:
        await s.execute(update(Member).where(Member.id == member_id).values(is_temporary=True, expires_at=NOW + timedelta(days=9999)))
        await s.commit()


async def test_soonest_group_pays_then_the_next_then_personal(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any) -> None:
    ids = await _setup(app_client, admin_headers, make_member, **ON)
    await _day()
    late, soon = await _group("late", ids[A], days=9, share=2), await _group("soon", ids[A], days=1, share=1)
    paid = [(r.allowance_source, r.allowance_id) for r in [await _use(ids, A, "azure/big", 1) for _ in range(4)]]
    assert paid == [("group", soon), ("group", late), ("group", late), ("personal", None)]
    q = await _quota(ids[A])  # 1 + 2 + 1 used of 1 + 2 + 5
    assert (q["percent"], q["status"]) == (50, "counting")
    assert [(x["kind"], x["name"], x["percent"]) for x in q["sources"]] == [
        ("group", "soon", 100), ("group", "late", 100), ("personal", None, 20)]


async def test_the_whole_group_shares_one_ceiling(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any) -> None:
    ids = await _setup(app_client, admin_headers, make_member, **OFF)
    await _day()
    await _temporary(ids[A])
    await _group("g", ids[A], ids[B], total=10, share=8)
    await _use(ids, B, "azure/big", 7)
    assert await _try(ids, A, "azure/big") is None
    await _use(ids, A, "azure/big", 3)
    msg = await _try(ids, A, "azure/day")  # 3 of their own 8, but the group is empty
    assert msg and "g" in msg and "額度" in msg
    q = await _quota(ids[A])
    assert (q["status"], q["percent"], q["topup"]) == ("stopped", 100, None)
    assert "總額度" in q["sources"][0]["note"]
    assert await _try(ids, B, "azure/big") is None  # an ordinary member, limits still off


async def test_leaked_code_cannot_cost_more_than_the_total(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any) -> None:
    """SC-004, with ten calls always in flight and limits switched off."""
    ids = await _setup(app_client, admin_headers, make_member, **OFF)
    await _day()
    await _temporary(ids[A])
    await _group("g", ids[A], total=5, share=None)

    async def one() -> int:
        if await _try(ids, A, "azure/big") is not None:
            return 0
        await _use(ids, A, "azure/big", 0.1)
        return 1

    done = sum([sum(await asyncio.gather(*(one() for _ in range(10)))) for _ in range(20)])
    assert 50 <= done <= 60


async def test_group_use_leaves_the_personal_quota_alone(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any) -> None:
    ids = await _setup(app_client, admin_headers, make_member, **ON, member_daily_cap_usd=Decimal(6))
    await _day()
    gid = await _group("g", ids[A], total=100, share=50)
    await _use(ids, A, "azure/big", 40)
    async with get_sessionmaker()() as s:
        assert await budget.member_usage(s, NOW) == {}
        await GroupService(s).remove(gid, [ids[A]], by=None)
        await s.commit()
    assert (await _quota(ids[A]))["percent"] == 0
    assert await _try(ids, A, "azure/big") is None


async def test_granted_money_works_while_everyone_else_is_saving(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any) -> None:
    ids = await _setup(app_client, admin_headers, make_member, **ON)
    await _group("g", ids[A])
    await _day(state="saving")
    assert await _try(ids, A, "azure/big") is None
    assert await _try(ids, B, "azure/big") is not None
    await _day(exhausted=True)
    msg = await _try(ids, A, "azure/big")
    assert msg and "年度" in msg


async def test_unpriced_models_cannot_use_a_group(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any) -> None:
    ids = await _setup(app_client, admin_headers, make_member, **OFF)
    await _temporary(ids[A])
    await _group("g", ids[A])
    async with get_sessionmaker()() as s:
        await s.execute(delete(PriceList).where(PriceList.model == "big"))
        await s.commit()
    budget_gate.reset_cache()
    msg = await _try(ids, A, "azure/big")
    assert msg and "定價" in msg
    assert await _try(ids, A, "azure/day") is None


async def test_when_the_check_breaks_only_temporary_accounts_stop(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    ids = await _setup(app_client, admin_headers, make_member, **ON)
    await _temporary(ids[A])
    await _group("g", ids[A], ids[B])

    async def boom(*_: Any, **__: Any) -> None:
        raise RuntimeError("db")
    monkeypatch.setattr(budget_gate.group_allowance, "of_member", boom)
    assert await _try(ids, A, "azure/day") is not None
    assert await _try(ids, B, "azure/day") is None


async def test_lookup_failure_never_loses_the_record(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    ids = await _setup(app_client, admin_headers, make_member, **ON)
    await _group("g", ids[A])

    async def boom(*_: Any, **__: Any) -> None:
        raise RuntimeError("db")
    monkeypatch.setattr("ai_api.services.group_allowance.of_member", boom)
    assert (await _use(ids, A, "azure/big", 1)).allowance_source == "personal"


async def test_free_and_failed_calls_use_no_allowance(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any) -> None:
    ids = await _setup(app_client, admin_headers, make_member, **ON)
    await _group("g", ids[A])
    assert (await _use(ids, A, "azure/big", 0)).allowance_id is None


async def test_total_cannot_drop_below_what_is_used(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any) -> None:
    ids = await _setup(app_client, admin_headers, make_member, **ON)
    gid = await _group("g", ids[A], total=20)
    await _use(ids, A, "azure/big", 6)
    r = await app_client.patch(f"/admin/groups/{gid}", headers=admin_headers, json={"total_usd": 5, "share_usd": None})
    assert r.status_code == 422 and r.json()["detail"]["error"]["code"] == "below_used"
    r = await app_client.patch(f"/admin/groups/{gid}", headers=admin_headers, json={"total_usd": 6, "share_usd": None})
    assert r.status_code == 200, r.text
    listed = (await app_client.get("/admin/groups", headers=admin_headers)).json()[0]
    assert (listed["total_usd"], listed["used_usd"]) == (6, 6)


async def test_promised_money_is_shown_next_to_the_budget(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any) -> None:
    ids = await _setup(app_client, admin_headers, make_member, **ON)
    await _group("g", ids[A], total=20)
    await _group("h", total=30)
    await _use(ids, A, "azure/big", 5)
    r = (await app_client.get("/admin/group-budget", headers=admin_headers)).json()
    assert r == {"budget_usd": 1200, "spent_usd": 5, "promised_usd": 45, "twd_per_usd": 32}


async def test_estimates_use_everything_a_person_has(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any) -> None:
    ids = await _setup(app_client, admin_headers, make_member, **ON)
    await _day()
    await _group("g", ids[A], share=10)
    await _use(ids, A, "azure/big", 4)
    async with get_sessionmaker()() as s:
        assert await budget_gate.position(s, ids[A]) == (Decimal(15), Decimal(4))
        assert await budget_gate.position(s, ids[B]) == (Decimal(5), Decimal(0))
        assert spending.utcnow() == NOW
        assert (await s.scalars(select(CallRecord.allowance_source))).all() == ["group"]
