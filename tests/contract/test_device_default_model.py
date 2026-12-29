"""058 US3: which model a new Codex install starts with."""
from __future__ import annotations

import itertools

import pytest
from httpx import AsyncClient

from tests.contract.test_device_multi_alloc import _alloc, _csrf, _login
from tests.contract.test_model_roles_api import _model, _role


async def _install(c: AsyncClient, ids: list[str]) -> str:
    auth = (await c.post("/device/authorize", json={"device_label": "Codex"})).json()
    r = await c.post(f"/me/device/{auth['user_code']}/approve", headers=_csrf(c), json={"allocation_ids": ids})
    assert r.status_code == 204, r.text
    return (await c.post("/device/token", json={"device_code": auth["device_code"]})).json()["model"]


@pytest.fixture
async def allocs(app_client: AsyncClient, admin_headers: dict[str, str]) -> dict[str, str]:
    mid = await _login(app_client, admin_headers, "a@x.com")
    out = {}
    for name in ("day", "alt", "pro"):
        await _model(app_client, admin_headers, f"azure/{name}")
        out[name] = await _alloc(app_client, admin_headers, mid, f"azure/{name}")
    return out


async def test_default_wins_whatever_the_order(app_client: AsyncClient, admin_headers: dict[str, str], allocs: dict[str, str]) -> None:
    await _role(app_client, admin_headers, "azure/day", "everyday", True)
    await _role(app_client, admin_headers, "azure/alt", "everyday")
    for order in itertools.permutations(allocs.values()):
        assert await _install(app_client, list(order)) == "day"


async def test_default_wins_even_when_an_older_page_did_not_tick_it(app_client: AsyncClient, admin_headers: dict[str, str], allocs: dict[str, str]) -> None:
    await _role(app_client, admin_headers, "azure/day", "everyday", True)
    await _role(app_client, admin_headers, "azure/alt", "everyday")
    # Spec 061: the key reaches the default anyway.
    assert await _install(app_client, [allocs["pro"], allocs["alt"]]) == "day"
    assert await _install(app_client, []) == "day"


async def test_unconfigured_is_unchanged(app_client: AsyncClient, allocs: dict[str, str]) -> None:
    assert await _install(app_client, [allocs["pro"], allocs["day"]]) == "pro"
    assert await _install(app_client, [allocs["day"], allocs["pro"]]) == "day"
