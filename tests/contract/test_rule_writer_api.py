"""063 US5: describing rules in plain words. Nothing is saved, nobody's data is sent."""
from __future__ import annotations

import json
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select

from ai_api.db import get_sessionmaker
from ai_api.models import CallRecord, JoinRule
from tests.contract.test_join_api import World, _code, world  # noqa: F401

DRAFT = {"rules": [{"name": "學生", "conditions": {"name_pattern": r"s\d+"}, "groups": ["學生"]}], "questions": []}


class Model:
    """Stands in for the upstream; answers in turn and keeps what it was sent."""

    def __init__(self, *answers: Any) -> None:
        self.answers, self.sent = list(answers), []

    async def __call__(self, **kw: Any) -> Any:
        self.sent.append(kw)
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        text = a if isinstance(a, str) else json.dumps(a, ensure_ascii=False)
        return {"choices": [{"message": {"content": text}}],
                "usage": {"prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1100}}


async def _model(w: World, *, default: bool = True) -> None:
    r = await w.c.post("/admin/providers", headers=w.admin, json={
        "provider": "azure", "label": "t", "api_key": "fake-key-123", "base_url": "https://x.example"})
    assert r.status_code == 201, r.text
    r = await w.c.post("/admin/catalog/models", headers=w.admin, json={
        "slug": "azure/day", "provider": "azure", "display_name": "Day", "description": "d",
        "capabilities": ["chat", "responses"], "recommended_for": ["coding"],
        "suggested_price": {"input_per_1k": "0.001", "output_per_1k": "0.01"}})
    assert r.status_code == 201, r.text
    r = await w.c.patch("/admin/catalog/models/azure/day/self-service", headers=w.admin,
                        json={"enabled": True, "default_quota": 100000})
    assert r.status_code == 200, r.text
    if default:
        r = await w.c.patch("/admin/catalog/models/azure/day/role", headers=w.admin,
                            json={"role": "everyday", "install_default": True})
        assert r.status_code == 200, r.text


async def _admin(w: World) -> tuple[AsyncClient, str]:
    b, mid = await w.person("chief")
    r = await w.c.patch(f"/admin/members/{mid}", headers=w.admin, json={"is_admin": True})
    assert r.status_code == 200, r.text
    return b, mid


def _use(monkeypatch: pytest.MonkeyPatch, *answers: Any) -> Model:
    m = Model(*answers)
    monkeypatch.setattr("ai_api.proxy.upstream.acompletion", m)
    return m


async def _calls() -> list[CallRecord]:
    async with get_sessionmaker()() as s:
        return list(await s.scalars(select(CallRecord)))


async def test_a_description_becomes_a_draft_and_nothing_else(world: World, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    await _model(world)
    b, me = await _admin(world)
    await world.person("s123")
    gid = await world.group("學生")
    model = _use(monkeypatch, DRAFT)
    assert (await b.get("/admin/join-rules/writer")).json() == {"model": "Day"}
    r = await b.post("/admin/join-rules/draft", json={"description": "學生是 s 加學號"})
    assert r.status_code == 200, r.text
    (draft,) = r.json()["rules"]
    assert draft["group_ids"] == [gid]
    async with get_sessionmaker()() as s:
        assert await s.scalar(select(func.count()).select_from(JoinRule)) == 0
    sent = json.dumps(model.sent[0]["messages"], ensure_ascii=False)
    assert "s123" not in sent and "chief" not in sent
    (call,) = await _calls()  # paid by whoever asked
    assert (call.member_id, call.model) == (me, "azure/day") and call.cost_usd and call.cost_usd > 0

    # Saved as is, it does what the preview said.
    body = {"conditions": draft["conditions"], "group_ids": draft["group_ids"]}
    p = await b.post("/admin/join-rules/preview", json=body)
    assert [m["email"] for m in p.json()["members"]] == ["s123"]
    r = await b.post("/admin/join-rules", json={**body, "name": draft["name"], "description": "學生是 s 加學號"})
    assert r.status_code == 201, r.text
    assert (await b.post(f"/admin/join-rules/{r.json()['id']}/apply")).json() == {"joined": 1}
    await world.browser().post("/auth/local/login", json={"email": "s123", "password": "correct-horse-9"})
    assert len(model.sent) == 1  # signing in asks no model


async def test_one_more_try_then_say_so(world: World, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    await _model(world)
    b, _ = await _admin(world)
    _use(monkeypatch, "嗯…", DRAFT, "嗯…", "嗯…")
    assert (await b.post("/admin/join-rules/draft", json={"description": "學生是 s 加學號"})).status_code == 200
    r = await b.post("/admin/join-rules/draft", json={"description": "學生是 s 加學號"})
    assert (r.status_code, _code(r)) == (502, "no_answer")
    assert len(await _calls()) == 4  # every call that answered is paid for


async def test_when_the_model_cannot_be_used(world: World, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    b, _ = await _admin(world)
    body = {"description": "學生是 s 加學號"}
    assert (await b.get("/admin/join-rules/writer")).json() == {"model": None}
    r = await b.post("/admin/join-rules/draft", json=body)
    assert (r.status_code, _code(r)) == (409, "no_model")
    await _model(world)
    _use(monkeypatch, RuntimeError("key fake-key-123 refused"))
    r = await b.post("/admin/join-rules/draft", json=body)
    assert (r.status_code, _code(r)) == (502, "no_answer") and "fake-key" not in r.text
    # The bootstrap token is nobody, so nobody could be charged.
    r = await world.c.post("/admin/join-rules/draft", headers=world.admin, json=body)
    assert (r.status_code, _code(r)) == (409, "sign_in_first")


async def test_a_roster_needs_consent_and_stays_a_suggestion(world: World, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    await _model(world)
    b, _ = await _admin(world)
    _, amy = await world.person("amy")
    await world.person("not-listed")
    gid = await world.group("一班")
    model = _use(monkeypatch, {"groups": [{"group": "一班", "lines": [1]}], "questions": []})
    body = {"roster": "amy 一班\nzoe 一班"}
    assert (await b.post("/admin/groups/suggest", json=body)).status_code == 422
    assert model.sent == []
    r = await b.post("/admin/groups/suggest", json={**body, "consent": True})
    assert r.status_code == 200, r.text
    assert r.json() == {
        "groups": [{"group_id": gid, "name": "一班", "members": [{"id": amy, "email": "amy", "display_name": "amy"}]}],
        "unplaced": [], "unknown": ["zoe 一班"], "questions": []}
    sent = json.dumps(model.sent[0]["messages"], ensure_ascii=False)
    assert "zoe" not in sent and "not-listed" not in sent
    assert (await b.get(f"/admin/groups/{gid}")).json()["members"] == []


async def test_only_admins(world: World) -> None:  # noqa: F811
    b, _ = await world.person("someone")
    assert (await b.get("/admin/join-rules/writer")).status_code in (401, 403)
    assert (await b.post("/admin/join-rules/draft", json={"description": "學生是 s 加學號"})).status_code in (401, 403)
