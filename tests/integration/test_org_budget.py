"""064 US3: an organisation's own limit. Postgres; the clock stands at 2026-03-20."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from ulid import ULID

from ai_api.db import get_sessionmaker
from ai_api.models import (
    Allocation,
    AuditEventType,
    AuthAuditLog,
    CallOutcome,
    CallRecord,
    Member,
    Organization,
)
from ai_api.services import budget, budget_gate, spending
from tests.integration.test_budget_check import NOW, _check, _setup, mails  # noqa: F401
from tests.integration.test_budget_gate import ON, A, B, _day, _fresh, _quota, _try  # noqa: F401

Client = tuple[AsyncClient, dict[str, str], Any]


@pytest.fixture
def http(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any) -> Client:
    return app_client, admin_headers, make_member


async def _orgs(http: Client, *, cfg: dict[str, Any] | None = None, total: int = 1200, **limits: Any) -> dict[str, str]:
    """A is in an organisation with these limits; B stays in the default one."""
    ids = await _setup(*http, total=total, **(cfg or {}))
    async with get_sessionmaker()() as s:
        s.add(Organization(id="default", name="預設", created_at=NOW))
        s.add(Organization(id="o2", name="分部", created_at=NOW))
        await s.execute(update(Member).where(Member.id == ids[A]).values(org_id="o2"))
        await s.commit()
    if limits:
        r = await http[0].patch("/admin/organizations/o2", headers=http[1], json=limits)
        assert r.status_code == 200, r.text
    return ids


async def _spend(ids: dict[str, str], who: str, cost: float, *, days_ago: float = 1, model: str = "azure/big") -> None:
    at = NOW - timedelta(days=days_ago)
    async with get_sessionmaker()() as s:
        s.add(CallRecord(
            id=str(ULID()), request_id=str(ULID()), allocation_id=ids[f"{who}:{model}"], subject="x", model=model,
            started_at=at, finished_at=at, status_code=200, outcome=CallOutcome.success, prompt_tokens=1000,
            completion_tokens=5, total_tokens=1005, cost_usd=Decimal(str(cost)), error_message=None,
            member_id=ids[who], org_id="o2" if who == A else "default"))
        await s.commit()


async def test_everyday_models_go_on_after_the_limit(http: Client) -> None:
    ids = await _orgs(http, limit_usd=10, when_used_up="everyday")  # the platform does not enforce anything
    await _spend(ids, A, 9.99)
    assert await _try(ids, A, "azure/big") is None
    await _spend(ids, A, 0.01)
    msg = await _try(ids, A, "azure/big")
    assert msg and "組織" in msg and "Day" in msg and "加額" not in msg
    assert await _try(ids, A, "azure/day") is None
    assert (await _quota(ids[A]))["status"] == "org_saving"
    for model in ("azure/big", "azure/day"):
        assert await _try(ids, B, model) is None


async def test_or_everything_stops(http: Client) -> None:
    ids = await _orgs(http, limit_usd=10, when_used_up="stop")
    await _spend(ids, A, 10)
    for model in ("azure/big", "azure/day"):
        msg = await _try(ids, A, model)
        assert msg and "組織" in msg
        assert await _try(ids, B, model) is None
    q = await _quota(ids[A])
    assert (q["status"], q["percent"], q["enforced"]) == ("org_stopped", 100, True)


@pytest.mark.parametrize("when", ["everyday", "stop"])
async def test_temporary_accounts_always_stop(http: Client, when: str) -> None:
    ids = await _orgs(http, limit_usd=10, when_used_up=when)
    async with get_sessionmaker()() as s:
        await s.execute(update(Member).where(Member.id == ids[A]).values(is_temporary=True))
        await s.commit()
    r = await http[0].post("/admin/groups?org_id=o2", headers=http[1], json={"name": "研習", "total_usd": 5})
    await http[0].post(f"/admin/groups/{r.json()['id']}/members", headers=http[1], json={"member_ids": [ids[A]]})
    assert await _try(ids, A, "azure/day") is None  # the group pays
    await _spend(ids, A, 10)
    msg = await _try(ids, A, "azure/day")  # the group still has money, its organisation does not
    assert msg and "組織" in msg


async def test_service_calls_count_and_stop_too(http: Client) -> None:
    ids = await _orgs(http, limit_usd=10, when_used_up="stop")
    async with get_sessionmaker()() as s:
        await s.execute(update(Allocation).where(Allocation.member_id == ids[A]).values(is_service_allocation=True))
        await s.commit()
    assert await _try(ids, A, "azure/big") is None
    await _spend(ids, A, 10)
    assert await _try(ids, A, "azure/big")


async def test_a_model_without_a_price_could_not_be_counted(http: Client) -> None:
    ids = await _orgs(http, limit_usd=10)
    r = await http[0].post("/admin/catalog/models", headers=http[1], json={
        "slug": "azure/new", "provider": "azure", "display_name": "New", "description": "d",
        "capabilities": ["chat"], "recommended_for": ["coding"]})
    assert r.status_code == 201, r.text
    for who, mine in ((A, ids[A]), (B, ids[B])):
        r = await http[0].post("/admin/allocations", headers=http[1], json={"member_id": mine, "resource_model": "azure/new"})
        ids[f"{who}:azure/new"] = r.json()["id"]
    budget_gate.reset_cache()
    msg = await _try(ids, A, "azure/new")
    assert msg and "定價" in msg
    assert await _try(ids, B, "azure/new") is None


async def test_the_platform_being_short_is_not_their_problem(http: Client) -> None:
    ids = await _orgs(http, cfg=ON, limit_usd=100)
    await _day(state="saving", exhausted=True)
    assert await _try(ids, B, "azure/big")
    assert await _try(ids, A, "azure/big") is None
    await _spend(ids, A, 5)  # the platform's monthly quota, as nothing else was said
    msg = await _try(ids, A, "azure/big")
    assert msg and "本月的額度已用完" in msg


async def test_a_monthly_quota_of_their_own(http: Client) -> None:
    ids = await _orgs(http, limit_usd=100)  # again without the platform enforcing
    r = await http[0].patch("/admin/organization?org_id=o2", headers=http[1], json={"member_quota_usd": 2})
    assert (r.status_code, r.json()["member_quota_usd"]) == (200, 2)
    await _spend(ids, A, 1)
    q = await _quota(ids[A])
    assert (q["percent"], q["enforced"], q["topup"]) == (50, True, {"max_percent": 100, "left": 2})
    await _spend(ids, A, 1)
    assert await _try(ids, A, "azure/big")
    assert await _try(ids, A, "azure/day") is None
    async with get_sessionmaker()() as s:
        assert (await budget_gate.add_topup(s, ids[A], "報告", percent=50))["percent"] == 66
    assert await _try(ids, A, "azure/big") is None


async def test_what_is_set_aside_leaves_the_platforms_pool(http: Client) -> None:
    ids = await _orgs(http, cfg={"member_alerts_enabled": False})
    await _spend(ids, A, 30)
    await _spend(ids, B, 7)

    async def seen() -> dict[str, Any]:
        async with get_sessionmaker()() as s:
            cfg = await budget.get_config(s)
            assert cfg is not None
            return await budget.overview(s, cfg)

    before = await seen()
    assert (before["total_usd"], before["spent_usd"], before["organizations_usd"]) == (1200, 37, 0)
    await http[0].patch("/admin/organizations/o2", headers=http[1], json={"limit_usd": 200})
    o = await seen()
    assert (o["total_usd"], o["spent_usd"], o["organizations_usd"]) == (1000, 7, 200)
    await _spend(ids, A, 220)  # everyday models went on: what is gone is gone for everybody
    o = await seen()
    assert (o["total_usd"], o["spent_usd"], o["organizations_usd"]) == (950, 7, 250)
    await http[0].patch("/admin/organizations/o2", headers=http[1], json={"limit_usd": 5000})
    o = await seen()  # allowed, with a warning on the page
    assert (o["total_usd"], o["exhausted"]) == (0, True)


async def test_only_this_period_counts(http: Client) -> None:
    ids = await _orgs(http, limit_usd=10, when_used_up="stop")
    await _spend(ids, A, 50, days_ago=30)  # the budget began on the first of March
    assert await _try(ids, A, "azure/big") is None


async def test_without_a_budget_the_calendar_year_counts(http: Client) -> None:
    ids = await _orgs(http, total=0, limit_usd=10, when_used_up="stop")
    await _spend(ids, A, 50, days_ago=100)
    assert await _try(ids, A, "azure/big") is None
    await _spend(ids, A, 10, days_ago=60)
    assert await _try(ids, A, "azure/big")


async def test_what_each_kind_of_admin_sees(http: Client) -> None:
    ids = await _orgs(http, limit_usd=100)
    await _spend(ids, A, 14, days_ago=2)
    await _spend(ids, B, 3)
    c, h, _ = http
    full = (await c.get("/admin/organizations/o2", headers=h)).json()
    assert (full["limit_usd"], full["spent_usd"], full["when_used_up"]) == (100, 14, "everyday")
    assert full["runs_out_on"] == "2026-05-02"  # 86 left at 2 a day
    assert full["platform"] == {"total_usd": 1200, "organizations_usd": 100, "others_spent_usd": 3}
    own = (await c.get("/admin/organization?org_id=o2", headers=h)).json()
    assert "platform" not in own and own["spent_usd"] == 14
    left = (await c.get("/admin/group-budget?org_id=o2", headers=h)).json()
    assert (left["budget_usd"], left["spent_usd"]) == (100, 14)
    listed = {o["id"]: o for o in (await c.get("/admin/organizations", headers=h)).json()}
    assert (listed["default"]["limit_usd"], listed["default"]["spent_usd"]) == (None, 3)


@pytest.mark.parametrize("body", [{"limit_usd": 0}, {"limit_usd": -1}, {"when_used_up": "explode"}])
async def test_nonsense_is_refused(http: Client, body: dict[str, Any]) -> None:
    await _orgs(http)
    assert (await http[0].patch("/admin/organizations/o2", headers=http[1], json=body)).status_code == 422


async def test_a_quota_needs_a_limit_and_leaves_with_it(http: Client) -> None:
    await _orgs(http)
    c, h, _ = http
    r = await c.patch("/admin/organization?org_id=o2", headers=h, json={"member_quota_usd": 2})
    assert (r.status_code, r.json()["detail"]["error"]["code"]) == (409, "no_limit")
    await c.patch("/admin/organizations/o2", headers=h, json={"limit_usd": 9})
    await c.patch("/admin/organization?org_id=o2", headers=h, json={"member_quota_usd": 2})
    r = await c.patch("/admin/organizations/o2", headers=h, json={"limit_usd": None})
    assert (r.json()["limit_usd"], r.json()["member_quota_usd"]) == (None, None)


async def test_admins_hear_once_at_each_step(http: Client, mails: list[dict[str, Any]]) -> None:  # noqa: F811
    ids = await _orgs(http, cfg={"member_alerts_enabled": False}, limit_usd=10)
    async with get_sessionmaker()() as s:
        await s.execute(update(Member).where(Member.id == ids[A]).values(is_org_admin=True))
        await s.commit()

    async def told() -> list[int]:
        await _check()
        async with get_sessionmaker()() as s:
            rows = await s.scalars(select(AuthAuditLog).where(
                AuthAuditLog.event_type == AuditEventType.org_budget_alert).order_by(AuthAuditLog.created_at))
            return [r.details["step"] for r in rows if r.details]

    await _spend(ids, A, 7.9)
    assert await told() == []
    await _spend(ids, A, 0.1)
    assert await told() == [80]
    assert await told() == [80]
    await _spend(ids, A, 5)
    assert await told() == [80, 100]
    assert await told() == [80, 100]
    assert [m["to"] for m in mails] == [A, A]
    assert "分部" in mails[0]["subject"]
    # raising the limit starts over
    await http[0].patch("/admin/organizations/o2", headers=http[1], json={"limit_usd": 16})
    assert await told() == [80, 100, 80]


async def test_a_failure_does_not_stop_ordinary_members(http: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    ids = await _orgs(http, limit_usd=10, when_used_up="stop")
    await _spend(ids, A, 10)

    async def broken(*_: Any, **__: Any) -> None:
        raise RuntimeError("database away")

    monkeypatch.setattr(budget_gate.org_budget, "of_org", broken)
    assert await _try(ids, A, "azure/day") is None
    assert spending.utcnow() == NOW
