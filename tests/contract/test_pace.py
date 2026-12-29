"""Spec 066: fast use is mentioned, then slowed down — never switched off."""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from unittest.mock import patch

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from ulid import ULID

from ai_api.config import get_settings
from ai_api.db import get_sessionmaker
from ai_api.models import (
    Allocation,
    AllocationStatus,
    AuditEventType,
    AuthAuditLog,
    CallOutcome,
    CallRecord,
    ModelCatalog,
    SpendingAlert,
)
from ai_api.services import pace, spending_alerts

MODEL = "azure/gpt-5"
ANSWER = {"id": "x", "choices": [], "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}


@pytest.fixture(autouse=True)
def waits(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[float]]:
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    monkeypatch.setattr(pace, "_sleep", sleep)
    s = get_settings()
    monkeypatch.setattr(s, "pace_remind_calls", 6)
    monkeypatch.setattr(s, "pace_slow_calls", 12)
    monkeypatch.setattr(pace, "get_settings", lambda: s)
    pace.reset()
    yield slept
    pace.reset()


@pytest.fixture
def mails(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str, str]]:
    sent: list[tuple[str, str, str]] = []

    async def fake(_db: Any, *, to: str, subject: str, body: str) -> bool:
        sent.append((to, subject, body))
        return True

    monkeypatch.setattr(spending_alerts, "send_member_email", fake)
    return sent


async def _person(c: AsyncClient, h: dict[str, str], email: str) -> dict[str, Any]:
    async with get_sessionmaker()() as s:
        if await s.scalar(select(ModelCatalog).where(ModelCatalog.slug == MODEL)) is None:
            now = datetime.now(UTC)
            s.add(ModelCatalog(
                slug=MODEL, provider="azure", display_name="m", family="x", description="",
                modality_input=["text"], modality_output=["text"], capabilities=["chat"], context_window=1,
                cost_tier="low", recommended_for=[], tags=[], example_request={}, status="active",
                created_at=now, updated_at=now, default_access="open", self_service_enabled=False))
            await s.commit()
            await c.post("/admin/providers", headers=h, json={
                "provider": "azure", "label": "t", "api_key": "az-test-12345678"})
    r = await c.post("/admin/allocations", headers=h, json={"subject": email, "resource_model": MODEL})
    assert r.status_code == 201, r.text
    return dict(r.json())


async def _calls(person: dict[str, Any], n: int, *, minutes_ago: int = 5, **kw: Any) -> str:
    async with get_sessionmaker()() as s:
        a = await s.get(Allocation, person["id"])
        assert a is not None and a.member_id
        at = datetime.now(UTC) - timedelta(minutes=minutes_ago)
        s.add_all([CallRecord(**{
            "id": str(ULID()), "request_id": str(ULID()), "allocation_id": a.id, "member_id": a.member_id,
            "subject": a.subject_snapshot, "model": MODEL, "started_at": at, "finished_at": at, "status_code": 200,
            "outcome": CallOutcome.success, "cost_usd": Decimal("0.01"), "allowance_source": "personal", **kw,
        }) for _ in range(n)])
        await s.commit()
        return a.member_id


async def _ask(c: AsyncClient, person: dict[str, Any], **body: Any) -> Any:
    return await c.post("/v1/chat/completions", headers={"Authorization": f"Bearer {person['token']}"},
                        json={"model": MODEL, "messages": [{"role": "user", "content": "hi"}], **body})


@pytest.fixture
def upstream() -> Iterator[None]:
    async def answer(*a: Any, **k: Any) -> dict[str, Any]:
        return ANSWER

    with patch("ai_api.proxy.upstream.acompletion", new=answer):
        yield


async def test_only_the_very_fast_person_waits_and_nothing_fails(
    app_client: AsyncClient, admin_headers: dict[str, str], waits: list[float], upstream: None
) -> None:
    fast, other = [await _person(app_client, admin_headers, f"{n}@x.com") for n in "ab"]
    await _calls(fast, 12)
    await _calls(other, 11)
    for _ in range(3):
        assert (await _ask(app_client, fast)).status_code == 200
    assert (await _ask(app_client, other)).status_code == 200
    gap = 60 / 20 * get_settings().pace_pods  # each pod keeps its own queue, so together ≤ 20 a minute
    assert [round(w) for w in waits] == [gap, gap * 2]


async def test_old_failed_and_service_calls_do_not_count(
    app_client: AsyncClient, admin_headers: dict[str, str], waits: list[float], upstream: None
) -> None:
    p = await _person(app_client, admin_headers, "a@x.com")
    await _calls(p, 20, minutes_ago=61)
    await _calls(p, 20, outcome=CallOutcome.upstream_error)
    await _calls(p, 20, allowance_source="service")
    for _ in range(3):
        assert (await _ask(app_client, p)).status_code == 200
    assert waits == []


async def test_service_use_is_never_slowed(
    app_client: AsyncClient, admin_headers: dict[str, str], waits: list[float], upstream: None
) -> None:
    p = await _person(app_client, admin_headers, "a@x.com")
    await _calls(p, 20)
    async with get_sessionmaker()() as s:
        (await s.get(Allocation, p["id"])).is_service_allocation = True  # type: ignore[union-attr]
        await s.commit()
    for _ in range(3):
        assert (await _ask(app_client, p)).status_code == 200
    assert waits == []


async def test_a_queue_over_a_minute_is_refused_with_a_reason(
    app_client: AsyncClient, admin_headers: dict[str, str], waits: list[float], upstream: None
) -> None:
    p = await _person(app_client, admin_headers, "a@x.com")
    await _calls(p, 12)
    answers = [await _ask(app_client, p) for _ in range(25)]
    refused = [r for r in answers if r.status_code != 200]
    assert max(waits) <= 60 and refused
    assert {(r.status_code, r.json()["error"]["code"]) for r in refused} == {(429, "too_fast")}
    assert "撤回金鑰" in refused[0].json()["error"]["message"]
    async with get_sessionmaker()() as s:
        n = await s.scalar(select(func.count()).where(CallRecord.outcome == CallOutcome.rejected_too_fast))
    assert n == len(refused)


@pytest.mark.parametrize("stream", [False, True])
async def test_calls_at_once_are_limited_and_the_place_comes_back(
    app_client: AsyncClient, admin_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch, stream: bool
) -> None:
    monkeypatch.setattr(pace.get_settings(), "pace_at_once", 2)
    p = await _person(app_client, admin_headers, "a@x.com")
    running = most = 0

    async def work() -> None:
        nonlocal running, most
        running += 1
        most = max(most, running)
        await asyncio.sleep(0.02)
        running -= 1

    async def answer(*a: Any, **k: Any) -> Any:
        if not k.get("stream"):
            await work()
            return ANSWER

        async def chunks() -> AsyncIterator[dict[str, Any]]:
            await work()
            yield ANSWER

        return chunks()

    with patch("ai_api.proxy.upstream.acompletion", new=answer):
        got = await asyncio.gather(*(_ask(app_client, p, stream=stream) for _ in range(6)))
    assert [r.status_code for r in got] == [200] * 6
    assert most == 2
    assert pace.running() == 0


async def test_a_failed_call_gives_its_place_back(
    app_client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    p = await _person(app_client, admin_headers, "a@x.com")

    async def broken(*a: Any, **k: Any) -> Any:
        raise RuntimeError("down")

    with patch("ai_api.proxy.upstream.acompletion", new=broken):
        assert (await _ask(app_client, p)).status_code >= 500
    assert pace.running() == 0


async def test_check_reminds_once_a_day_and_advises_admins_without_stopping(
    app_client: AsyncClient, admin_headers: dict[str, str], mails: list[tuple[str, str, str]]
) -> None:
    quick, fast, faster, calm = [await _person(app_client, admin_headers, f"{n}@x.com") for n in "abcd"]
    await _calls(quick, 6)
    ids = {await _calls(fast, 12), await _calls(faster, 13)}
    calm_id = await _calls(calm, 5)
    async with get_sessionmaker()() as s:
        assert await pace.check(s) == (3, 2)
        assert await pace.check(s) == (0, 0)
        assert len(mails) == 3
        assert all("撤回" in body and "http" in body for _, _, body in mails)
        told = (await s.scalars(select(SpendingAlert))).all()
        assert all(a.reasons == ["fast"] and a.emailed for a in told) and calm_id not in {a.member_id for a in told}
        [event] = (await s.scalars(select(AuthAuditLog).where(
            AuthAuditLog.event_type == AuditEventType.members_slowed))).all()
        assert {m["member_id"] for m in event.details["members"]} == ids  # both, in one notice
        assert set((await s.scalars(select(Allocation.status))).all()) == {AllocationStatus.active}
        assert await pace.is_slowed(s, next(iter(ids))) and not await pace.is_slowed(s, calm_id)


def test_admin_notice_says_who_how_much_and_what_to_do() -> None:
    from ai_api.services.notifier import NotificationEvent
    from ai_api.services.notifier_email import render_event_email

    subject, body = render_event_email(NotificationEvent(
        event_type="members_slowed", target_type="member", target_id=None, occurred_at=datetime.now(UTC),
        audit_event_id=None, details={"members": [{"member_id": "m1", "name": "甲", "calls": 1300}]}))
    assert "太快" in subject
    assert "甲" in body and "1,300" in body and "/admin/member/m1" in body and "沒有停用" in body
