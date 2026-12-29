"""063 US2: join codes, temporary accounts, and what a group's manager may do."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update

from ai_api.config import get_settings
from ai_api.db import get_sessionmaker
from ai_api.models import AuthAuditLog, Credential, Group, GroupMember, JoinCode, Member
from ai_api.proxy.preflight import PreflightRejection, run_preflight

PW = "correct-horse-9"


def at(days: float) -> str:
    return (datetime.now(UTC) + timedelta(days=days)).isoformat()


class World:
    def __init__(self, c: AsyncClient, admin: dict[str, str]) -> None:
        self.c, self.admin = c, admin

    async def person(self, name: str, **over: Any) -> tuple[AsyncClient, str]:
        """A signed-in ordinary member with a browser of their own."""
        r = await self.c.post("/admin/members", headers=self.admin, json={
            "email": name, "provider": "local_password", "initial_password": PW, "send_invitation": False})
        assert r.status_code == 201, r.text
        b = self.browser()
        assert (await b.post("/auth/local/login", json={"email": name, "password": PW})).status_code == 200
        return b, r.json()["id"]

    def browser(self) -> AsyncClient:
        b = AsyncClient(transport=self.c._transport, base_url="http://test")

        async def csrf(request: Any) -> None:
            if token := b.cookies.get("aiapi_csrf"):
                request.headers["X-CSRF-Token"] = token
        b.event_hooks["request"].append(csrf)
        return b

    async def group(self, name: str, *managers: str, **over: Any) -> str:
        r = await self.c.post("/admin/groups", headers=self.admin, json={
            "name": name, "ends_at": at(3), "total_usd": 20, **over})
        assert r.status_code == 201, r.text
        gid = r.json()["id"]
        if managers:
            r = await self.c.post(f"/admin/groups/{gid}/members", headers=self.admin, json={"member_ids": list(managers), "is_manager": True})
            assert r.status_code == 200, r.text
        return gid

    async def code(self, b: AsyncClient, gid: str, max_uses: int = 5, days: float = 2) -> str:
        r = await b.post(f"/me/groups/{gid}/codes", json={"max_uses": max_uses, "expires_at": at(days)})
        assert r.status_code == 201, r.text
        return r.json()["code"]

    async def guest(self, code: str, name: str = "小明") -> tuple[AsyncClient, str]:
        b = self.browser()
        r = await b.post("/auth/join/account", json={"code": code, "display_name": name, "password": PW})
        assert r.status_code == 201, r.text
        return b, r.json()["login_name"]


@pytest.fixture
def world(app_client: AsyncClient, admin_headers: dict[str, str]) -> World:
    assert isinstance(app_client._transport, ASGITransport)
    return World(app_client, admin_headers)


async def _row(login: str) -> Member:
    async with get_sessionmaker()() as s:
        return (await s.scalars(select(Member).where(Member.email == login))).one()


async def _set(model: Any, where: Any, **values: Any) -> None:
    async with get_sessionmaker()() as s:
        await s.execute(update(model).where(where).values(**values))
        await s.commit()


def _code(r: Any) -> str:
    body = r.json()
    return (body.get("detail") or body)["error"]["code"]


async def test_a_code_makes_an_account_without_email(world: World) -> None:
    boss, boss_id = await world.person("boss")
    gid = await world.group("研習", boss_id)
    code = await world.code(boss, gid, max_uses=4)
    typed = code.lower().replace("-", " ")  # as people type it
    r = await world.browser().post("/auth/join/check", json={"code": typed})
    assert r.status_code == 200 and r.json()["group"] == "研習" and r.json()["new_accounts"] is True

    b, login = await world.guest(typed)
    me = (await b.get("/me")).json()
    assert (me["display_name"], me["is_temporary"], me["is_admin"], me["manages_groups"]) == ("小明", True, False, False)
    assert login == me["email"] and login.isascii() and "@" not in login
    assert me["expires_at"][:16] == (await _row(login)).expires_at.isoformat()[:16]
    # A quarter of the total each, because the code is for four.
    q = (await b.get("/me/spending")).json()["quota"]
    assert (q["status"], q["percent"], [x["name"] for x in q["sources"]]) == ("counting", 0, ["研習"])
    async with get_sessionmaker()() as s:
        gm = (await s.scalars(select(GroupMember).where(GroupMember.source == "code"))).one()
        assert (gm.share_usd, gm.is_manager) == (5, False)
    # The computer was reset: the same name and password lead back to the same account.
    again = world.browser()
    r = await again.post("/auth/local/login", json={"email": login, "password": PW})
    assert r.status_code == 200 and r.json()["id"] == me["id"]


async def test_two_people_with_the_same_name_get_two_accounts(world: World) -> None:
    boss, boss_id = await world.person("boss")
    code = await world.code(boss, await world.group("g", boss_id))
    names = {(await world.guest(code, "Ming Li"))[1] for _ in range(3)}
    assert len(names) == 3 and all(n.startswith("ming-li-") for n in names)


async def test_a_signed_in_member_joins_with_the_account_they_have(world: World) -> None:
    boss, boss_id = await world.person("boss")
    gid = await world.group("g", boss_id)
    code = await world.code(boss, gid, max_uses=1)
    b, mid = await world.person("amy")
    for _ in range(2):  # typing it twice does not use a second place
        r = await b.post("/auth/join", json={"code": code})
        assert r.status_code == 200 and r.json()["group"] == "g", r.text
    row = await _row("amy")
    assert (row.is_temporary, row.expires_at) == (False, None)
    assert [m["id"] for m in (await boss.get(f"/me/groups/{gid}")).json()["members"]].count(mid) == 1
    assert (await boss.get(f"/me/groups/{gid}/codes")).json()[0]["uses"] == 1


async def test_codes_stop_when_full_ended_or_switched_off(world: World) -> None:
    boss, boss_id = await world.person("boss")
    gid = await world.group("g", boss_id)
    full = await world.code(boss, gid, max_uses=1)
    await world.guest(full)
    off, old = await world.code(boss, gid), await world.code(boss, gid, max_uses=7)
    codes = (await boss.get(f"/me/groups/{gid}/codes")).json()
    assert {c["code"] for c in codes} == {full, off, old}
    off_id = next(c["id"] for c in codes if c["code"] == off)
    assert (await boss.delete(f"/me/groups/{gid}/codes/{off_id}")).status_code == 200
    await _set(JoinCode, JoinCode.max_uses == 7, expires_at=datetime.now(UTC) - timedelta(minutes=1))
    for code, why in ((full, "code_full"), (off, "code_off"), (old, "code_expired")):
        for path, body in (("/auth/join/check", {"code": code}), ("/auth/join/account", {"code": code, "display_name": "x", "password": PW})):
            r = await world.browser().post(path, json=body)
            assert (r.status_code, _code(r)) == (410, why)
    r = await world.browser().post("/auth/join/check", json={"code": "ABCDE-23456"})
    assert (r.status_code, _code(r)) == (404, "unknown_code")


async def test_guessing_codes_is_cut_off_without_locking_sign_in(world: World) -> None:
    boss, boss_id = await world.person("boss")
    code = await world.code(boss, await world.group("g", boss_id))
    seen = [(await world.browser().post("/auth/join/check", json={"code": f"AAAAA-{i:05d}"})).status_code for i in range(40)]
    assert seen[0] == 404 and seen[-1] == 429
    assert (await world.browser().post("/auth/join/check", json={"code": code})).status_code == 429
    r = await world.browser().post("/auth/local/login", json={"email": "boss", "password": PW})
    assert r.status_code == 200


async def test_no_new_accounts_without_an_end_and_a_total(world: World) -> None:
    boss, boss_id = await world.person("boss")
    gid = await world.group("g", boss_id, total_usd=None)
    code = await world.code(boss, gid)
    r = await world.browser().post("/auth/join/check", json={"code": code})
    assert r.json()["new_accounts"] is False
    r = await world.browser().post("/auth/join/account", json={"code": code, "display_name": "x", "password": PW})
    assert (r.status_code, _code(r)) == (409, "members_only")
    b, _ = await world.person("amy")
    assert (await b.post("/auth/join", json={"code": code})).status_code == 200


async def test_a_code_cannot_outlive_its_group(world: World) -> None:
    boss, boss_id = await world.person("boss")
    gid = await world.group("g", boss_id)
    for body in ({"max_uses": 5, "expires_at": at(9)}, {"max_uses": 5, "expires_at": at(-1)}, {"max_uses": 0, "expires_at": at(1)}, {"max_uses": 1001, "expires_at": at(1)}):
        assert (await boss.post(f"/me/groups/{gid}/codes", json=body)).status_code == 422


async def test_everything_stops_when_the_last_group_ends(world: World) -> None:
    boss, boss_id = await world.person("boss")
    first, second = await world.group("first", boss_id), await world.group("second", boss_id, ends_at=at(9))
    b, login = await world.guest(await world.code(boss, first))
    assert (await b.post("/auth/join", json={"code": await world.code(boss, second)})).status_code == 200
    r = await b.post("/me/credentials", json={"name": "k"})
    assert r.status_code == 201, r.text
    token = r.json()["token"]
    past = datetime.now(UTC) - timedelta(minutes=1)

    async def end(gid: str) -> None:
        r = await world.c.patch(f"/admin/groups/{gid}", headers=world.admin, json={"starts_at": at(-5), "ends_at": past.isoformat()})
        assert r.status_code == 200, r.text

    async def call() -> str:
        async with get_sessionmaker()() as s:
            out = await run_preflight(s, settings=get_settings(), token=token, requested_model="x/y")
            assert isinstance(out, PreflightRejection)
            return out.code

    await end(first)
    assert (await b.get("/me")).status_code == 200 and await call() == "model_mismatch"
    await end(second)
    assert (await b.get("/me")).status_code == 401
    assert await call() == "account_ended"
    r = await world.browser().post("/auth/local/login", json={"email": login, "password": PW})
    assert (r.status_code, _code(r)) == (401, "account_ended")
    assert (await boss.get("/me")).status_code == 200
    async with get_sessionmaker()() as s:  # nothing is thrown away
        assert await s.scalar(select(Credential.id).join(Member).where(Member.email == login)) is not None


async def test_taking_someone_out_stops_a_temporary_account(world: World) -> None:
    boss, boss_id = await world.person("boss")
    gid = await world.group("g", boss_id)
    b, login = await world.guest(await world.code(boss, gid))
    assert (await boss.delete(f"/me/groups/{gid}/members/{(await _row(login)).id}")).status_code == 204
    assert (await b.get("/me")).status_code == 401


async def test_switching_off_a_leaked_code_can_take_everyone_out(world: World) -> None:
    boss, boss_id = await world.person("boss")
    gid = await world.group("g", boss_id)
    good, leaked = await world.code(boss, gid), await world.code(boss, gid)
    keep, _ = await world.guest(good)
    gone, _ = await world.guest(leaked)
    cid = next(c["id"] for c in (await boss.get(f"/me/groups/{gid}/codes")).json() if c["code"] == leaked)
    r = await boss.delete(f"/me/groups/{gid}/codes/{cid}?remove_joined=true")
    assert r.json() == {"removed": 1}
    assert (await keep.get("/me")).status_code == 200 and (await gone.get("/me")).status_code == 401


async def test_only_the_manager_reaches_a_group(world: World) -> None:
    boss, boss_id = await world.person("boss")
    other, other_id = await world.person("other")
    gid, theirs = await world.group("g", boss_id), await world.group("theirs", other_id)
    code = await world.code(boss, gid)
    guest, login = await world.guest(code)
    mid = (await _row(login)).id
    cid = (await boss.get(f"/me/groups/{gid}/codes")).json()[0]["id"]
    calls = [("GET", f"/me/groups/{gid}"), ("PATCH", f"/me/groups/{gid}"), ("GET", f"/me/groups/{gid}/codes"),
             ("POST", f"/me/groups/{gid}/codes"), ("DELETE", f"/me/groups/{gid}/codes/{cid}"),
             ("DELETE", f"/me/groups/{gid}/members/{mid}"), ("POST", f"/me/groups/{gid}/members/{mid}/password")]
    for method, path in calls:
        body = {"max_uses": 1, "expires_at": at(1)} if path.endswith("/codes") else {"name": "z"}
        kw = {"json": body} if method in ("POST", "PATCH") else {}
        for who in (other, guest):
            assert (await who.request(method, path, **kw)).status_code == 404, (method, path)
        assert (await world.browser().request(method, path, **kw)).status_code in (401, 403), (method, path)
    # Another group's code or people are not reachable through one's own group either.
    assert (await other.delete(f"/me/groups/{theirs}/codes/{cid}")).status_code == 404
    assert (await other.post(f"/me/groups/{theirs}/members/{mid}/password")).status_code == 404
    assert [g["id"] for g in (await boss.get("/me/groups")).json()["groups"]] == [gid]
    assert (await guest.get("/me/groups")).json() == {"groups": [], "can_open": None}


async def test_a_manager_sees_use_inside_the_group_and_no_keys(world: World) -> None:
    boss, boss_id = await world.person("boss")
    gid = await world.group("g", boss_id)
    guest, _ = await world.guest(await world.code(boss, gid))
    token = (await guest.post("/me/credentials", json={"name": "k"})).json()["token"]
    body = await boss.get(f"/me/groups/{gid}")
    assert token[:12] not in body.text and "password" not in body.text and "token" not in body.text
    assert set(body.json()["members"][0]) == {"id", "login_name", "display_name", "is_manager", "is_temporary", "can_reset", "percent", "joined_at"}
    assert body.json()["used_percent"] == 0


async def test_a_manager_cannot_change_money_or_period(world: World) -> None:
    boss, boss_id = await world.person("boss")
    gid = await world.group("g", boss_id)
    r = await boss.patch(f"/me/groups/{gid}", json={"name": "新名字", "note": "帶筆電"})
    assert r.status_code == 200 and r.json()["name"] == "新名字"
    for body in ({"total_usd": 999}, {"open_max_usd": 5}, {"starts_at": at(-1)}):
        assert (await boss.patch(f"/me/groups/{gid}", json=body)).status_code == 422
    r = await boss.patch(f"/me/groups/{gid}", json={"ends_at": at(1)})
    assert (r.status_code, _code(r)) == (403, "period_fixed")
    r = await boss.delete(f"/me/groups/{gid}/members/{boss_id}")
    assert (r.status_code, _code(r)) == (409, "is_manager")


async def test_password_reset_is_for_temporary_accounts_only_mine(world: World) -> None:
    boss, boss_id = await world.person("boss")
    other, other_id = await world.person("other")
    amy, amy_id = await world.person("amy")
    mine, theirs = await world.group("mine", boss_id), await world.group("theirs", other_id)
    code = await world.code(boss, mine)
    await amy.post("/auth/join", json={"code": code})
    guest, login = await world.guest(code)
    gid = (await _row(login)).id
    r = await boss.post(f"/me/groups/{mine}/members/{amy_id}/password")
    assert (r.status_code, _code(r)) == (403, "not_yours")

    r = await boss.post(f"/me/groups/{mine}/members/{gid}/password")
    new = r.json()["password"]
    assert r.status_code == 200 and len(new) >= 10
    assert (await guest.get("/me")).status_code == 401
    assert (await world.browser().post("/auth/local/login", json={"email": login, "password": PW})).status_code == 401
    again = world.browser()
    assert (await again.post("/auth/local/login", json={"email": login, "password": new})).status_code == 200
    # Once they are also in somebody else's group, neither manager may take over the account.
    await again.post("/auth/join", json={"code": await world.code(other, theirs)})
    assert (await boss.post(f"/me/groups/{mine}/members/{gid}/password")).status_code == 403
    assert (await boss.get(f"/me/groups/{mine}")).json()["members"][-1]["can_reset"] is False


async def test_trusted_people_open_groups_within_limits(world: World) -> None:
    amy, amy_id = await world.person("amy")
    bob, _ = await world.person("bob")
    trusted = await world.group("可開設", total_usd=None, ends_at=None, open_max_usd=10, open_max_count=1)
    await world.c.post(f"/admin/groups/{trusted}/members", headers=world.admin, json={"member_ids": [amy_id]})
    assert (await amy.get("/me")).json()["manages_groups"] is True
    assert (await amy.get("/me/groups")).json()["can_open"] == {"max_usd": 10, "left": 1}
    body = {"name": "小班", "total_usd": 10, "ends_at": at(2)}
    assert (await bob.post("/me/groups", json=body)).status_code == 403
    for bad, status in (({"total_usd": 11}, 422), ({"ends_at": None}, 422), ({"total_usd": None}, 422), ({"open_max_usd": 3}, 422)):
        assert (await amy.post("/me/groups", json={**body, **bad})).status_code == status
    r = await amy.post("/me/groups", json=body)
    assert r.status_code == 201, r.text
    gid = r.json()["id"]
    await world.code(amy, gid, days=1)
    assert (await amy.get("/me/groups")).json()["can_open"] == {"max_usd": 10, "left": 0}
    r = await amy.post("/me/groups", json={**body, "name": "再一個"})
    assert (r.status_code, _code(r)) == (409, "too_many")
    # Their own group may end sooner, never later.
    assert (await amy.patch(f"/me/groups/{gid}", json={"ends_at": at(9)})).status_code == 403
    assert (await amy.patch(f"/me/groups/{gid}", json={"ends_at": at(1)})).status_code == 200


async def test_rules_and_codes_never_grant_the_right_to_open_groups(world: World) -> None:
    amy, amy_id = await world.person("amy")
    trusted = await world.group("可開設", open_max_usd=10, open_max_count=1)
    await world.c.post(f"/admin/groups/{trusted}/members", headers=world.admin, json={"member_ids": [amy_id]})
    for source in ("rule", "code"):
        await _set(GroupMember, GroupMember.member_id == amy_id, source=source)
        assert (await amy.get("/me/groups")).json()["can_open"] is None


async def test_make_permanent(world: World) -> None:
    boss, boss_id = await world.person("boss")
    gid = await world.group("g", boss_id)
    b, login = await world.guest(await world.code(boss, gid))
    mid = (await _row(login)).id
    r = await world.c.post(f"/admin/members/{mid}/make-permanent", headers=world.admin)
    assert r.status_code == 200 and (r.json()["is_temporary"], r.json()["expires_at"]) == (False, None)
    await _set(Group, Group.id == gid, ends_at=datetime.now(UTC) - timedelta(minutes=1))
    assert (await b.get("/me")).status_code == 200


async def test_secrets_stay_out_of_the_audit_trail(world: World) -> None:
    boss, boss_id = await world.person("boss")
    gid = await world.group("g", boss_id)
    code = await world.code(boss, gid)
    _, login = await world.guest(code)
    new = (await boss.post(f"/me/groups/{gid}/members/{(await _row(login)).id}/password")).json()["password"]
    async with get_sessionmaker()() as s:
        rows = list(await s.scalars(select(AuthAuditLog)))
        text = " ".join(f"{r.event_type} {r.details} {r.redacted_message}" for r in rows)
        stored = (await s.scalars(select(JoinCode))).one()
    for secret in (code, code.replace("-", ""), PW, new):
        assert secret not in text
        assert secret.encode() not in stored.code_enc and secret not in stored.code_hash
    kinds = {r.event_type.value for r in rows}
    assert {"join_code_created", "group_members_added", "member_password_reset"} <= kinds


async def test_a_failure_while_creating_leaves_no_half_account(world: World) -> None:
    boss, boss_id = await world.person("boss")
    gid = await world.group("g", boss_id)
    code = await world.code(boss, gid)
    r = await world.browser().post("/auth/join/account", json={"code": code, "display_name": "x", "password": "short"})
    assert (r.status_code, _code(r)) == (400, "weak_password")
    assert (await boss.get(f"/me/groups/{gid}/codes")).json()[0]["uses"] == 0
