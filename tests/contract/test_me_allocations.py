"""GET /me/allocations."""
from __future__ import annotations

from datetime import UTC, datetime

import pytest
from httpx import AsyncClient

from ai_api.db import get_sessionmaker
from ai_api.models import ModelCatalog


async def _login(client: AsyncClient, admin_headers: dict[str, str], email: str = "claimer@x.com") -> dict:
    await client.post(
        "/admin/members",
        headers=admin_headers,
        json={"email": email, "provider": "local_password",
              "initial_password": "VerySafePass123", "send_invitation": False},
    )
    await client.post("/auth/local/login", json={"email": email, "password": "VerySafePass123"})
    return (await client.get("/me")).json()


async def _seed_caps(slug: str, capabilities: list[str]) -> None:
    sm = get_sessionmaker()
    now = datetime.now(UTC)
    async with sm() as s:
        s.add(ModelCatalog(
            slug=slug, provider=slug.split("/", 1)[0], display_name="M", family="x",
            description="", modality_input=["text"], modality_output=["text"],
            capabilities=capabilities, context_window=1024, cost_tier="low",
            recommended_for=[], tags=[], example_request={}, official_doc_url=None,
            status="active", deprecation_note=None, created_at=now, updated_at=now,
            default_access="open",
            self_service_enabled=False, self_service_default_quota=None,
        ))
        await s.commit()


@pytest.mark.asyncio
async def test_me_allocations_agent_compatible(
    app_client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    me = await _login(app_client, admin_headers, email="ac@x.com")
    mid = me["id"]
    await _seed_caps("azure/agent", ["chat", "responses"])   # available → true
    await _seed_caps("azure/plain", ["chat"])                # unknown → false
    # orphan: azure/ghost has NO catalog row → false
    for model in ("azure/agent", "azure/plain", "azure/ghost"):
        r = await app_client.post(
            "/admin/allocations", headers=admin_headers,
            json={"member_id": mid, "resource_model": model},
        )
        assert r.status_code in (200, 201), r.text

    rows = (await app_client.get("/me/allocations")).json()
    by_model = {a["resource_model"]: a for a in rows}
    assert by_model["azure/agent"]["agent_compatible"] is True
    assert by_model["azure/plain"]["agent_compatible"] is False
    assert by_model["azure/ghost"]["agent_compatible"] is False


# --- Phase 33 (046) US3: /me/allocations exposes cost cap + this-month spend --
@pytest.mark.asyncio
async def test_me_allocations_exposes_cost_cap_and_used(app_client: AsyncClient, admin_headers):
    from decimal import Decimal

    from ulid import ULID

    from ai_api.models import CallOutcome, CallRecord

    me = await _login(app_client, admin_headers, email="costview@x.com")
    r = await app_client.post("/admin/allocations", headers=admin_headers, json={
        "member_id": me["id"], "resource_model": "azure/gpt-x",
        "quota_cost_usd_per_month": "5.00",
    })
    assert r.status_code == 201, r.text
    aid = r.json()["id"]
    sm = get_sessionmaker()
    async with sm() as s:
        now = datetime.now(UTC)
        s.add(CallRecord(
            id=str(ULID()), request_id="x", allocation_id=aid, subject="costview@x.com",
            model="azure/gpt-x", started_at=now, finished_at=now, status_code=200,
            outcome=CallOutcome.success, cost_usd=Decimal("1.20"),
        ))
        await s.commit()
    rows = (await app_client.get("/me/allocations")).json()
    row = next(x for x in rows if x["id"] == aid)
    assert row["quota_cost_usd_per_month"] is not None
    assert Decimal(row["quota_cost_usd_per_month"]) == Decimal("5.00")
    assert Decimal(row["cost_used_this_month"]) == Decimal("1.20")
