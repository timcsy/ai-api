"""What an admin sees first: is there enough, where does it go, who needs me (spec 071)."""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select
from ulid import ULID

from ai_api.db import get_sessionmaker
from ai_api.models import (
    Allocation,
    AuditEventType,
    AuthAuditLog,
    BudgetConfig,
    BudgetDay,
    CallOutcome,
    CallRecord,
    ModelCatalog,
)
from ai_api.services import budget_gate, spending

pytestmark = pytest.mark.asyncio
H = dict[str, str]
TERRA, LUNA = "azure/terra", "azure/luna"


def _model(slug: str, **kw: Any) -> ModelCatalog:
    now = datetime.now(UTC)
    return ModelCatalog(**{
        "slug": slug, "provider": "azure", "display_name": slug.split("/")[1].title(), "family": "x",
        "description": "", "modality_input": ["text"], "modality_output": ["text"],
        "capabilities": [], "context_window": 1024, "cost_tier": "low", "recommended_for": [],
        "tags": [], "example_request": {}, "status": "active", "created_at": now,
        "updated_at": now, "default_access": "open", "self_service_enabled": True, **kw})


def _call(a: dict[str, Any], model: str, cost: str, tokens: int = 10, **kw: Any) -> CallRecord:
    now = datetime.now(UTC)
    return CallRecord(**{
        "id": str(ULID()), "request_id": str(ULID()), "allocation_id": a["id"], "subject": "x", "status_code": 200,
        "model": model, "outcome": CallOutcome.success, "started_at": now, "finished_at": now,
        "total_tokens": tokens, "prompt_tokens": tokens, "completion_tokens": 0,
        "cost_usd": Decimal(cost), "member_id": a["member_id"], **kw})


class World:
    def __init__(self, c: AsyncClient, h: H) -> None:
        self.c, self.h = c, h
        self.of: dict[str, dict[str, Any]] = {}
        self.key = ""

    async def allocation(self, who: str, model: str) -> dict[str, Any]:
        r = await self.c.post("/admin/allocations", headers=self.h,
                              json={"subject": f"{who}@example.com", "resource_model": model})
        assert r.status_code == 201, r.text
        return dict(r.json())

    async def add(self, *rows: Any) -> None:
        async with get_sessionmaker()() as s:
            s.add_all(rows)
            await s.commit()
        budget_gate.reset_cache()

    async def get(self, path: str) -> Any:
        r = await self.c.get(path, headers=self.h)
        assert r.status_code == 200, r.text
        return r.json()

    async def overview(self) -> Any:
        return await self.get("/admin/overview")

    async def person(self, who: str) -> Any:
        return (await self.get("/admin/members/money"))["members"][self.of[who]["member_id"]]


@pytest_asyncio.fixture
async def world(app_client: AsyncClient, admin_headers: H) -> World:
    w = World(app_client, admin_headers)
    today = spending.local_day_start(spending.utcnow()).date()
    await w.add(
        _model(TERRA), _model(LUNA, role="everyday", is_install_default=True),
        BudgetConfig(
            id=1, total_amount=Decimal(1200), currency="USD", twd_per_usd=Decimal(32),
            start_date=today - timedelta(days=100), end_date=today + timedelta(days=200),
            month_weights=[1] * 12, reserve_percent=0, borrow_percent=0, enforce=True,
            member_alerts_enabled=False, updated_at=datetime.now(UTC)),
        BudgetDay(day=today, state="ample", allotment_usd=Decimal(100), spent_usd=Decimal(0),
                  would_affect=0, quota_usd=Decimal(10), daily_cap_usd=Decimal(1000),
                  updated_at=datetime.now(UTC)),
    )
    for m in ("terra", "luna"):
        r = await app_client.post("/admin/prices", headers=admin_headers, json={
            "provider": "azure", "model": m, "input_per_1k": "0.001", "output_per_1k": "0.005",
            "effective_from": "2026-01-01T00:00:00Z"})
        assert r.status_code == 201
    r = await app_client.post("/admin/providers", headers=admin_headers,
                          json={"provider": "azure", "label": "az", "api_key": "az-key-12345678"})
    w.key = r.json()["id"]
    for who in ("ann", "bob"):
        w.of[who] = await w.allocation(who, TERRA)
    return w


async def test_money_not_tokens_decides_the_order_and_everything_adds_up(world: World) -> None:
    others = [await world.allocation(f"p{i}", TERRA) for i in range(6)]
    await world.add(
        _call(world.of["ann"], LUNA, "1", tokens=1_000_000),
        _call(world.of["bob"], TERRA, "8", tokens=10),
        *[_call(a, TERRA, "0.5") for a in others],
    )
    s = (await world.overview())["spending"]
    assert s["total_usd"] == 12
    assert [p["name"] for p in s["people"]][:2] == ["bob@example.com", "ann@example.com"]
    assert s["people"][0]["email"] == "bob@example.com"
    assert len(s["people"]) == 5
    assert s["people_count"] == 8
    assert sum(p["cost_usd"] for p in s["people"]) + s["people_rest_usd"] == pytest.approx(12)
    assert [m["name"] for m in s["models"]] == ["Terra", "Luna"]
    assert sum(m["cost_usd"] for m in s["models"]) + s["models_rest_usd"] == pytest.approx(12)


async def test_who_paid_is_never_left_out(world: World) -> None:
    bot = await world.allocation("bot", TERRA)
    async with get_sessionmaker()() as s:
        row = await s.get(Allocation, bot["id"])
        assert row is not None
        row.is_service_allocation = True
        await s.commit()
    await world.add(
        _call(bot, TERRA, "2"), _call(world.of["ann"], TERRA, "3"),
        _call(world.of["ann"], TERRA, "4", allowance_id="g1"),
        _call({"id": None, "member_id": None}, TERRA, "1"),  # their account is gone
    )
    o = await world.overview()
    assert o["spending"]["payers"] == {"personal_usd": 3, "group_usd": 4, "service_usd": 2, "removed_usd": 1}
    assert sum(o["spending"]["payers"].values()) == o["spending"]["total_usd"] == 10
    ann = await world.person("ann")
    assert (ann["personal_usd"], ann["group_usd"], ann["month_usd"]) == (3, 4, 7)


async def test_only_what_needs_attention_is_listed(world: World) -> None:
    assert (await world.overview())["attention"] == []
    r = await world.c.post(f"/admin/allocations/{world.of['bob']['id']}/pause", headers=world.h)
    assert r.status_code == 200
    await world.add(_model("azure/new"))
    items = (await world.overview())["attention"]
    assert {i["kind"] for i in items} == {"stopped", "unpriced"}
    stopped = next(i for i in items if i["kind"] == "stopped")
    assert stopped["allocation_id"] == world.of["bob"]["id"]
    assert "bob@example.com" in stopped["title"]
    r = await world.c.post(f"/admin/providers/{world.key}/disable", headers=world.h)
    assert r.status_code < 300, r.text
    assert "unreachable" in {i["kind"] for i in (await world.overview())["attention"]}


async def test_people_who_were_refused_are_counted(world: World) -> None:
    await world.add(
        _call(world.of["ann"], TERRA, "0", outcome=CallOutcome.rejected_budget, cost_usd=None),
        _call(world.of["ann"], TERRA, "0", outcome=CallOutcome.rejected_quota_exceeded, cost_usd=None),
        _call(world.of["bob"], TERRA, "0", outcome=CallOutcome.rejected_model_mismatch, cost_usd=None),
    )
    assert (await world.overview())["refused_7d"] == {"people": 1, "calls": 2}


async def test_the_percentage_is_the_one_that_stops_people(world: World) -> None:
    await world.add(_call(world.of["ann"], TERRA, "9.99"))
    assert (await world.person("ann"))["percent"] == 99
    async with get_sessionmaker()() as s:
        a = await s.get(Allocation, world.of["ann"]["id"])
        assert a is not None
        assert await budget_gate.check(s, a, TERRA) is None
    await world.add(_call(world.of["ann"], TERRA, "0.01"))
    assert (await world.person("ann"))["percent"] == 100
    async with get_sessionmaker()() as s:
        a = await s.get(Allocation, world.of["ann"]["id"])
        assert a is not None
        assert await budget_gate.check(s, a, TERRA)
    assert (await world.overview())["people_near_limit"] == {"used_up": 1, "close": 0}


async def test_an_admin_gives_more_and_takes_it_back(world: World) -> None:
    ann = world.of["ann"]["member_id"]
    await world.add(_call(world.of["ann"], TERRA, "10"))
    r = await world.c.post(f"/admin/members/{ann}/extra", headers=world.h,
                           json={"amount_usd": 10, "note": "專題"})
    assert r.status_code == 201, r.text
    now = await world.person("ann")
    assert (now["quota_usd"], now["percent"]) == (20, 50)
    async with get_sessionmaker()() as s:
        a = await s.get(Allocation, world.of["ann"]["id"])
        assert a is not None
        assert await budget_gate.check(s, a, TERRA) is None
        # Their own turns, and the pool everybody shares, are untouched.
        assert (await budget_gate.quota(s, ann))["topup"]["left"] == 2
        assert await budget_gate._platform_topups(s) == 0
        audits = list(await s.scalars(select(AuthAuditLog).where(
            AuthAuditLog.event_type == AuditEventType.budget_topup)))
        assert audits[0].actor_type.value == "admin"
    extra = (await world.get("/admin/budget"))["topups"][0]
    assert extra["by_admin"] is True
    r = await world.c.delete(f"/admin/members/{ann}/extra/{extra['id']}", headers=world.h)
    assert r.status_code == 204
    assert (await world.person("ann"))["quota_usd"] == 10


async def test_extra_needs_a_running_quota(world: World) -> None:
    async with get_sessionmaker()() as s:
        cfg = await s.get(BudgetConfig, 1)
        assert cfg is not None
        cfg.start_date = date.today() + timedelta(days=10)
        await s.commit()
    r = await world.c.post(f"/admin/members/{world.of['ann']['member_id']}/extra",
                           headers=world.h, json={"amount_usd": 10, "note": ""})
    assert r.status_code == 409
    money = await world.get("/admin/members/money")
    assert money["starts_on"]
    assert money["members"].get(world.of["ann"]["member_id"], {}).get("percent") is None


async def test_a_model_opens_only_after_it_answered(world: World) -> None:
    r = await world.c.post("/admin/supplier-models", headers=world.h,
                           json={"credential_id": world.key, "name": "sol"})
    source = r.json()["id"]
    r = await world.c.post("/admin/prices", headers=world.h, json={
        "provider": "azure", "model": "sol", "input_per_1k": "0.001", "output_per_1k": "0.005",
        "effective_from": "2026-01-01T00:00:00Z"})
    body = {"supplier_model_id": source, "display_name": "Sol"}
    call = "ai_api.services.model_test.upstream.acompletion"
    with patch(call, new=AsyncMock(side_effect=RuntimeError("DeploymentNotFound"))):
        r = await world.c.post("/admin/model-sources", headers=world.h, json=body)
    assert r.json()["ok"] is False and "DeploymentNotFound" in r.json()["message"]
    slugs = [m["slug"] for m in (await world.get("/admin/model-sources"))["models"]]
    assert "azure/sol" not in slugs
    with patch(call, new=AsyncMock(return_value={"id": "x"})):
        r = await world.c.post("/admin/model-sources", headers=world.h, json=body)
    assert r.json() == {"ok": True, "slug": "azure/sol"}
    row = next(m for m in (await world.get("/admin/model-sources"))["models"] if m["slug"] == "azure/sol")
    assert row["current_id"] == source
    with patch(call, new=AsyncMock(return_value={"id": "x"})):
        r = await world.c.post("/admin/model-sources", headers=world.h, json=body)
    assert r.json()["ok"] is False and "已經有" in r.json()["message"]
