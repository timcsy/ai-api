"""Fast use: mention it, then slow it down. Never switch anybody off (spec 066).

Waiting instead of answering 429: Codex does not retry a 429 from a custom provider
(`retry_429: false`), so an error would end the person's work; a slower call does not.

Every pod keeps its own queue and spaces calls by the number of pods, so all pods
together stay within the limit without sharing state.
"""
from __future__ import annotations

import asyncio
import time
from collections.abc import Sequence
from contextvars import ContextVar
from datetime import datetime, timedelta

from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.types import ASGIApp, Receive, Scope, Send

from ai_api.auth import audit
from ai_api.config import get_settings
from ai_api.db import release
from ai_api.models import (
    ActorType,
    AuditEventType,
    AuthAuditLog,
    CallOutcome,
    CallRecord,
)
from ai_api.services import people, spending, spending_alerts
from ai_api.services.notifier_email import _public_base_url

HOUR = timedelta(hours=1)
MAX_WAIT = 60.0
TOO_FAST = (
    "你同時送出太多呼叫，或這一小時用得非常快，這次排隊超過一分鐘。請稍等再試，用量降下來就會恢復。"
    "如果不是你在用，請到網站的「開始使用」頁撤回金鑰。"
)

_next: dict[str, float] = {}
_places: dict[str, asyncio.Semaphore] = {}
_held: ContextVar[list[asyncio.Semaphore] | None] = ContextVar("pace_held", default=None)
_taken = 0


def reset() -> None:
    global _taken
    _next.clear()
    _places.clear()
    _taken = 0


def running() -> int:
    return _taken


async def _sleep(seconds: float) -> None:
    await asyncio.sleep(seconds)


class PaceMiddleware:
    """Gives places back when an answer is completely over: sent, failed or cut off."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        global _taken
        held: list[asyncio.Semaphore] = []
        token = _held.set(held)
        try:
            await self.app(scope, receive, send)
        finally:
            _held.reset(token)
            for place in held:
                place.release()
                _taken -= 1


def _counted(since: datetime) -> ColumnElement[bool]:
    return and_(
        CallRecord.started_at >= since,
        CallRecord.outcome == CallOutcome.success,
        or_(CallRecord.allowance_source.is_(None), CallRecord.allowance_source != "service"),
    )


async def is_slowed(db: AsyncSession, member_id: str) -> bool:
    since = spending.utcnow() - HOUR
    calls = await db.scalar(
        select(func.count()).select_from(CallRecord).where(CallRecord.member_id == member_id, _counted(since))
    )
    return int(calls or 0) >= get_settings().pace_slow_calls


def _turn(member_id: str) -> float | None:
    """Seconds until this member's next turn, or None when the queue is too long."""
    s = get_settings()
    now = time.monotonic()
    at = max(now, _next.get(member_id, 0.0))
    if at - now > MAX_WAIT:
        return None
    _next[member_id] = at + 60 / s.pace_slow_per_minute * s.pace_pods
    return at - now


async def take_turn(db: AsyncSession, member_id: str) -> bool:
    """Wait for this person's turn. False when that would take over a minute."""
    global _taken
    slowed = await is_slowed(db, member_id)
    await release(db)  # never hold a connection while waiting

    held = _held.get()
    if held is not None:
        place = _places.setdefault(member_id, asyncio.Semaphore(get_settings().pace_at_once))
        try:
            await asyncio.wait_for(place.acquire(), MAX_WAIT)
        except TimeoutError:
            return False
        held.append(place)
        _taken += 1

    if slowed:
        wait = _turn(member_id)
        if wait is None:
            return False
        if wait > 0:
            await _sleep(wait)
    return True


def _mail(calls: int, slowed: bool) -> str:
    s = get_settings()
    now = (
        f"為了不影響其他人，現在每次呼叫會多等幾秒，平均每分鐘約 {s.pace_slow_per_minute} 次。用量降下來就會自動恢復，不用聯絡管理員。"
        if slowed
        else f"目前照常使用。一小時滿 {s.pace_slow_calls:,} 次時，每次呼叫會多等幾秒，降下來就自動恢復。"
    )
    site = _public_base_url()
    return (
        "你好，\n\n"
        f"你在 AI API 平台（{site}）過去一小時呼叫了 {calls:,} 次，比一般情況快很多。{now}\n\n"
        "  - 如果是你在用：請確認程式沒有重複執行。\n"
        f"  - 如果不是你：請到「開始使用」頁撤回可疑的金鑰：\n    {site}/start#keys\n\n"
        "— AI API Manager\n"
    )


async def _told_admins(db: AsyncSession, since: datetime) -> set[str]:
    rows = await db.scalars(
        select(AuthAuditLog.details).where(
            AuthAuditLog.event_type == AuditEventType.members_slowed, AuthAuditLog.created_at >= since
        )
    )
    return {m["member_id"] for d in rows if d for m in d["members"]}


async def check(db: AsyncSession) -> tuple[int, int]:
    """Every few minutes. Returns (members reminded, members the admins were told about)."""
    s = get_settings()
    now = spending.utcnow()
    calls = func.count()
    busy: Sequence[tuple[str, int]] = [
        (str(m), int(n))
        for m, n in await db.execute(
            select(CallRecord.member_id, calls)
            .where(CallRecord.member_id.is_not(None), _counted(now - HOUR))
            .group_by(CallRecord.member_id)
            .having(calls >= s.pace_remind_calls)
            .order_by(calls.desc())
        )
    ]
    if not busy:
        return 0, 0
    day_start = spending.local_day_start(now)
    who = await people.by_ids(db, [m for m, _ in busy])

    # Told first: the admins' notice must not depend on every member's mail going out.
    known = await _told_admins(db, day_start)
    slowed = [(m, n) for m, n in busy if n >= s.pace_slow_calls and m not in known]
    if slowed:
        await audit.record(
            db,
            event_type=AuditEventType.members_slowed,
            actor_type=ActorType.system,
            target_type="member",
            # One notice for all: notices of one kind within five minutes are merged.
            details={
                "members": [
                    {"member_id": m, "name": who[m].display_name or who[m].email, "calls": n} for m, n in slowed
                ]
            },
        )
        await db.commit()

    reminded = 0
    for member_id, n in busy:
        if who[member_id].usable and await spending_alerts.alert_fast(
            db, who[member_id], now, subject="[AI API] 你這一小時用得很快", body=_mail(n, n >= s.pace_slow_calls)
        ):
            reminded += 1
    return reminded, len(slowed)
