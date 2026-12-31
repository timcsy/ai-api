"""The higher prices reach the call records, and survive an edit of the price."""
from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from ai_api.db import get_sessionmaker
from ai_api.models import CallRecord, ModelCatalog

MODEL = "azure/gpt-6.1-terra"
RULES = {"cache_write": "1.25", "long": {"over": 272000, "input": "2", "cached": "2", "output": "1.5"}}


async def _seed(client: AsyncClient, admin: dict[str, str]) -> str:
    now = datetime.now(UTC)
    async with get_sessionmaker()() as s:
        s.add(ModelCatalog(
            slug=MODEL, provider="azure", display_name="t", family="x", description="",
            modality_input=["text"], modality_output=["text"], capabilities=["responses"],
            context_window=1024, cost_tier="low", recommended_for=[], tags=[], example_request={},
            official_doc_url=None, status="active", deprecation_note=None, created_at=now,
            updated_at=now, default_access="open", self_service_enabled=False,
            self_service_default_quota=None,
        ))
        await s.commit()
    await client.post("/admin/providers", headers=admin,
                      json={"provider": "azure", "label": "t", "api_key": "az-test-12345678"})
    with patch("ai_api.services.pricing.litellm_registry.surcharge_for", return_value=RULES):
        r = await client.post("/admin/prices", headers=admin, json={
            "provider": "azure", "model": "gpt-6.1-terra", "input_per_1k": "0.001",
            "output_per_1k": "0.005", "cached_input_per_1k": "0.00005",
            "effective_from": "2026-01-01T00:00:00Z"})
    assert r.status_code == 201, r.text
    assert r.json()["surcharge"] == RULES
    a = await client.post("/admin/allocations", headers=admin,
                          json={"subject": "alice@example.com", "resource_model": MODEL})
    return str(a.json()["token"])


async def _cost() -> tuple[Decimal | None, int | None]:
    async with get_sessionmaker()() as s:
        r = (await s.execute(select(CallRecord))).scalar_one()
        return r.cost_usd, r.cached_tokens


@pytest.mark.asyncio
async def test_a_very_long_responses_call(app_client: AsyncClient, admin_headers: dict[str, str]) -> None:
    token = await _seed(app_client, admin_headers)
    answer = {"id": "r", "object": "response", "output": [], "usage": {
        "input_tokens": 302_000, "output_tokens": 1_000, "total_tokens": 303_000,
        "input_tokens_details": {"cached_tokens": 300_000, "cache_write_tokens": 1_000}}}
    with patch("ai_api.proxy.upstream.aresponses", new=AsyncMock(return_value=answer)):
        r = await app_client.post("/v1/responses", headers={"Authorization": f"Bearer {token}"},
                                  json={"model": MODEL, "input": "hi"})
    assert r.status_code == 200, r.text
    assert await _cost() == (Decimal("0.042"), 300_000)


@pytest.mark.asyncio
async def test_chat_gets_the_cache_discount_too(app_client: AsyncClient, admin_headers: dict[str, str]) -> None:
    token = await _seed(app_client, admin_headers)
    answer = {"id": "c", "object": "chat.completion", "choices": [], "usage": {
        "prompt_tokens": 10_000, "completion_tokens": 0, "total_tokens": 10_000,
        "prompt_tokens_details": {"cached_tokens": 8_000, "cache_write_tokens": 2_000}}}
    with patch("ai_api.proxy.upstream.acompletion", new=AsyncMock(return_value=answer)):
        r = await app_client.post("/v1/chat/completions", headers={"Authorization": f"Bearer {token}"},
                                  json={"model": MODEL, "messages": [{"role": "user", "content": "hi"}]})
    assert r.status_code == 200, r.text
    assert await _cost() == (Decimal("0.0029"), 8_000)


@pytest.mark.asyncio
async def test_a_new_price_keeps_the_rules(app_client: AsyncClient, admin_headers: dict[str, str]) -> None:
    await _seed(app_client, admin_headers)
    with patch("ai_api.services.pricing.litellm_registry.surcharge_for", return_value=None):
        r = await app_client.post("/admin/prices", headers=admin_headers, json={
            "provider": "azure", "model": "gpt-6.1-terra", "input_per_1k": "0.002",
            "output_per_1k": "0.01", "effective_from": "2026-02-01T00:00:00Z"})
    assert r.json()["surcharge"] == RULES
    row = next(x for x in (await app_client.get("/admin/prices", headers=admin_headers)).json() if x["slug"] == MODEL)
    assert row["current"]["surcharge"] == RULES
    history = (await app_client.get("/admin/prices/history", headers=admin_headers,
                                    params={"provider": "azure", "model": "gpt-6.1-terra"})).json()
    assert [h["surcharge"] for h in history] == [RULES, RULES]
