"""063: admin endpoints for groups and join rules."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient

from ai_api.db import get_sessionmaker
from ai_api.models import DefaultAccess, ModelCatalog

H = dict[str, str]


async def seed_model(slug: str, **over: object) -> None:
    now = datetime.now(UTC)
    values: dict = {
        "slug": slug, "provider": "azure", "display_name": slug, "family": "x", "description": "",
        "modality_input": ["text"], "modality_output": ["text"], "capabilities": ["chat"],
        "context_window": 1024, "cost_tier": "low", "recommended_for": [], "tags": [],
        "example_request": {}, "status": "active", "default_access": DefaultAccess.open,
        "self_service_enabled": True, "created_at": now, "updated_at": now, **over,
    }
    async with get_sessionmaker()() as s:
        s.add(ModelCatalog(**values))
        await s.commit()


async def new_group(c: AsyncClient, h: H, name: str, **more: object) -> str:
    r = await c.post("/admin/groups", headers=h, json={"name": name, **more})
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def people(c: AsyncClient, h: H, gid: str) -> set[str]:
    return {m["id"] for m in (await c.get(f"/admin/groups/{gid}", headers=h)).json()["members"]}


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/admin/groups"), ("POST", "/admin/groups"), ("GET", "/admin/groups/x"),
        ("PATCH", "/admin/groups/x"), ("DELETE", "/admin/groups/x"), ("GET", "/admin/groups/x/impact"),
        ("POST", "/admin/groups/x/members"), ("DELETE", "/admin/groups/x/members/y"),
        ("GET", "/admin/members/x/groups"), ("POST", "/admin/members/bulk-groups"),
        ("GET", "/admin/join-rules"), ("POST", "/admin/join-rules"), ("PATCH", "/admin/join-rules/x"),
        ("DELETE", "/admin/join-rules/x"), ("POST", "/admin/join-rules/preview"),
        ("POST", "/admin/join-rules/x/apply"), ("DELETE", "/admin/join-rules/x/members"),
    ],
)
@pytest.mark.asyncio
async def test_needs_an_admin(app_client: AsyncClient, method: str, path: str) -> None:
    assert (await app_client.request(method, path)).status_code in (401, 403)


@pytest.mark.asyncio
async def test_only_a_name_is_needed_and_it_can_be_chinese(
    app_client: AsyncClient, admin_headers: H, member_id: str
) -> None:
    gid = await new_group(app_client, admin_headers, "  暑期  研習 ")
    r = await app_client.post(
        f"/admin/groups/{gid}/members", headers=admin_headers, json={"member_ids": [member_id]}
    )
    assert r.json() == {"added": 1, "already_in": 0}
    row = (await app_client.get("/admin/groups", headers=admin_headers)).json()[0]
    assert (row["name"], row["member_count"], row["active"]) == ("暑期 研習", 1, True)
    mine = (await app_client.get(f"/admin/members/{member_id}/groups", headers=admin_headers)).json()
    assert [(g["name"], g["source"]) for g in mine] == [("暑期 研習", "manual")]
    listed = (await app_client.get("/admin/members", headers=admin_headers)).json()
    assert next(m for m in listed if m["id"] == member_id)["groups"] == [{"id": gid, "name": "暑期 研習"}]


@pytest.mark.asyncio
async def test_bad_input(app_client: AsyncClient, admin_headers: H) -> None:
    async def post(body: dict) -> int:
        return (await app_client.post("/admin/groups", headers=admin_headers, json=body)).status_code

    await new_group(app_client, admin_headers, "a")
    assert await post({"name": "a"}) == 409
    assert await post({"name": " "}) == 422
    assert await post({}) == 422
    assert await post({"name": "x" * 65}) == 422
    assert await post(
        {"name": "b", "starts_at": "2026-02-02T00:00:00Z", "ends_at": "2026-02-01T00:00:00Z"}
    ) == 422
    # A failed save leaves the session usable and nothing behind.
    assert len((await app_client.get("/admin/groups", headers=admin_headers)).json()) == 1


@pytest.mark.asyncio
async def test_access_follows_groups_and_ended_groups_do_not_count(
    app_client: AsyncClient, admin_headers: H, member_id: str, make_provider_credential
) -> None:
    await make_provider_credential(provider="azure", api_key="sk-test-123456")
    await seed_model("azure/a", default_access=DefaultAccess.restricted)
    gid = await new_group(app_client, admin_headers, "甲")
    r = await app_client.patch(
        "/admin/catalog/models/azure/a/access", headers=admin_headers, json={"allowed_groups": [gid]}
    )
    assert r.json()["allowed_groups"] == [gid], r.text

    async def sees() -> list[str]:
        r = await app_client.get(f"/admin/members/{member_id}/visible-models", headers=admin_headers)
        return [m["slug"] for m in r.json()]

    async def why() -> dict:
        r = await app_client.get(
            f"/admin/diagnose/visibility?member_id={member_id}&model_slug=azure/a", headers=admin_headers
        )
        return r.json()["reason_chain"][-1]

    assert await sees() == []
    assert await why() == {"check": "allowed_groups", "pass": False, "groups": ["甲"]}
    await app_client.post(
        f"/admin/groups/{gid}/members", headers=admin_headers, json={"member_ids": [member_id]}
    )
    assert await sees() == ["azure/a"]
    past = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    await app_client.patch(f"/admin/groups/{gid}", headers=admin_headers, json={"ends_at": past})
    assert await sees() == []


@pytest.mark.asyncio
async def test_unknown_group_in_access_policy(app_client: AsyncClient, admin_headers: H) -> None:
    await seed_model("azure/a")
    r = await app_client.patch(
        "/admin/catalog/models/azure/a/access", headers=admin_headers, json={"denied_groups": ["nope"]}
    )
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_deleting_shows_the_effect_first(
    app_client: AsyncClient, admin_headers: H, make_member
) -> None:
    a, b = await make_member("a@x.com"), await make_member("b@x.com")
    allow = await new_group(app_client, admin_headers, "允許")
    deny = await new_group(app_client, admin_headers, "排除")
    await seed_model("azure/r", default_access=DefaultAccess.restricted, allowed_groups=[allow])
    await seed_model("azure/o", denied_groups=[deny])
    for gid, mid in ((allow, a), (deny, b)):
        await app_client.post(
            f"/admin/groups/{gid}/members", headers=admin_headers, json={"member_ids": [mid]}
        )
    r = await app_client.delete(f"/admin/groups/{allow}", headers=admin_headers)
    assert r.status_code == 409
    impact = (await app_client.get(f"/admin/groups/{allow}/impact", headers=admin_headers)).json()
    assert [(p["member_id"], p["gains"], p["loses"]) for p in impact["people"]] == [(a, [], ["azure/r"])]
    impact = (await app_client.get(f"/admin/groups/{deny}/impact", headers=admin_headers)).json()
    assert [(p["member_id"], p["gains"], p["loses"]) for p in impact["people"]] == [(b, ["azure/o"], [])]
    r = await app_client.delete(f"/admin/groups/{allow}?confirm=true", headers=admin_headers)
    assert r.status_code == 204
    async with get_sessionmaker()() as s:
        assert (await s.get_one(ModelCatalog, "azure/r")).allowed_groups == []


@pytest.mark.asyncio
async def test_removing_someone_touches_only_that_group(
    app_client: AsyncClient, admin_headers: H, member_id: str
) -> None:
    g1, g2 = [await new_group(app_client, admin_headers, n) for n in ("1", "2")]
    r = await app_client.post(
        "/admin/members/bulk-groups", headers=admin_headers,
        json={"member_ids": [member_id], "add": [g1, g2]},
    )
    assert r.json()["changed"] == 1
    url = f"/admin/groups/{g1}/members/{member_id}"
    assert (await app_client.delete(url, headers=admin_headers)).status_code == 204
    assert (await app_client.delete(url, headers=admin_headers)).status_code == 404
    assert await people(app_client, admin_headers, g1) == set()
    assert await people(app_client, admin_headers, g2) == {member_id}


@pytest.mark.asyncio
async def test_rule_preview_apply_and_take_out(
    app_client: AsyncClient, admin_headers: H, make_member
) -> None:
    s1, s2, t1 = [await make_member(e) for e in ("s1@x.com", "s2@x.com", "t1@x.com")]
    gid = await new_group(app_client, admin_headers, "s")
    await app_client.post(f"/admin/groups/{gid}/members", headers=admin_headers, json={"member_ids": [s2]})
    await app_client.delete(f"/admin/groups/{gid}/members/{s2}", headers=admin_headers)
    body = {"conditions": {"name_starts": "s"}, "group_ids": [gid]}
    p = (await app_client.post("/admin/join-rules/preview", headers=admin_headers, json=body)).json()
    assert (p["matched"], p["joining"], p["already_in"], p["taken_out"]) == (2, 1, 0, 1)
    assert [m["id"] for m in p["members"]] == [s1]
    assert await people(app_client, admin_headers, gid) == set()

    r = await app_client.post("/admin/join-rules", headers=admin_headers, json={"name": "S", **body})
    rid = r.json()["id"]
    assert await people(app_client, admin_headers, gid) == set()
    r = await app_client.post(f"/admin/join-rules/{rid}/apply", headers=admin_headers)
    assert r.json() == {"joined": 1}
    assert await people(app_client, admin_headers, gid) == {s1}
    rules = (await app_client.get("/admin/join-rules", headers=admin_headers)).json()
    assert [(x["name"], x["joined"], x["conditions"]) for x in rules] == [("S", 1, {"name_starts": "s"})]
    r = await app_client.delete(f"/admin/join-rules/{rid}/members", headers=admin_headers)
    assert r.json() == {"removed": 1}
    assert await people(app_client, admin_headers, gid) == set()
    assert t1 not in await people(app_client, admin_headers, gid)


@pytest.mark.asyncio
async def test_rule_input_is_checked(app_client: AsyncClient, admin_headers: H) -> None:
    gid = await new_group(app_client, admin_headers, "g")

    async def post(**over: object) -> int:
        body = {"name": "r", "conditions": {"everyone": True}, "group_ids": [gid], **over}
        return (await app_client.post("/admin/join-rules", headers=admin_headers, json=body)).status_code

    assert await post(group_ids=["nope"]) == 422
    assert await post(group_ids=[]) == 422
    assert await post(conditions={}) == 422
    assert await post(conditions={"name_pattern": "(a+)+"}) == 422
    assert await post() == 201
    rid = (await app_client.get("/admin/join-rules", headers=admin_headers)).json()[0]["id"]
    r = await app_client.patch(f"/admin/join-rules/{rid}", headers=admin_headers, json={"name": None})
    assert r.status_code == 422
    r = await app_client.patch(f"/admin/join-rules/{rid}", headers=admin_headers, json={"enabled": False})
    assert r.json()["enabled"] is False
    # Deleting its only group switches a rule off instead of leaving it pointing nowhere.
    await app_client.patch(f"/admin/join-rules/{rid}", headers=admin_headers, json={"enabled": True})
    await app_client.delete(f"/admin/groups/{gid}", headers=admin_headers)
    rule = (await app_client.get("/admin/join-rules", headers=admin_headers)).json()[0]
    assert (rule["group_ids"], rule["enabled"]) == ([], False)
