"""An organisation admin gets their own organisation and nothing else (spec 064 US1).

Walks every admin route there is, so a new one is covered the day it is added.
"""
from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from ai_api.auth import audit, local, sessions
from ai_api.db import Base, get_sessionmaker
from ai_api.models import (
    ActorType,
    Allocation,
    AllocationStatus,
    AuditEventType,
    CallOutcome,
    CallRecord,
    Credential,
    CredentialAllocation,
    Group,
    GroupMember,
    JoinRule,
    Member,
    MemberProvider,
    MemberStatus,
    Organization,
)

NOW = datetime.now(UTC)
WHEN = {"from": (NOW - timedelta(days=1)).isoformat(), "to": (NOW + timedelta(days=1)).isoformat()}
ORGS = ("mine", "zzother")

# Adding to this list is a decision: these show or change an organisation's data.
ORG_ADMIN_ROUTES = frozenset(
    (method, f"/admin{path}")
    for method, paths in {
        "GET": "/members /members/{member_id} /members/{member_id}/groups /members/{member_id}/sessions "
        "/members/{member_id}/credentials /groups /groups/{group_id} /groups/{group_id}/impact "
        "/group-budget /join-rules /join-rules/writer /usage /usage.json /usage.csv /usage/timeseries "
        "/usage/heatmap /usage/group/{group_id}/members /records /audit /audit/event-types /organization",
        "POST": "/members /members/bulk-create /members/bulk-status /members/bulk-groups "
        "/members/{member_id}/make-permanent /credentials/{credential_id}/restore /groups "
        "/groups/{group_id}/members /groups/suggest /join-rules /join-rules/draft /join-rules/preview "
        "/join-rules/{rule_id}/apply /organization/admins",
        "PATCH": "/organization /members/{member_id} /groups/{group_id} /join-rules/{rule_id}",
        "DELETE": "/members/{member_id}/sessions /credentials/{credential_id} /groups/{group_id} "
        "/groups/{group_id}/members/{member_id} /join-rules/{rule_id} /join-rules/{rule_id}/members "
        "/organization/admins/{member_id}",
    }.items()
    for path in paths.split()
)


async def _fill(org: str) -> None:
    """Every kind of row, each with the organisation's name somewhere in it."""
    async with get_sessionmaker()() as s:
        s.add(Organization(id=org, name=f"{org} org", limit_usd=Decimal(1000), created_at=NOW))
        for who in ("boss", "user", "root"):
            s.add(Member(
                id=f"{org}-{who}", email=f"{who}@{org}.test", provider=MemberProvider.local_password,
                display_name=f"{who} {org}", status=MemberStatus.active, org_id=org,
                password_hash=local.hash_password("VerySafePass123"), created_at=NOW, created_by=f"{org}-x",
                is_org_admin=who == "boss", is_admin=who == "root",
            ))
        s.add(Group(id=f"{org}-group", org_id=org, name=f"{org} team", created_at=NOW, created_by=org,
                    total_usd=Decimal(9)))
        await s.flush()
        s.add(GroupMember(group_id=f"{org}-group", member_id=f"{org}-user", source="manual",
                          added_at=NOW, added_by=org))
        s.add(JoinRule(id=f"{org}-rule", org_id=org, name=f"{org} rule", conditions={"name_starts": org},
                       group_ids=[f"{org}-group"], enabled=True, created_at=NOW, created_by=org, updated_at=NOW))
        for who in ("user", "root"):
            s.add(Allocation(id=f"{org}-al-{who}", member_id=f"{org}-{who}", subject_snapshot=org,
                             resource_model=f"z/{org}", status=AllocationStatus.active, created_at=NOW, created_by=org))
            s.add(Credential(id=f"{org}-key-{who}", member_id=f"{org}-{who}", name=f"{org} key",
                             token_fingerprint=f"{org}{who}", token_prefix=org[:4], created_at=NOW))
            await s.flush()
            s.add(CredentialAllocation(credential_id=f"{org}-key-{who}", allocation_id=f"{org}-al-{who}",
                                       resource_model=f"z/{org}"))
        s.add(CallRecord(id=f"{org}-call", request_id=org, allocation_id=f"{org}-al-user", member_id=f"{org}-user",
                         org_id=org, subject=f"{org} subject", model=f"z/{org}", outcome=CallOutcome.success,
                         started_at=NOW, finished_at=NOW, status_code=200, total_tokens=5, cost_usd=Decimal(3)))
        await sessions.create_session(s, f"{org}-user", source_ip=None, user_agent=f"{org} browser")
        await audit.record(s, event_type=AuditEventType.member_created, actor_type=ActorType.member,
                           actor_id=f"{org}-user", target_type="member", target_id=f"{org}-user")
        await s.commit()


@pytest.fixture
async def boss(app_client: AsyncClient) -> AsyncIterator[AsyncClient]:
    for org in ORGS:
        await _fill(org)
    app = app_client._transport.app  # type: ignore[attr-defined]
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.post("/auth/local/login", json={"email": "boss@mine.test", "password": "VerySafePass123"})
        assert r.status_code == 200, r.text
        yield c


def _routes(client: AsyncClient) -> list[tuple[str, str]]:
    app = client._transport.app  # type: ignore[attr-defined]
    return sorted((m.upper(), p) for p, methods in app.openapi()["paths"].items() if p.startswith("/admin") for m in methods)


def test_no_admin_route_is_hidden_from_the_walk() -> None:
    api = Path(__file__).parents[2] / "src/ai_api/api"
    assert not [p.name for p in api.glob("*.py") if "include_in_schema" in p.read_text() and "require_admin" in p.read_text()]


def _path(path: str, org: str, who: str = "user") -> str:
    ids = {"member_id": f"{org}-{who}", "group_id": f"{org}-group", "rule_id": f"{org}-rule",
           "credential_id": f"{org}-key-{who}"}
    return re.sub(r"{(\w+)(:\w+)?}", lambda m: ids.get(m[1], f"{org}-x"), path)


def _body(method: str, path: str, org: str) -> dict[str, Any] | None:
    people, groups = [f"{org}-user"], [f"{org}-group"]
    if method == "PATCH" and "/members/" in path:
        return {"display_name": "changed"}
    if method == "PATCH" and "join-rules" in path:
        return {"name": "changed", "group_ids": groups}
    return {
        "/admin/members": {"email": "new@x.test", "provider": "local_password"},
        "/admin/members/bulk-create": {"emails": "a@x.test\nb@x.test"},
        "/admin/members/bulk-status": {"member_ids": people, "status": "disabled"},
        "/admin/members/bulk-groups": {"member_ids": people, "add": groups},
        "/admin/groups": {"name": "new"},
        "/admin/groups/{group_id}": {"name": "changed"},
        "/admin/groups/{group_id}/members": {"member_ids": people},
        "/admin/join-rules": {"name": "changed", "conditions": {"name_starts": "a"}, "group_ids": groups},
        "/admin/join-rules/preview": {"conditions": {"name_starts": "user"}, "group_ids": groups},
        "/admin/join-rules/draft": {"description": "everyone"},
        "/admin/groups/suggest": {"roster": "user", "consent": True},
        "/admin/organization": {"member_quota_usd": 5},
        "/admin/organization/admins": {"member_id": f"{org}-user"},
    }.get(path)


async def _call(c: AsyncClient, method: str, path: str, org: str, who: str = "user") -> Any:
    params = {**WHEN, "group_by": "member", "bucket": "day"} if method == "GET" else {}
    return await c.request(method, _path(path, org, who), params=params, json=_body(method, path, org))


async def _snapshot(org: str) -> str:
    async with get_sessionmaker()() as s:
        out = []
        for m in Base.registry.mappers:
            t = m.local_table
            for row in (await s.execute(select(t))).mappings():
                if org in json.dumps(dict(row), default=str):
                    out.append(f"{t} {dict(row)}")
        return "\n".join(sorted(out))


async def test_only_the_listed_routes_are_open(boss: AsyncClient) -> None:
    routes = _routes(boss)
    assert set(routes) >= ORG_ADMIN_ROUTES, "listed, but there is no such route"
    assert len(routes) > 100
    for method, path in routes:
        if (method, path) not in ORG_ADMIN_ROUTES:
            r = await _call(boss, method, path, "mine")
            assert (r.status_code, r.json()["error"]["code"] if "error" in r.json() else r.json()["detail"]["error"]["code"]) == (403, "not_admin"), (method, path, r.text)


async def test_own_organisation_works_and_shows_nothing_else(boss: AsyncClient) -> None:
    for method, path in sorted(ORG_ADMIN_ROUTES, key=lambda r: (r[0] == "DELETE", -r[1].count("/"), r)):
        r = await _call(boss, method, path, "mine")
        no_model = path.endswith(("/draft", "/suggest"))
        already = path.endswith("/restore")
        assert r.status_code < 300 or (no_model and r.status_code == 409) or (already and r.status_code == 409), (method, path, r.status_code, r.text)
        assert "zzother" not in r.text, (method, path, r.text)


async def test_another_organisation_looks_like_nothing(boss: AsyncClient) -> None:
    before = await _snapshot("zzother")
    for method, path in sorted(ORG_ADMIN_ROUTES):
        r = await _call(boss, method, path, "zzother")
        if "{" in path:
            missing = await boss.request(method, _path(path, "nowhere"), json=_body(method, path, "zzother"),
                                         params={**WHEN, "bucket": "day"} if method == "GET" else {})
            assert r.status_code == missing.status_code, (method, path, r.text, missing.text)
            assert r.text.replace("zzother", "nowhere") == missing.text.replace("zzother", "nowhere"), (method, path)
        elif method == "GET":
            assert "zzother" not in r.text, (method, path, r.text)
    assert await _snapshot("zzother") == before


async def test_platform_admins_are_out_of_reach(boss: AsyncClient) -> None:
    before = await _snapshot("mine-root")
    for method, path in sorted(ORG_ADMIN_ROUTES):
        if method != "GET" and ("{member_id}" in path or "{credential_id}" in path) and not path.startswith(("/admin/groups/", "/admin/organization/")):
            r = await _call(boss, method, path, "mine", "root")
            assert r.status_code in (403, 409), (method, path, r.text)
    r = await boss.post("/admin/members/bulk-status", json={"member_ids": ["mine-root"], "status": "disabled"})
    assert r.json()["changed"] == 0
    assert await _snapshot("mine-root") == before


async def test_nobody_can_promote_themselves(boss: AsyncClient) -> None:
    for who in ("boss", "user"):
        r = await boss.patch(f"/admin/members/mine-{who}", json={"is_admin": True})
        assert r.status_code == 403, r.text
    async with get_sessionmaker()() as s:
        assert list(await s.scalars(select(Member.id).where(Member.is_admin))) == ["mine-root", "zzother-root"]


async def test_new_people_and_groups_are_theirs(boss: AsyncClient) -> None:
    m = await boss.post("/admin/members", json={"email": "new@x.test", "provider": "local_password"})
    g = await boss.post("/admin/groups", json={"name": "zzother team"})  # the name is free here
    assert (m.status_code, g.status_code) == (201, 201), (m.text, g.text)
    taken = await boss.post("/admin/members", json={"email": "user@zzother.test", "provider": "local_password"})
    assert taken.status_code == 409
    assert "zzother org" not in taken.text
    async with get_sessionmaker()() as s:
        assert (await s.get_one(Member, m.json()["id"])).org_id == "mine"
        assert (await s.get_one(Group, g.json()["id"])).org_id == "mine"


async def test_a_platform_admin_sees_all_and_can_narrow(
    app_client: AsyncClient, boss: AsyncClient, admin_headers: dict[str, str]
) -> None:
    everything = (await app_client.get("/admin/members", headers=admin_headers)).json()
    assert {m["org_id"] for m in everything} == set(ORGS)
    one = (await app_client.get("/admin/members?org_id=zzother", headers=admin_headers)).json()
    assert {m["org_id"] for m in one} == {"zzother"}
    r = await app_client.post("/admin/groups?org_id=zzother", headers=admin_headers, json={"name": "new"})
    assert r.json()["org_id"] == "zzother"
    # the limit ends with the request
    assert len((await app_client.get("/admin/members", headers=admin_headers)).json()) == len(everything)


async def test_an_organisation_admin_cannot_widen(boss: AsyncClient) -> None:
    r = await boss.get("/admin/members?org_id=zzother")
    assert r.status_code == 200
    assert "zzother" not in r.text


async def test_groups_take_only_their_own_people(
    app_client: AsyncClient, boss: AsyncClient, admin_headers: dict[str, str]
) -> None:
    r = await app_client.post("/admin/groups/mine-group/members", headers=admin_headers, json={"member_ids": ["zzother-user"]})
    assert r.status_code == 404, r.text
    r = await app_client.post("/admin/join-rules", headers=admin_headers, json={
        "name": "both", "conditions": {"everyone": True}, "group_ids": ["mine-group", "zzother-group"]})
    assert r.status_code in (400, 409, 422), r.text


@pytest.mark.parametrize("group_by", ["member", "allocation", "model", "group", "provider"])
async def test_every_breakdown_of_usage(boss: AsyncClient, group_by: str) -> None:
    items = (await boss.get("/admin/usage", params={**WHEN, "group_by": group_by})).json()["items"]
    if group_by != "provider":  # the model is not in the catalogue here, so it has none
        assert sum(i["total_cost_usd"] for i in items) == 3, items
    assert "zzother" not in str(items)
