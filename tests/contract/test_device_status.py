"""Spec 068: the Codex helper asks for its own member's use, with the computer's key."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update

from ai_api.api.deps import CSRF_HEADER
from ai_api.db import get_sessionmaker
from ai_api.models import Credential
from ai_api.services import device_status

URL = "/v1/device/status"
NOW = datetime(2026, 12, 30, 4, 0, tzinfo=UTC)


async def _sign_in(c: AsyncClient, admin: dict[str, str], computer: str = "own") -> dict[str, str]:
    password = "VerySafePass123"
    await c.post("/admin/members", headers=admin, json={
        "email": "a@x.com", "provider": "local_password", "initial_password": password, "send_invitation": False})
    await c.post("/auth/local/login", json={"email": "a@x.com", "password": password})
    started = (await c.post("/device/authorize", json={"device_label": "Codex on PC1"})).json()
    r = await c.post(f"/me/device/{started['user_code']}/approve", json={"computer": computer},
                     headers={CSRF_HEADER: c.cookies.get("aiapi_csrf") or ""})
    assert r.status_code == 204, r.text
    token = (await c.post("/device/token", json={"device_code": started["device_code"]})).json()["token"]
    return {"Authorization": f"Bearer {token}"}


async def _key() -> Credential:
    async with get_sessionmaker()() as s:
        return (await s.execute(select(Credential))).scalar_one()


async def _edit(**values: Any) -> None:
    async with get_sessionmaker()() as s:
        await s.execute(update(Credential).values(**values))
        await s.commit()


async def test_shows_the_same_numbers_as_the_personal_page(
    app_client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    key = await _sign_in(app_client, admin_headers)
    mine = (await app_client.get("/me/spending")).json()
    r = await app_client.get(URL, headers=key)
    assert r.status_code == 200, r.text
    got = r.json()
    assert (got["percent"], got["slowed"]) == (mine["quota"]["percent"], mine["slowed"])
    assert (got["computer"], got["expires_at"], got["notices"], got["models"]) == ("own", None, [], [])
    assert got["name"] and got["headline"] and got["detail"]


async def test_looking_does_not_count_as_using(app_client: AsyncClient, admin_headers: dict[str, str]) -> None:
    key = await _sign_in(app_client, admin_headers)
    before = (await _key()).last_used_at
    assert (await app_client.get(URL, headers=key)).status_code == 200
    assert (await _key()).last_used_at == before
    await app_client.get("/v1/models", headers=key)
    assert (await _key()).last_used_at != before


@pytest.mark.parametrize("kind", ["program", None])
async def test_a_key_not_made_by_signing_in_cannot_ask(
    app_client: AsyncClient, admin_headers: dict[str, str], kind: str | None
) -> None:
    key = await _sign_in(app_client, admin_headers)
    await _edit(kind=kind)
    r = await app_client.get(URL, headers=key)
    assert (r.status_code, r.json()["error"]["code"]) == (403, "not_a_device")


async def test_no_key_or_an_old_one(app_client: AsyncClient, admin_headers: dict[str, str]) -> None:
    assert (await app_client.get(URL)).status_code == 401
    key = await _sign_in(app_client, admin_headers, "public")
    assert (await app_client.get(URL, headers=key)).json()["computer"] == "public"
    await _edit(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    r = await app_client.get(URL, headers=key)
    assert (r.status_code, r.json()["error"]["code"]) == (401, "key_expired")


def _spending(**over: Any) -> dict[str, Any]:
    quota = {"status": "counting", "percent": 10, "enforced": True, "resets_on": "2027-01-01",
             "starts_on": None, "sources": [], **over.pop("quota", {})}
    return {"month_start": "2026-12-01T00:00:00+08:00", "month_usd": 1.0, "twd_per_usd": 32.0,
            "slowed": False, "alert": None, "quota": quota, **over}


@pytest.mark.parametrize(("over", "ids"), [
    ({}, []),
    ({"quota": {"percent": 79}}, []),
    ({"quota": {"percent": 80}}, ["used-80-2026-12"]),
    ({"quota": {"percent": 95}}, ["used-80-2026-12"]),  # the same event: shown once
    ({"quota": {"percent": 120}}, ["used-100-2026-12"]),
    ({"quota": {"percent": 60, "status": "saving"}}, ["saving-2026-12"]),
    ({"slowed": True, "alert": {"reasons": ["fast"]}}, ["slowed-2026-12-30"]),
    ({"alert": {"reasons": ["burst"]}}, ["unusual-2026-12-30"]),
    ({"quota": {"percent": None, "status": "not_started"}}, []),
])
def test_what_is_worth_a_notification(over: dict[str, Any], ids: list[str]) -> None:
    assert [n["id"] for n in device_status.notices(_spending(**over), None, NOW)] == ids


def test_says_when_a_shared_computer_is_about_to_sign_out() -> None:
    def ids(minutes: int) -> int:
        return len(device_status.notices(_spending(), NOW + timedelta(minutes=minutes), NOW))

    assert [ids(31), ids(29), ids(-1)] == [0, 1, 0]


async def test_a_computer_can_end_its_own_key(app_client: AsyncClient, admin_headers: dict[str, str]) -> None:
    key = await _sign_in(app_client, admin_headers)
    assert (await app_client.delete("/v1/device", headers=key)).status_code == 204
    assert (await _key()).revoked_at is not None
    assert (await app_client.get(URL, headers=key)).status_code == 401
    assert (await app_client.delete("/v1/device", headers=key)).status_code == 401


async def test_a_key_inside_a_program_cannot_be_ended_this_way(
    app_client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    key = await _sign_in(app_client, admin_headers)
    await _edit(kind="app")
    assert (await app_client.delete("/v1/device", headers=key)).status_code == 403
    assert (await _key()).revoked_at is None
