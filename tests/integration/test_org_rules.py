"""064 US4–US6: where a new account goes, moving an old one, models kept to some."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select

from ai_api.api.auth import _find_or_create_oidc_member
from ai_api.db import get_sessionmaker
from ai_api.models import (
    AuthAuditLog,
    CallRecord,
    Group,
    GroupMember,
    Member,
    MemberProvider,
    Organization,
)
from ai_api.org_scope import only_org
from ai_api.services import org_rules
from ai_api.services.access import AccessService
from ai_api.services.groups import GroupService
from ai_api.services.join_rules import JoinRuleService
from ai_api.services.members import MemberService
from tests.integration.test_budget_check import NOW, _setup, mails  # noqa: F401
from tests.integration.test_budget_gate import A, B

Client = tuple[AsyncClient, dict[str, str], Any]


@pytest.fixture
async def http(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any) -> Client:
    async with get_sessionmaker()() as s:
        for i, name in (("default", "預設"), ("o2", "二"), ("o3", "三")):
            s.add(Organization(id=i, name=name, created_at=NOW))
        await s.commit()
    return app_client, admin_headers, make_member


async def _rule(http: Client, org: str, status: int = 201, **conditions: str) -> Any:
    r = await http[0].post("/admin/org-rules", headers=http[1], json={"org_id": org, "conditions": conditions})
    assert r.status_code == status, r.text
    return r.json()


async def _google(email: str) -> Member:
    """As the first Google sign-in does it."""
    async with get_sessionmaker()() as s:
        m = await _find_or_create_oidc_member(
            s, SimpleNamespace(email=email, external_id=email, display_name=email)
        )
        await JoinRuleService(s).on_sign_in(m)
        await s.commit()
        return m


async def _groups(member_id: str) -> set[str]:
    async with get_sessionmaker()() as s:
        return {g.name for g, _ in await GroupService(s).details_of(member_id)}


async def _group(org: str, name: str, member_id: str | None = None, **rule: Any) -> str:
    async with get_sessionmaker()() as s:
        gid = f"g-{name}"
        s.add(Group(id=gid, org_id=org, name=name, created_at=NOW, created_by="t"))
        await s.flush()
        if member_id:
            s.add(GroupMember(group_id=gid, member_id=member_id, source="manual", added_at=NOW, added_by="t"))
        if rule:
            await JoinRuleService(s).save(
                None, {"name": name, "conditions": rule, "group_ids": [gid], "enabled": True}, by=None
            )
        await s.commit()
        return gid


async def test_the_first_fitting_rule_decides(http: Client) -> None:
    await _rule(http, "o2", email_domain="x.edu", name_starts="s")
    rules = await _rule(http, "o3", email_domain="x.edu")
    assert (await _google("s1@x.edu")).org_id == "o2"
    assert (await _google("t1@x.edu")).org_id == "o3"
    assert (await _google("s1@y.edu")).org_id == "default"
    r = await http[0].post("/admin/org-rules/order", headers=http[1], json={"ids": [x["id"] for x in reversed(rules)]})
    assert [x["org_id"] for x in r.json()] == ["o3", "o2"]
    assert (await _google("s2@x.edu")).org_id == "o3"
    r = await http[0].post("/admin/org-rules/order", headers=http[1], json={"ids": [rules[0]["id"]]})
    assert r.status_code == 422


async def test_only_a_verified_email_counts(http: Client) -> None:
    await _rule(http, "o2", 422, name_starts="s")
    await _rule(http, "o2", 422, email_suffix="x.edu")  # would fit someone@notx.edu
    await _rule(http, "nope", 404, email_domain="x.edu")
    await _rule(http, "o2", email_domain="x.edu")
    await _rule(http, "o3", email_suffix=".y.edu")
    async with get_sessionmaker()() as s:
        typed = await MemberService(s).create(
            email="p@x.edu", provider=MemberProvider.local_password, initial_password="Correct-horse-9-x"
        )
        assert typed.member.org_id == "default"
        with only_org("o3"):  # made by an organisation's own admin: it stays there
            own = await MemberService(s).create(email="g@x.edu", provider=MemberProvider.google_oidc)
        assert own.member.org_id == "o3"
        await s.commit()
    assert (await _google("a@m.y.edu")).org_id == "o3"


async def test_joins_the_groups_of_its_organisation_only_and_runs_nothing(http: Client) -> None:
    await _rule(http, "o2", email_domain="x.edu")
    await _group("o2", "同學", email_domain="x.edu")
    await _group("default", "別處", email_domain="x.edu")
    m = await _google("s1@x.edu")
    assert await _groups(m.id) == {"同學"}
    assert (m.is_admin, m.is_org_admin) == (False, False)


async def test_a_disabled_organisation_and_a_failing_rule(http: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    await _rule(http, "o2", email_domain="x.edu")
    assert (await http[0].patch("/admin/organizations/o2", headers=http[1], json={"disabled": True})).status_code == 200
    m = await _google("s1@x.edu")
    assert (m.org_id, m.usable) == ("o2", False)

    def boom(*a: Any) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(org_rules, "first_match", boom)
    assert (await _google("s2@x.edu")).org_id == "default"


async def test_an_existing_account_is_suggested_not_moved(http: Client) -> None:
    m = await _google("s1@x.edu")
    rules = await _rule(http, "o2", email_domain="x.edu")
    assert (await _google("s1@x.edu")).org_id == "default"
    url = "/admin/org-rules/suggestions"
    found = (await http[0].get(url, headers=http[1])).json()
    assert [(f["member_id"], f["from_org_id"], f["to_org_id"]) for f in found] == [(m.id, "default", "o2")]
    r = await http[0].post(f"/admin/members/{m.id}/move", headers=http[1], json={"org_id": "o2"})
    assert r.status_code == 204, r.text
    assert (await http[0].get(url, headers=http[1])).json() == []
    assert (await http[0].delete(f"/admin/org-rules/{rules[0]['id']}", headers=http[1])).json() == []


async def _models(member_id: str) -> set[str]:
    async with get_sessionmaker()() as s:
        return set(await AccessService(s).models_for(member_id))


async def test_moving_shows_first_and_leaves_the_past(http: Client) -> None:
    ids = await _setup(*http, total=0)
    await _group("default", "舊班", ids[A])
    await _group("o2", "新班", everyone=True)
    async with get_sessionmaker()() as s:
        (await s.get(Member, ids[A])).is_org_admin = True  # type: ignore[union-attr]
        s.add(CallRecord(
            id="c1", request_id="c1", allocation_id=ids[f"{A}:azure/big"], member_id=ids[A], org_id="default",
            subject="x", model="azure/big", outcome="success", started_at=NOW, finished_at=NOW, status_code=200))
        await s.commit()
        audits = await s.scalar(select(func.count()).select_from(AuthAuditLog))
    r = await http[0].patch("/admin/catalog/models/azure/big/access", headers=http[1], json={"org_ids": ["default"]})
    assert r.json()["org_ids"] == ["default"]

    url = f"/admin/members/{ids[A]}/move"
    p = (await http[0].get(url, headers=http[1], params={"to": "o2"})).json()
    assert (p["leaves_groups"], p["joins_groups"]) == (["舊班"], ["新班"])
    assert (p["gains_models"], p["loses_models"]) == ([], ["azure/big"])
    assert p["stops_running_organization"] is True
    async with get_sessionmaker()() as s:  # looking changed nothing
        m = await s.get(Member, ids[A])
        assert m and (m.org_id, m.is_org_admin) == ("default", True)
        assert await s.scalar(select(func.count()).select_from(AuthAuditLog)) == audits + 1  # type: ignore[operator]
    assert await _groups(ids[A]) == {"舊班"}

    assert (await http[0].post(url, headers=http[1], json={"org_id": "o2"})).status_code == 204
    async with get_sessionmaker()() as s:
        m = await s.get(Member, ids[A])
        assert m and (m.org_id, m.is_org_admin) == ("o2", False)
        assert (await s.get(CallRecord, "c1")).org_id == "default"  # type: ignore[union-attr]
        rows = (await s.scalars(select(AuthAuditLog).where(AuthAuditLog.event_type == "member_moved"))).all()
        assert {r.org_id: r.details for r in rows} == {"default": {"direction": "left"}, "o2": {"direction": "joined"}}
    assert await _groups(ids[A]) == {"新班"}
    assert (await http[0].post(url, headers=http[1], json={"org_id": "o2"})).status_code == 409
    assert (await http[0].post(url, headers=http[1], json={"org_id": "zz"})).status_code == 404


async def test_a_model_kept_to_one_organisation(http: Client) -> None:
    ids = await _setup(*http, total=0)
    everything = await _models(ids[B])
    assert "azure/big" in everything
    url = "/admin/catalog/models/azure/big"
    assert (await http[0].patch(f"{url}/access", headers=http[1], json={"org_ids": ["zz"]})).status_code == 422
    assert (await http[0].patch(f"{url}/access", headers=http[1], json={"org_ids": ["o2"]})).status_code == 200
    # Both hold allocations and could use it a moment ago.
    assert await _models(ids[B]) == everything - {"azure/big"}
    assert (await http[0].post(f"/admin/members/{ids[A]}/move", headers=http[1], json={"org_id": "o2"})).status_code == 204
    assert "azure/big" in await _models(ids[A])

    # A blocked group still wins over an allowed organisation.
    gid = await _group("o2", "不行", ids[A])
    r = await http[0].post(f"{url}/access-preview", headers=http[1], json={"default_access": "open", "org_ids": ["o2"]})
    assert r.json()["visible_member_count"] == 1
    r = await http[0].post(f"{url}/access-preview", headers=http[1],
                           json={"default_access": "open", "org_ids": ["o2"], "denied_groups": [gid]})
    assert r.json()["visible_member_count"] == 0
    await http[0].patch(f"{url}/access", headers=http[1], json={"org_ids": []})
    assert await _models(ids[B]) == everything
