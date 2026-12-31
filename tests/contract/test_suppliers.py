"""Suppliers own models; a catalogue entry is only the name we offer (spec 070)."""
from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from ai_api.db import get_sessionmaker
from ai_api.models import (
    AuditEventType,
    AuthAuditLog,
    BudgetConfig,
    CallOutcome,
    CallRecord,
    ModelCatalog,
    ProviderCredential,
)
from ai_api.services import suppliers

pytestmark = pytest.mark.asyncio
H = dict[str, str]
MODEL = "azure/gpt-6.1-terra"
ANSWER = {"id": "c", "object": "chat.completion", "choices": [], "usage": {
    "prompt_tokens": 1_000, "completion_tokens": 1_000, "total_tokens": 2_000}}


def catalog(slug: str = MODEL, **kw: Any) -> ModelCatalog:
    now = datetime.now(UTC)
    return ModelCatalog(**{
        "slug": slug, "provider": slug.split("/")[0], "display_name": "Terra", "family": "x",
        "description": "", "modality_input": ["text"], "modality_output": ["text"],
        "capabilities": [], "context_window": 1024, "cost_tier": "low", "recommended_for": [],
        "tags": [], "example_request": {}, "status": "active", "created_at": now,
        "updated_at": now, "default_access": "open", "self_service_enabled": True, **kw})


async def _get(c: AsyncClient, h: H, path: str) -> Any:
    r = await c.get(path, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


class World:
    """Terra at Azure, and the same model at a second supplier that sells points."""

    def __init__(self, c: AsyncClient, h: H) -> None:
        self.c, self.h = c, h

    async def build(self) -> World:
        c, h = self.c, self.h
        async with get_sessionmaker()() as s:
            s.add(catalog())
            s.add(BudgetConfig(
                id=1, total_amount=Decimal(100), currency="TWD", twd_per_usd=Decimal(32),
                start_date=date.today() - timedelta(days=100), end_date=date.today() + timedelta(days=200), month_weights=[1] * 12,
                reserve_percent=0, borrow_percent=0, member_alerts_enabled=False,
                updated_at=datetime.now(UTC)))
            await s.commit()
        self.azure = (await c.post("/admin/providers", headers=h, json={
            "provider": "azure", "label": "az", "api_key": "az-key-12345678"})).json()
        self.points = (await c.post("/admin/providers", headers=h, json={
            "provider": "openai", "label": "points", "api_key": "pt-key-12345678",
            "base_url": "https://points.example/v1"})).json()
        r = await c.post("/admin/prices", headers=h, json={
            "provider": "azure", "model": "gpt-6.1-terra", "input_per_1k": "0.001",
            "output_per_1k": "0.005", "effective_from": "2026-01-01T00:00:00Z"})
        assert r.status_code == 201
        self.at_azure = await self.add(self.azure["id"], "gpt-6.1-terra")
        self.at_points = await self.add(self.points["id"], "gpt-6.1-terra")
        r = await self.switch(self.at_azure["id"])
        assert r["ok"], r
        a = await c.post("/admin/allocations", headers=h,
                         json={"subject": "alice@example.com", "resource_model": MODEL})
        self.token = a.json()["token"]
        return self

    async def add(self, credential_id: str, name: str) -> dict[str, Any]:
        with patch("ai_api.services.suppliers.litellm_registry.fetch_latest", new=AsyncMock(return_value={})):
            r = await self.c.post("/admin/supplier-models", headers=self.h,
                                  json={"credential_id": credential_id, "name": name})
        assert r.status_code == 201, r.text
        return dict(r.json())

    async def switch(self, source_id: str, error: Exception | None = None, **more: Any) -> dict[str, Any]:
        self.call = AsyncMock(return_value=ANSWER, side_effect=error)
        with patch("ai_api.proxy.upstream.acompletion", new=self.call):
            r = await self.c.put("/admin/model-sources", headers=self.h,
                                 json={"slug": MODEL, "supplier_model_id": source_id, **more})
        assert r.status_code == 200, r.text
        return dict(r.json())

    async def set_supplier(self, credential: dict[str, Any], **patch_: Any) -> Any:
        return await self.c.patch(f"/admin/suppliers/{credential['supplier_id']}", headers=self.h, json=patch_)

    async def chat(self) -> AsyncMock:
        call = AsyncMock(return_value=ANSWER)
        with patch("ai_api.proxy.upstream.acompletion", new=call):
            r = await self.c.post("/v1/chat/completions", headers={"Authorization": f"Bearer {self.token}"},
                                  json={"model": "gpt-6.1-terra", "messages": [{"role": "user", "content": "hi"}]})
        assert r.status_code == 200, r.text
        return call


@pytest.fixture
async def world(app_client: AsyncClient, admin_headers: H) -> World:
    return await World(app_client, admin_headers).build()


async def _records() -> list[CallRecord]:
    async with get_sessionmaker()() as s:
        return list(await s.scalars(select(CallRecord).order_by(CallRecord.started_at)))


async def test_switching_changes_where_calls_go_and_what_they_cost(world: World) -> None:
    w = world
    assert (await w.set_supplier(w.points, points_per_usd=41, twd_per_point=1)).status_code == 200
    await w.chat()
    done = await w.switch(w.at_points["id"])
    assert done["ok"] is True
    # Tried on the new supplier before anything changed.
    assert w.call.await_args.kwargs["model"] == "openai/gpt-6.1-terra"
    assert w.call.await_args.kwargs["api_base"] == "https://points.example/v1"

    call = await w.chat()  # same key, same short name
    assert call.await_args.kwargs["model"] == "openai/gpt-6.1-terra"
    assert call.await_args.kwargs["api_key"] == "pt-key-12345678"

    before, after = await _records()
    assert (before.model, after.model) == (MODEL, MODEL)
    assert before.cost_usd == Decimal("0.006")
    assert abs(after.cost_usd - Decimal("0.0076875")) <= Decimal("0.0000005")
    assert before.supplier_id == w.azure["supplier_id"]
    assert after.supplier_id == w.points["supplier_id"]

    row = (await _get(w.c, w.h, "/admin/catalog/models"))[0]
    assert row["price"]["input_per_1k"] == "0.00128125"
    assert row["price_changed_at"] is not None
    # The public price stays what it is; only what we pay differs.
    listed = next(p for p in await _get(w.c, w.h, "/admin/prices") if p["slug"] == MODEL)
    assert Decimal(listed["current"]["input_per_1k"]) == Decimal("0.001")

    assert (await w.switch(w.at_azure["id"]))["ok"]
    assert Decimal((await _get(w.c, w.h, "/admin/catalog/models"))[0]["price"]["input_per_1k"]) == Decimal("0.001")


async def test_a_failing_supplier_is_not_switched_to(world: World) -> None:
    w = world
    await w.set_supplier(w.points, points_per_usd=41, twd_per_point=1)
    r = await w.switch(w.at_points["id"], error=RuntimeError("model not found pt-key-12345678"))
    assert r["ok"] is False and "model not found" in r["message"]
    assert "pt-key-12345678" not in json.dumps(r)
    row = (await _get(w.c, w.h, "/admin/model-sources"))["models"][0]
    assert row["current_id"] == w.at_azure["id"]


async def test_no_switch_without_a_complete_price(world: World) -> None:
    w = world
    assert (await w.set_supplier(w.points, points_per_usd=41)).status_code == 200
    r = await w.switch(w.at_points["id"])
    assert r["ok"] is False and "每點" in r["message"]
    w.call.assert_not_awaited()


async def test_the_page_compares_the_suppliers(world: World) -> None:
    w = world
    await w.set_supplier(w.points, points_per_usd=41, twd_per_point=1)
    row = (await _get(w.c, w.h, "/admin/model-sources"))["models"][0]
    options = {o["id"]: o for o in row["options"]}
    assert options[w.at_azure["id"]]["same_name"] and options[w.at_points["id"]]["same_name"]
    assert Decimal(options[w.at_azure["id"]]["price"]["input_per_1k"]) == Decimal("0.001")
    assert options[w.at_points["id"]]["price"]["input_per_1k"] == "0.00128125"
    assert options[w.at_points["id"]]["times"] == pytest.approx(1.28125)


async def test_a_model_in_use_or_its_supplier_cannot_be_taken_away(world: World) -> None:
    w = world
    r = await w.c.delete(f"/admin/supplier-models/{w.at_azure['id']}", headers=w.h)
    assert r.status_code == 409
    r = await w.set_supplier(w.azure, enabled=False)
    assert r.status_code == 409 and "Terra" in r.text
    assert (await w.c.delete(f"/admin/supplier-models/{w.at_points['id']}", headers=w.h)).status_code == 204
    # Its price must stay usable while a model runs on it.
    r = await w.set_supplier(w.azure, points_per_usd=41, twd_per_point=None)
    assert r.status_code == 409


async def test_the_annual_total_is_the_sum_of_the_enabled(world: World) -> None:
    w = world
    await w.set_supplier(w.azure, amount=1000, currency="TWD", enabled=True)
    await w.set_supplier(w.points, amount=10, currency="USD", enabled=False)
    b = await _get(w.c, w.h, "/admin/budget")
    assert b["config"]["total_amount"] == 1000 and b["total_from_suppliers"] is True
    await w.set_supplier(w.points, enabled=True)
    assert (await _get(w.c, w.h, "/admin/budget"))["config"]["total_amount"] == 1320
    # Saving the budget page with another number does not overrule it.
    cfg = {**(await _get(w.c, w.h, "/admin/budget"))["config"], "total_amount": 5, "twd_per_usd": 30}
    r = await w.c.put("/admin/budget", headers=w.h, json=cfg)
    assert r.json()["config"]["total_amount"] == 1300


async def test_the_period_is_the_suppliers_too(world: World) -> None:
    w = world

    async def period() -> tuple[str, str]:
        c = (await _get(w.c, w.h, "/admin/budget"))["config"]
        return c["start_date"], c["end_date"]

    before = await period()
    await w.set_supplier(w.azure, amount=1000, currency="TWD", enabled=True)
    assert await period() == before  # no dates given: the budget keeps its own
    await w.set_supplier(w.azure, start_date="2027-02-01", end_date="2027-12-31")
    await w.set_supplier(w.points, amount=10, enabled=False, start_date="2026-01-01", end_date="2028-01-31")
    assert await period() == ("2027-02-01", "2027-12-31")
    await w.set_supplier(w.points, enabled=True, start_date="2027-01-01", end_date="2027-06-30")
    assert await period() == ("2027-01-01", "2027-12-31")
    # Dates typed on the budget page do not overrule them.
    b = await _get(w.c, w.h, "/admin/budget")
    r = await w.c.put("/admin/budget", headers=w.h, json={**b["config"], "start_date": "2027-03-01"})
    assert r.json()["config"]["start_date"] == "2027-01-01"
    assert r.json()["period_from_suppliers"] is True
    # Longer than a budget can be: leave it as it was.
    await w.set_supplier(w.points, end_date="2031-06-30")
    assert await period() == ("2027-01-01", "2027-12-31")


async def test_suppliers_are_enough_to_start_a_budget(world: World) -> None:
    w = world
    await w.c.delete("/admin/budget", headers=w.h)
    await w.set_supplier(
        w.azure, amount=1000, currency="TWD", enabled=True, start_date="2027-02-01", end_date="2027-12-31"
    )
    b = await _get(w.c, w.h, "/admin/budget")
    assert b["config"] is None and b["total_from_suppliers"] is True
    assert (b["suggested"]["total_amount"], b["suggested"]["start_date"]) == (1000, "2027-02-01")


async def test_what_is_left_of_each(world: World) -> None:
    w = world
    today = datetime.now(UTC).date()
    await w.set_supplier(w.azure, amount=320, currency="TWD", start_date=str(today - timedelta(days=30)))
    async with get_sessionmaker()() as s:
        for days, cost in ((2, "3.5"), (60, "9")):
            at = datetime.now(UTC) - timedelta(days=days)
            s.add(CallRecord(id=f"r{days}", request_id="r", model=MODEL, started_at=at, finished_at=at,
                             status_code=200, outcome=CallOutcome.success, cost_usd=Decimal(cost),
                             supplier_id=w.azure["supplier_id"]))
        await s.commit()
    row = next(x for x in await _get(w.c, w.h, "/admin/suppliers") if x["id"] == w.azure["supplier_id"])
    assert row["amount_usd"] == 10 and row["spent_usd"] == 3.5 and row["percent"] == 35
    # US$3.5 in two days, US$6.5 left.
    assert str(today + timedelta(days=2)) <= row["runs_out_on"] <= str(today + timedelta(days=5))
    assert row["credentials"][0]["models"][0]["name"] == "gpt-6.1-terra"
    assert row["credentials"][0]["models"][0]["used_by"] == ["Terra"]


async def test_admins_hear_once_when_it_runs_low_or_ends(world: World) -> None:
    w = world
    end = datetime.now(UTC).date() + timedelta(days=5)
    await w.set_supplier(w.azure, amount=32, currency="TWD", end_date=str(end))
    async with get_sessionmaker()() as s:
        at = datetime.now(UTC)
        s.add(CallRecord(id="r", request_id="r", model=MODEL, started_at=at, finished_at=at, status_code=200,
                         outcome=CallOutcome.success, cost_usd=Decimal("0.85"),
                         supplier_id=w.azure["supplier_id"]))
        await s.commit()
        for _ in range(2):
            await suppliers.alert(s)
        told = [r.details for r in await s.scalars(
            select(AuthAuditLog).where(AuthAuditLog.event_type == AuditEventType.supplier_alert))]
    assert sorted((d["kind"], d["step"]) for d in told) == [("ends", 7), ("used", 80)]


async def test_the_other_supplier_keeps_the_model_visible(world: World) -> None:
    w = world
    await w.set_supplier(w.points, points_per_usd=41, twd_per_point=1)
    await w.switch(w.at_points["id"])
    await w.c.post(f"/admin/providers/{w.azure['id']}/disable", headers=w.h)
    assert (await _get(w.c, w.h, "/admin/catalog/models"))[0]["visibility"]["provider_has_credential"]
    await w.chat()


async def test_the_old_way_of_pinning_still_works(world: World) -> None:
    w = world
    other = (await w.c.post("/admin/providers", headers=w.h, json={
        "provider": "azure", "label": "az2", "api_key": "az-key-22345678"})).json()
    path = f"/admin/catalog/models/{MODEL}"
    r = await w.c.patch(path, headers=w.h, json={"provider_credential_id": other["id"]})
    assert r.status_code == 200, r.text
    row = (await _get(w.c, w.h, "/admin/model-sources"))["models"][0]
    now = next(o for o in row["options"] if o["id"] == row["current_id"])
    assert now["credential_id"] == other["id"]
    assert (await w.chat()).await_args.kwargs["api_key"] == "az-key-22345678"
    await w.c.patch(path, headers=w.h, json={"provider_credential_id": None})
    assert (await _get(w.c, w.h, "/admin/model-sources"))["models"][0]["current_id"] is None


async def test_editing_a_model_leaves_a_foreign_source_alone(world: World) -> None:
    w = world
    await w.set_supplier(w.points, points_per_usd=41, twd_per_point=1)
    await w.switch(w.at_points["id"])
    r = await w.c.patch(f"/admin/catalog/models/{MODEL}", headers=w.h, json={
        "display_name": "T", "provider_credential_id": w.points["id"]})
    assert r.status_code == 200, r.text
    assert (await w.chat()).await_args.kwargs["model"] == "openai/gpt-6.1-terra"


async def test_paid_tests_ask_first(world: World) -> None:
    w = world
    async with get_sessionmaker()() as s:
        m = await s.get(ModelCatalog, MODEL)
        assert m is not None
        m.modality_output = ["image"]
        await s.commit()
    await w.set_supplier(w.points, points_per_usd=41, twd_per_point=1)
    assert (await w.switch(w.at_points["id"])) == {"ok": False, "needs_confirmation": True}
    with patch("ai_api.proxy.upstream.aimage_generation", new=AsyncMock(return_value={})):
        assert (await w.switch(w.at_points["id"], acknowledge_billable=True))["ok"]


async def test_no_key_in_any_answer(world: World) -> None:
    w = world
    for path in ("/admin/suppliers", "/admin/model-sources"):
        text = json.dumps(await _get(w.c, w.h, path))
        assert "az-key" not in text and "pt-key" not in text
    async with get_sessionmaker()() as s:
        assert all(c.supplier_id for c in await s.scalars(select(ProviderCredential)))
