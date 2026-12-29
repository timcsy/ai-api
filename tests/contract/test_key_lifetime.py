"""Spec 061 US6: shared-computer keys expire; forgotten keys switch off; program keys do not."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from ulid import ULID

from ai_api.api.deps import CSRF_HEADER
from ai_api.db import get_sessionmaker
from ai_api.models import (
    AuditEventType,
    AuthAuditLog,
    Credential,
    Member,
    MemberProvider,
    MemberStatus,
)
from ai_api.services import key_upkeep
from ai_api.services.allocations import AllocationService

NOW = datetime.now(UTC)


async def _login(c: AsyncClient, admin: dict[str, str], email: str) -> tuple[str, dict[str, str]]:
    password = "VerySafePass123"
    await c.post("/admin/members", headers=admin, json={
        "email": email, "provider": "local_password", "initial_password": password, "send_invitation": False})
    await c.post("/auth/local/login", json={"email": email, "password": password})
    return (await c.get("/me")).json()["id"], {CSRF_HEADER: c.cookies.get("aiapi_csrf") or ""}


async def _sign_in(c: AsyncClient, csrf: dict[str, str], body: dict[str, Any], label: str = "Codex on PC1") -> tuple[str, dict[str, Any]]:
    started = (await c.post("/device/authorize", json={"device_label": label})).json()
    summary = (await c.get(f"/me/device/{started['user_code']}")).json()
    r = await c.post(f"/me/device/{started['user_code']}/approve", headers=csrf, json=body)
    assert r.status_code == 204, r.text
    return (await c.post("/device/token", json={"device_code": started["device_code"]})).json()["token"], summary


async def _models(c: AsyncClient, token: str) -> Any:
    return await c.get("/v1/models", headers={"Authorization": f"Bearer {token}"})


async def _edit(**values: Any) -> None:
    async with get_sessionmaker()() as s:
        await s.execute(update(Credential).values(**values))
        await s.commit()


async def test_shared_computer_key_stops_after_twelve_hours(
    app_client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    _id, csrf = await _login(app_client, admin_headers, "a@x.com")
    token, _ = await _sign_in(app_client, csrf, {"computer": "public"})
    assert (await _models(app_client, token)).status_code == 200
    key = (await app_client.get("/me/credentials")).json()[0]
    lasts = datetime.fromisoformat(key["expires_at"]) - datetime.fromisoformat(key["created_at"])
    assert (key["kind"], lasts) == ("public_device", timedelta(hours=12))
    await _edit(expires_at=NOW - timedelta(seconds=1))
    r = await _models(app_client, token)
    assert (r.status_code, r.json()["error"]["code"]) == (401, "key_expired")
    assert "重新登入" in r.json()["error"]["message"]
    call = await app_client.post(
        "/v1/chat/completions", headers={"Authorization": f"Bearer {token}"},
        json={"model": "m", "messages": [{"role": "user", "content": "x"}]})
    assert (call.status_code, call.json()["error"]["code"]) == (401, "key_expired")
    assert (await app_client.get("/me/credentials")).json()[0]["status"] == "expired"


async def test_own_computer_and_program_keys_do_not_expire(
    app_client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    _id, csrf = await _login(app_client, admin_headers, "a@x.com")
    await _sign_in(app_client, csrf, {"computer": "own"})
    await _sign_in(app_client, csrf, {"allocation_ids": []})  # a page loaded before this change
    assert (await app_client.post("/me/credentials", headers=csrf, json={"name": "script"})).status_code == 201
    got = {(k["kind"], k["expires_at"]) for k in (await app_client.get("/me/credentials")).json()}
    assert got == {("own_device", None), ("program", None)}


async def test_computer_used_by_several_people_is_suggested_as_shared(
    app_client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    seen = []
    for i in range(3):
        _id, csrf = await _login(app_client, admin_headers, f"p{i}@x.com")
        _t, summary = await _sign_in(app_client, csrf, {"computer": "own"})
        seen.append(summary["suggested_computer"])
    assert seen == ["own", "own", "public"]
    _t, other = await _sign_in(app_client, csrf, {"computer": "own"}, label="Codex on MINE")
    assert other["suggested_computer"] == "own"


async def _keys(*specs: tuple[str, str | None, int, int | None]) -> str:
    """(name, kind, created days ago, last used days ago)."""
    async with get_sessionmaker()() as s:
        m = Member(
            id=str(ULID()), email=f"{ULID()}@x.com", provider=MemberProvider.external, display_name="p",
            status=MemberStatus.active, created_at=NOW, created_by="t",
        )
        s.add(m)
        await s.flush()
        for i, (name, kind, created, used) in enumerate(specs):
            s.add(Credential(
                id=str(ULID()), member_id=m.id, name=name, kind=kind, token_fingerprint=f"{m.id}{i}", token_prefix="p",
                created_at=NOW - timedelta(days=created),
                last_used_at=None if used is None else NOW - timedelta(days=used)))
        await s.commit()
        return m.id


async def test_only_forgotten_keys_are_switched_off(app_client: AsyncClient) -> None:
    member_id = await _keys(
        ("idle-device", "own_device", 200, 91),
        ("used-device", "own_device", 200, 89),
        ("new-device", "own_device", 89, None),
        ("unused-device", "own_device", 91, None),
        ("idle-program", "program", 200, 150),
        ("unused-program", "program", 200, None),
        ("old-never-used", None, 91, None),
        ("old-used-once", None, 200, 150),
    )
    async with get_sessionmaker()() as s:
        svc = AllocationService(s)
        a = (await svc.create(member_id=member_id, resource_model="m")).allocation
        a.is_service_allocation = True
        c, _t = await svc.create_member_credential(member_id, "service", [a.id])
        c.kind, c.created_at = None, NOW - timedelta(days=300)
        await s.commit()
        due = {"idle-device", "unused-device", "old-never-used"}
        assert {k.name for k in await key_upkeep.idle_keys(s)} == due
        assert await key_upkeep.disable_idle_keys(s) == 3
        assert await key_upkeep.disable_idle_keys(s) == 0
        off = await s.execute(select(Credential.name).where(Credential.disabled_at.is_not(None)))
        assert set(off.scalars()) == due
        logged = await s.execute(
            select(AuthAuditLog).where(AuthAuditLog.event_type == AuditEventType.credential_disabled_idle))
        assert len(list(logged.scalars())) == 3


async def test_admin_can_restore_a_switched_off_key(
    app_client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    member_id, csrf = await _login(app_client, admin_headers, "a@x.com")
    token, _ = await _sign_in(app_client, csrf, {"computer": "own"})
    await _edit(created_at=NOW - timedelta(days=100), last_used_at=None)
    async with get_sessionmaker()() as s:
        assert await key_upkeep.disable_idle_keys(s) == 1
    assert (await _models(app_client, token)).json()["error"]["code"] == "key_expired"
    key = (await app_client.get(f"/admin/members/{member_id}/credentials", headers=admin_headers)).json()[0]
    assert key["status"] == "disabled"
    r = await app_client.post(f"/admin/credentials/{key['id']}/restore", headers=admin_headers)
    assert (r.status_code, r.json()["status"]) == (200, "active")
    assert (await _models(app_client, token)).status_code == 200
    async with get_sessionmaker()() as s:
        assert await key_upkeep.disable_idle_keys(s) == 0  # not switched off again the next day


async def test_new_key_without_models_can_be_renamed(
    app_client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    _id, csrf = await _login(app_client, admin_headers, "a@x.com")
    key = (await app_client.post("/me/credentials", headers=csrf, json={"name": "script"})).json()
    r = await app_client.patch(f"/me/credentials/{key['id']}", headers=csrf, json={"name": "nightly"})
    assert (r.status_code, r.json().get("name")) == (200, "nightly")


async def test_idle_program_key_is_flagged_not_stopped(
    app_client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    _id, csrf = await _login(app_client, admin_headers, "a@x.com")
    token = (await app_client.post("/me/credentials", headers=csrf, json={"name": "script"})).json()["token"]
    assert (await app_client.get("/me/credentials")).json()[0]["idle"] is False
    await _edit(created_at=NOW - timedelta(days=100))
    assert (await app_client.get("/me/credentials")).json()[0]["idle"] is True
    assert (await _models(app_client, token)).status_code == 200


@pytest.mark.parametrize("change", [{"disabled_at": NOW}, {"expires_at": NOW - timedelta(days=1)}])
async def test_reissuing_cannot_revive_a_stopped_key(
    app_client: AsyncClient, admin_headers: dict[str, str], change: dict[str, Any]
) -> None:
    _id, csrf = await _login(app_client, admin_headers, "a@x.com")
    await _sign_in(app_client, csrf, {"computer": "public"})
    await _edit(**change)
    key = (await app_client.get("/me/credentials")).json()[0]
    assert (await app_client.post(f"/me/credentials/{key['id']}/rotate", headers=csrf)).status_code == 409


@pytest.fixture
def mails(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str, str]]:
    sent: list[tuple[str, str, str]] = []

    async def fake(_db: Any, *, to: str, subject: str, body: str) -> bool:
        sent.append((to, subject, body))
        return True

    monkeypatch.setattr(key_upkeep, "send_member_email", fake)
    return sent


async def test_switching_off_tells_the_owner_once(app_client: AsyncClient, mails: list[tuple[str, str, str]]) -> None:
    await _keys(("old-a", "own_device", 200, 91), ("old-b", None, 91, None), ("fine", "own_device", 200, 1))
    async with get_sessionmaker()() as s:
        assert await key_upkeep.disable_and_tell(s) == (2, 1, [])
        assert await key_upkeep.disable_and_tell(s) == (0, 0, [])
    [(_to, subject, body)] = mails
    assert "2 把" in subject and "old-a" in body and "old-b" in body and "fine" not in body
    assert "http" in body


async def test_later_only_a_reminder_once_per_idle_period(
    app_client: AsyncClient, mails: list[tuple[str, str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    await _keys(("old-a", "own_device", 200, 91), ("script", "program", 200, 150))
    async with get_sessionmaker()() as s:
        assert await key_upkeep.remind(s) == (1, [])
        assert await key_upkeep.remind(s) == (0, [])
        assert "old-a" in mails[0][2] and "script" not in mails[0][2]
        assert not (await s.scalars(select(Credential).where(Credential.disabled_at.is_not(None)))).all()

        async def refuse(*a: Any, **k: Any) -> bool:
            return False

        monkeypatch.setattr(key_upkeep, "send_member_email", refuse)
        await _keys(("old-c", "own_device", 200, 91))
        count, failed = await key_upkeep.remind(s)  # not delivered: tried again tomorrow
        assert (count, len(failed)) == (0, 1)
        assert len((await key_upkeep.remind(s))[1]) == 1
