"""063: rules run at every sign-in, and never stop one."""
from __future__ import annotations

import pytest
from httpx import AsyncClient

from ai_api.db import get_sessionmaker
from ai_api.models import MemberProvider
from ai_api.services.groups import GroupService
from ai_api.services.join_rules import JoinRuleService
from ai_api.services.members import MemberService

PASSWORD = "Correct-horse-battery-9"


async def setup(rules: dict[str, dict], login: str = "s123") -> tuple[str, dict[str, str]]:
    """A local account made before the rules, plus one rule per new group."""
    async with get_sessionmaker()() as s:
        made = await MemberService(s).create(
            email=login, provider=MemberProvider.local_password, initial_password=PASSWORD
        )
        ids = {}
        for name, conditions in rules.items():
            ids[name] = (await GroupService(s).create({"name": name}, by=None)).id
            await JoinRuleService(s).save(
                None,
                {"name": name, "conditions": conditions, "group_ids": [ids[name]], "enabled": True},
                by=None,
            )
        await s.commit()
        return made.member.id, ids


async def sign_in(c: AsyncClient, login: str = "s123") -> int:
    r = await c.post("/auth/local/login", json={"email": login, "password": PASSWORD})
    return r.status_code


async def groups_of(member_id: str) -> set[str]:
    async with get_sessionmaker()() as s:
        return {g.name for g, _ in await GroupService(s).details_of(member_id)}


@pytest.mark.integration
@pytest.mark.asyncio
async def test_every_matching_rule_applies_at_sign_in(app_client: AsyncClient) -> None:
    mid, _ = await setup(
        {"a": {"name_starts": "s"}, "b": {"signin": "password"}, "c": {"signin": "google"}}
    )
    assert await groups_of(mid) == set()
    assert await sign_in(app_client) == 200
    assert await groups_of(mid) == {"a", "b"}


@pytest.mark.integration
@pytest.mark.asyncio
async def test_taken_out_by_hand_stays_out_until_added_by_hand(app_client: AsyncClient) -> None:
    mid, ids = await setup({"a": {"everyone": True}})
    await sign_in(app_client)
    async with get_sessionmaker()() as s:
        await GroupService(s).remove(ids["a"], [mid], by="x")
        await s.commit()
    await sign_in(app_client)
    assert await groups_of(mid) == set()
    async with get_sessionmaker()() as s:
        await GroupService(s).add(ids["a"], [mid], by="x")
        await s.commit()
    await sign_in(app_client)
    assert await groups_of(mid) == {"a"}


@pytest.mark.integration
@pytest.mark.asyncio
async def test_a_broken_rule_does_not_stop_sign_in(
    app_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    mid, _ = await setup({"a": {"everyone": True}})

    async def boom(*a: object, **k: object) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(GroupService, "add", boom)
    assert await sign_in(app_client) == 200
    assert await groups_of(mid) == set()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_new_google_account_and_admin_created_account(app_client: AsyncClient) -> None:
    await setup({"d": {"email_domain": "x.edu"}})
    async with get_sessionmaker()() as s:
        svc = MemberService(s)
        google = await svc.create(email="new@x.edu", provider=MemberProvider.google_oidc)
        typed = await svc.create(
            email="typed@x.edu", provider=MemberProvider.local_password, initial_password=PASSWORD
        )
        await s.commit()
    assert await groups_of(google.member.id) == {"d"}
    assert await groups_of(typed.member.id) == set()
