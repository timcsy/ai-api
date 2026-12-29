"""Organisations: made, renamed, switched off, and run by their own admins (spec 064)."""
from __future__ import annotations

from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from ai_api.db import get_sessionmaker
from ai_api.models import DEFAULT_ORG_ID, Organization
from ai_api.services.spending import utcnow

PASSWORD = "VerySafePass123"


@pytest.fixture
async def org(app_client: AsyncClient, admin_headers: dict[str, str]) -> str:
    async with get_sessionmaker()() as s:
        s.add(Organization(id=DEFAULT_ORG_ID, name="預設", created_at=utcnow()))
        await s.commit()
    r = await app_client.post("/admin/organizations", headers=admin_headers, json={"name": "分部"})
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


async def _person(c: AsyncClient, h: dict[str, str], org: str, email: str) -> str:
    r = await c.post(f"/admin/members?org_id={org}", headers=h, json={
        "email": email, "provider": "local_password", "initial_password": PASSWORD, "send_invitation": False})
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


async def _signed_in(c: AsyncClient, email: str) -> tuple[AsyncClient, Any]:
    new = AsyncClient(transport=ASGITransport(app=c._transport.app), base_url="http://test")  # type: ignore[attr-defined]
    return new, await new.post("/auth/local/login", json={"email": email, "password": PASSWORD})


async def test_life_of_an_organisation(app_client: AsyncClient, admin_headers: dict[str, str], org: str) -> None:
    c, h = app_client, admin_headers
    assert (await c.post("/admin/organizations", headers=h, json={"name": "分部"})).status_code == 409
    mid = await _person(c, h, org, "a@x.test")
    r = await c.post(f"/admin/organizations/{org}/admins", headers=h, json={"member_id": mid})
    assert r.status_code == 200, r.text
    row = next(o for o in (await c.get("/admin/organizations", headers=h)).json() if o["id"] == org)
    assert (row["member_count"], [a["id"] for a in row["admins"]], row["disabled"]) == (1, [mid], False)

    boss, _ = await _signed_in(c, "a@x.test")
    me = (await boss.get("/me")).json()
    assert (me["is_admin"], me["is_org_admin"], me["org_name"]) == (False, True, "分部")
    assert (await boss.get("/admin/members")).status_code == 200

    r = await c.patch(f"/admin/organizations/{org}", headers=h, json={"disabled": True, "name": "分部二"})
    assert (r.status_code, r.json()["disabled"], r.json()["name"]) == (200, True, "分部二")
    assert (await boss.get("/admin/members")).status_code in (401, 403)
    late = await _person(c, h, org, "late@x.test")  # joins while it is off
    assert late
    for email in ("a@x.test", "late@x.test"):
        assert (await _signed_in(c, email))[1].status_code in (401, 403)

    await c.patch(f"/admin/organizations/{org}", headers=h, json={"disabled": False})
    for email in ("a@x.test", "late@x.test"):
        assert (await _signed_in(c, email))[1].status_code == 200

    r = await c.delete(f"/admin/organizations/{org}/admins/{mid}", headers=h)
    assert r.status_code == 200
    boss, _ = await _signed_in(c, "a@x.test")
    assert (await boss.get("/admin/members")).status_code == 403


async def test_the_default_one_stays_on(app_client: AsyncClient, admin_headers: dict[str, str], org: str) -> None:
    r = await app_client.patch(f"/admin/organizations/{DEFAULT_ORG_ID}", headers=admin_headers, json={"disabled": True})
    assert (r.status_code, r.json()["detail"]["error"]["code"]) == (409, "default_org")


async def test_admins_come_from_inside(app_client: AsyncClient, admin_headers: dict[str, str], org: str) -> None:
    outsider = await _person(app_client, admin_headers, DEFAULT_ORG_ID, "o@x.test")
    r = await app_client.post(f"/admin/organizations/{org}/admins", headers=admin_headers, json={"member_id": outsider})
    assert r.status_code == 404


async def test_an_admin_names_and_removes_colleagues(app_client: AsyncClient, admin_headers: dict[str, str], org: str) -> None:
    a = await _person(app_client, admin_headers, org, "a@x.test")
    b = await _person(app_client, admin_headers, org, "b@x.test")
    await app_client.post(f"/admin/organizations/{org}/admins", headers=admin_headers, json={"member_id": a})
    boss, _ = await _signed_in(app_client, "a@x.test")
    r = await boss.post("/admin/organization/admins", json={"member_id": b})
    assert r.status_code == 200, r.text
    mine = (await boss.get("/admin/organization")).json()
    assert {x["id"] for x in mine["admins"]} == {a, b}
    assert (await boss.delete(f"/admin/organization/admins/{b}")).status_code == 200
    log = (await boss.get("/admin/audit")).json()["rows"]
    assert {"org_admin_added", "org_admin_removed"} <= {x["event_type"] for x in log}


async def test_with_one_organisation_nobody_hears_of_it(app_client: AsyncClient, admin_headers: dict[str, str]) -> None:
    await _person(app_client, admin_headers, DEFAULT_ORG_ID, "a@x.test")
    me, _ = await _signed_in(app_client, "a@x.test")
    body = (await me.get("/me")).json()
    assert (body["org_name"], body["is_org_admin"]) == (None, False)


async def test_a_code_works_only_inside_its_organisation(
    app_client: AsyncClient, admin_headers: dict[str, str], org: str
) -> None:
    c, h = app_client, admin_headers
    a = await _person(c, h, org, "a@x.test")
    await _person(c, h, DEFAULT_ORG_ID, "o@x.test")
    g = (await c.post(f"/admin/groups?org_id={org}", headers=h, json={
        "name": "g", "total_usd": 5, "ends_at": "2099-01-01T00:00:00Z"})).json()["id"]
    await c.post(f"/admin/groups/{g}/members", headers=h, json={"member_ids": [a], "is_manager": True})
    boss, _ = await _signed_in(c, "a@x.test")
    csrf = {"X-CSRF-Token": boss.cookies["aiapi_csrf"]}
    r = await boss.post(f"/me/groups/{g}/codes", headers=csrf, json={"max_uses": 5, "expires_at": "2098-01-01T00:00:00Z"})
    assert r.status_code == 201, r.text
    code = r.json()["code"]

    outsider, _ = await _signed_in(c, "o@x.test")
    r = await outsider.post("/auth/join", headers={"X-CSRF-Token": outsider.cookies["aiapi_csrf"]}, json={"code": code})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "wrong_org")

    guest = AsyncClient(transport=ASGITransport(app=c._transport.app), base_url="http://test")  # type: ignore[attr-defined]
    r = await guest.post("/auth/join/account", json={"code": code, "display_name": "來賓", "password": PASSWORD})
    assert r.status_code == 201, r.text
    people = (await c.get(f"/admin/members?org_id={org}", headers=h)).json()
    assert r.json()["login_name"] in {m["email"] for m in people}

    await c.patch(f"/admin/organizations/{org}", headers=h, json={"disabled": True})
    r = await c.post("/auth/join/check", json={"code": code})
    assert (r.status_code, r.json()["error"]["code"]) == (410, "code_off")
