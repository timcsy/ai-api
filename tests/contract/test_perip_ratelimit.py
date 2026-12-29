"""Contract tests for per-IP rate limit (FR-013, US6)."""
from __future__ import annotations

import pytest
from httpx import AsyncClient


async def _fail(client: AsyncClient, times: int) -> None:
    for i in range(times):
        r = await client.post("/auth/local/login", json={"email": f"x{i}@y.com", "password": "wrong"})
        assert r.status_code == 401, f"attempt {i + 1}: {r.status_code}"


@pytest.mark.asyncio
async def test_a_room_may_mistype_but_not_try_without_end(
    app_client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    """One address is a whole room (maintainer's decision, 2026-12-29: 100 a minute)."""
    right = {"email": "real@x.com", "password": "RealPass2026"}
    await app_client.post("/admin/members", headers=admin_headers, json={
        "email": right["email"], "provider": "local_password",
        "initial_password": right["password"], "send_invitation": False})
    await _fail(app_client, 99)
    assert (await app_client.post("/auth/local/login", json=right)).status_code == 200
    await _fail(app_client, 1)
    r = await app_client.post("/auth/local/login", json=right)  # locked, even when right
    assert (r.status_code, r.json()["error"]["code"]) == (429, "rate_limited")
