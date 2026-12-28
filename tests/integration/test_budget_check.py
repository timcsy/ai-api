"""059 US2/US3: hourly check on Postgres — state notices, daily record, member alerts."""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, update
from ulid import ULID

from ai_api.db import get_sessionmaker
from ai_api.models import (
    Allocation,
    AuditEventType,
    AuthAuditLog,
    BudgetConfig,
    BudgetDay,
    CallOutcome,
    CallRecord,
    NotificationRecord,
    PriceList,
    SpendingAlert,
)
from ai_api.services import budget, spending, spending_alerts
from ai_api.services.members import MemberService
from ai_api.services.notifier_hook import drain_notifier_tasks

NOW = datetime(2026, 3, 20, 4, 0, tzinfo=UTC)  # noon in Taiwan
PRICES = {"azure/day": ("0.0001", "0.00001", "0.0005"), "azure/big": ("0.001", "0.0001", "0.005")}


@pytest.fixture
def mails(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    sent: list[dict[str, Any]] = []

    async def fake(_db: Any, *, to: str, subject: str, body: str) -> bool:
        sent.append({"to": to, "subject": subject, "body": body})
        return True

    monkeypatch.setattr(spending_alerts, "send_member_email", fake)
    monkeypatch.setattr(spending, "utcnow", lambda: NOW)
    return sent


async def _setup(c: AsyncClient, h: dict[str, str], make_member: Any, *, total: int = 1200, **cfg: Any) -> dict[str, str]:
    r = await c.post("/admin/providers", headers=h, json={
        "provider": "azure", "label": "t", "api_key": "fake-key-123", "base_url": "https://x.example"})
    assert r.status_code == 201, r.text
    for slug, (i, k, o) in PRICES.items():
        r = await c.post("/admin/catalog/models", headers=h, json={
            "slug": slug, "provider": "azure", "display_name": slug[6:].title(), "description": "d",
            "capabilities": ["chat", "responses"], "recommended_for": ["coding"],
            "suggested_price": {"input_per_1k": i, "cached_input_per_1k": k, "output_per_1k": o}})
        assert r.status_code == 201, r.text
    async with get_sessionmaker()() as s:  # the prices were created "now", after the fixed clock
        await s.execute(update(PriceList).values(effective_from=NOW - timedelta(days=365)))
        await s.commit()
    r = await c.patch("/admin/catalog/models/azure/day/role", headers=h, json={"role": "everyday", "install_default": True})
    assert r.status_code == 200, r.text
    ids = {}
    for who in ("a@x.com", "b@x.com"):
        mid = await make_member(who)
        ids[who] = mid
        for slug in PRICES:
            r = await c.post("/admin/allocations", headers=h, json={"member_id": mid, "resource_model": slug})
            assert r.status_code == 201, r.text
            ids[f"{who}:{slug}"] = r.json()["id"]
    if total:
        async with get_sessionmaker()() as s:
            s.add(BudgetConfig(id=1, **{
                "total_amount": Decimal(total), "currency": "USD", "twd_per_usd": Decimal(32),
                "start_date": date(2026, 3, 1), "end_date": date(2027, 2, 28), "month_weights": [100] * 12,
                "reserve_percent": 0, "borrow_percent": 0, "member_daily_alert_usd": Decimal(5),
                "member_alerts_enabled": True, "updated_at": NOW, "updated_by": "t", **cfg}))
            await s.commit()
    return ids


async def _calls(alloc: str, model: str, rows: list[tuple[datetime, float]], prompt: int = 1000) -> None:
    async with get_sessionmaker()() as s:
        for at, cost in rows:
            s.add(CallRecord(
                id=str(ULID()), request_id=str(ULID()), allocation_id=alloc, subject="x", model=model,
                started_at=at, finished_at=at, status_code=200, outcome=CallOutcome.success,
                prompt_tokens=prompt, completion_tokens=5, total_tokens=prompt + 5,
                cost_usd=Decimal(str(cost)), error_message=None))
        await s.commit()


async def _check() -> str:
    async with get_sessionmaker()() as s:
        out = await budget.run_check(s)
    await drain_notifier_tasks()
    return out


async def _count(model: Any, *where: Any) -> int:
    async with get_sessionmaker()() as s:
        return int(await s.scalar(select(func.count()).select_from(model).where(*where)) or 0)


STATE_EVENT = AuthAuditLog.event_type == AuditEventType.budget_state_changed


async def test_not_configured_does_nothing(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any, mails: list) -> None:
    ids = await _setup(app_client, admin_headers, make_member, total=0)
    await _calls(ids["a@x.com:azure/big"], "azure/big", [(NOW - timedelta(minutes=5), 90)])
    assert await _check() == "not configured"
    assert mails == []
    for m in (BudgetDay, SpendingAlert):
        assert await _count(m) == 0


async def test_state_change_notifies_once_and_records_the_day(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any, mails: list, monkeypatch: pytest.MonkeyPatch) -> None:
    ids = await _setup(app_client, admin_headers, make_member, member_alerts_enabled=False)
    # 100 a month; one heavy member and one light member → heading over, only one affected.
    days = [NOW - timedelta(days=d) for d in range(1, 9)]
    await _calls(ids["a@x.com:azure/big"], "azure/big", [(d, 8) for d in days])
    await _calls(ids["b@x.com:azure/big"], "azure/big", [(d, 0.1) for d in days])
    await _check()
    await _check()
    assert await _count(AuthAuditLog, STATE_EVENT) == 1
    async with get_sessionmaker()() as s:
        row = (await s.execute(select(BudgetDay))).scalar_one()
    assert (row.day, row.state, row.would_affect) == (date(2026, 3, 20), "tight", 1)
    assert row.spent_usd == pytest.approx(Decimal("64.8"))
    async with get_sessionmaker()() as s:  # the admin notice went through the usual mail channel
        assert (await s.execute(select(NotificationRecord.event_type))).scalars().all() == ["budget_state_changed"]
    # Next month starts fresh → one more notice, and one more daily row.
    monkeypatch.setattr(spending, "utcnow", lambda: NOW + timedelta(days=12))
    await _check()
    assert await _count(AuthAuditLog, STATE_EVENT) == 2
    assert await _count(BudgetDay) == 2


async def test_on_track_is_silent(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any, mails: list) -> None:
    ids = await _setup(app_client, admin_headers, make_member)
    await _calls(ids["a@x.com:azure/day"], "azure/day", [(NOW - timedelta(days=d), 1) for d in range(1, 9)])
    await _check()
    assert await _count(AuthAuditLog, STATE_EVENT) == 0
    assert await _count(BudgetDay) == 1


async def _alerts() -> list[SpendingAlert]:
    async with get_sessionmaker()() as s:
        return list((await s.execute(select(SpendingAlert))).scalars())


async def test_alert_once_with_reasons_and_suggestion(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any, mails: list) -> None:
    ids = await _setup(app_client, admin_headers, make_member)
    big = ids["a@x.com:azure/big"]
    await _calls(big, "azure/big", [(NOW - timedelta(days=d), 1) for d in range(1, 9)])
    await _calls(big, "azure/big", [(NOW - timedelta(minutes=m), 2) for m in (5, 10, 15, 20)], prompt=200_000)
    await _check()
    await _calls(big, "azure/big", [(NOW - timedelta(minutes=1), 50)])
    await _check()
    [a] = await _alerts()
    assert a.member_id == ids["a@x.com"] and a.emailed is True
    assert a.reasons == ["expensive_model", "long_context", "burst"]
    assert a.suggested_model == "azure/day"
    assert [m["to"] for m in mails] == ["a@x.com"]
    body = mails[0]["body"]
    assert "Day" in body and "約 10 倍" in body and "新對話" in body and "金鑰" in body
    assert "進階模型" in body and "一樣好" not in body and "b@x.com" not in body


async def test_no_alert_below_threshold_or_when_usual(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any, mails: list) -> None:
    ids = await _setup(app_client, admin_headers, make_member, total=100_000)
    await _calls(ids["a@x.com:azure/big"], "azure/big", [(NOW - timedelta(minutes=5), 4.9)])
    await _calls(ids["b@x.com:azure/big"], "azure/big", [(NOW - timedelta(days=d), 10) for d in range(6)])
    await _check()
    assert await _alerts() == [] and mails == []


async def test_service_allocations_do_not_alert_but_count(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any, mails: list) -> None:
    ids = await _setup(app_client, admin_headers, make_member)
    alloc = ids["a@x.com:azure/big"]
    async with get_sessionmaker()() as s:
        await s.execute(update(Allocation).where(Allocation.id == alloc).values(is_service_allocation=True))
        await s.commit()
    await _calls(alloc, "azure/big", [(NOW - timedelta(minutes=5), 60)])
    await _check()
    assert await _alerts() == []
    async with get_sessionmaker()() as s:
        assert (await s.execute(select(BudgetDay.spent_usd))).scalar_one() == 60


async def test_everyday_spending_is_not_called_expensive(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any, mails: list) -> None:
    ids = await _setup(app_client, admin_headers, make_member)
    day = ids["a@x.com:azure/day"]
    await _calls(day, "azure/day", [(NOW - timedelta(hours=h), 2) for h in (2, 4, 6, 8)])
    await _check()
    [a] = await _alerts()
    assert a.reasons == [] and a.suggested_model is None
    assert "平常" in mails[0]["body"]


async def test_mail_failure_still_shows_on_the_site_and_privacy(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any, mails: list, monkeypatch: pytest.MonkeyPatch) -> None:
    async def fail(*_: Any, **__: Any) -> bool:
        return False
    monkeypatch.setattr(spending_alerts, "send_member_email", fail)
    ids = await _setup(app_client, admin_headers, make_member)
    await _calls(ids["a@x.com:azure/big"], "azure/big", [(NOW - timedelta(minutes=5), 9)])
    await _check()
    [a] = await _alerts()
    assert a.emailed is False
    async with get_sessionmaker()() as s:
        mine = (await spending.member_spending(s, ids["a@x.com"]))["alert"]
        other = (await spending.member_spending(s, ids["b@x.com"]))["alert"]
    assert mine["reasons"] == ["expensive_model", "burst"]
    assert mine["suggested_model"] == {"slug": "azure/day", "display_name": "Day", "times_cheaper": 10.0}
    assert other is None
    # Tomorrow it is gone.
    monkeypatch.setattr(spending, "utcnow", lambda: NOW + timedelta(days=1))
    async with get_sessionmaker()() as s:
        assert (await spending.member_spending(s, ids["a@x.com"]))["alert"] is None


async def test_deleting_a_member_removes_alerts(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any, mails: list) -> None:
    ids = await _setup(app_client, admin_headers, make_member)
    await _calls(ids["a@x.com:azure/big"], "azure/big", [(NOW - timedelta(minutes=5), 9)])
    await _check()
    async with get_sessionmaker()() as s:
        assert await MemberService(s).delete(ids["a@x.com"])
        await s.commit()
    assert await _alerts() == []
