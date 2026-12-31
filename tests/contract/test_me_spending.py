"""058 US1: GET /me/spending — the member's own cost today / this month."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from ulid import ULID

from ai_api.api.deps import CSRF_HEADER
from ai_api.db import get_sessionmaker
from ai_api.models import (
    Allocation,
    AllocationOrigin,
    AllocationStatus,
    CallOutcome,
    CallRecord,
)
from ai_api.services import spending
from tests.contract.test_me_usage import _login

# 2026-03-10 09:00 in Taiwan.
NOW = datetime(2026, 3, 10, 1, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _fixed_now(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(spending, "utcnow", lambda: NOW)


async def _seed(member_id: str, model: str, calls: list[tuple[datetime, float | None]]) -> None:
    async with get_sessionmaker()() as s:
        alloc_id = str(ULID())
        s.add(Allocation(
            id=alloc_id, member_id=member_id, subject_snapshot=model, resource_model=model,
            status=AllocationStatus.active, created_at=NOW, revoked_at=None, created_by="test",
            note=None, quota_tokens_per_month=None, is_service_allocation=False,
            quota_locked=False, origin=AllocationOrigin.admin,
        ))
        for at, cost in calls:
            s.add(CallRecord(
                id=str(ULID()), request_id=str(ULID()), allocation_id=alloc_id, subject=model,
                model=model, started_at=at, finished_at=at, status_code=200,
                outcome=CallOutcome.success, prompt_tokens=5, completion_tokens=5, total_tokens=10,
                cost_usd=cost, error_message=None,
            ))
        await s.commit()


async def test_requires_login(app_client: AsyncClient) -> None:
    assert (await app_client.get("/me/spending")).status_code == 401


async def test_no_usage_is_zero_not_error(app_client: AsyncClient, admin_headers: dict[str, str]) -> None:
    await _login(app_client, admin_headers, "z@x.com")
    b = (await app_client.get("/me/spending")).json()
    assert b == {
        "today_usd": 0.0, "month_usd": 0.0, "month_start": "2026-03-01T00:00:00+08:00",
        "has_unpriced": False, "models": [], "alert": None, "slowed": False, "twd_per_usd": None,
        "quota": {"status": "counting", "percent": 0, "resets_on": "2026-04-01",
                  "topup": {"max_percent": 100, "left": 2},
                  "sources": [{"kind": "personal", "name": None, "percent": 0,
                               "expires_on": "2026-04-01", "note": None}]},
        "quota_usd": 30, "outlook": None,
    }


async def test_totals_order_and_local_day_boundary(
    app_client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    mid = await _login(app_client, admin_headers, "a@x.com")
    midnight = datetime(2026, 3, 9, 16, 0, tzinfo=UTC)  # 03-10 00:00 in Taiwan
    month = datetime(2026, 2, 28, 16, 0, tzinfo=UTC)  # 03-01 00:00 in Taiwan
    await _seed(mid, "azure/small", [(midnight, 0.5), (midnight - timedelta(seconds=1), 0.5)])
    await _seed(mid, "azure/big", [(month, 3.0), (month - timedelta(seconds=1), 100.0)])
    b = (await app_client.get("/me/spending")).json()
    assert b["today_usd"] == pytest.approx(0.5)
    assert b["month_usd"] == pytest.approx(4.0)
    assert [(m["model"], m["cost_usd"], m["percent"], m["call_count"]) for m in b["models"]] == [
        ("azure/big", 3.0, 75, 1), ("azure/small", 1.0, 25, 2),
    ]


async def test_first_of_month_early_morning(
    app_client: AsyncClient, admin_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """At 02:00 on the 1st in Taiwan it is still last month in UTC; today must not exceed month."""
    monkeypatch.setattr(spending, "utcnow", lambda: datetime(2026, 3, 31, 18, 0, tzinfo=UTC))
    mid = await _login(app_client, admin_headers, "b@x.com")
    await _seed(mid, "azure/m", [(datetime(2026, 3, 31, 17, 0, tzinfo=UTC), 2.0),
                                 (datetime(2026, 3, 31, 10, 0, tzinfo=UTC), 7.0)])
    b = (await app_client.get("/me/spending")).json()
    assert (b["today_usd"], b["month_usd"]) == (2.0, 2.0)
    assert b["month_start"] == "2026-04-01T00:00:00+08:00"


async def test_other_members_stay_hidden(app_client: AsyncClient, admin_headers: dict[str, str]) -> None:
    other = await _login(app_client, admin_headers, "secret-other@x.com")
    await _seed(other, "azure/private", [(NOW - timedelta(hours=1), 7.0)])
    mid = await _login(app_client, admin_headers, "me@x.com")
    await _seed(mid, "azure/m", [(NOW - timedelta(hours=1), 3.0)])
    r = await app_client.get("/me/spending", params={"member_id": other})
    assert r.json()["month_usd"] == 3.0
    for leaked in (other, "secret-other", "azure/private", "10.0", "7.0"):
        assert leaked not in r.text


async def test_unpriced_is_flagged(app_client: AsyncClient, admin_headers: dict[str, str]) -> None:
    other = await _login(app_client, admin_headers, "o@x.com")
    await _seed(other, "azure/m", [(NOW - timedelta(hours=1), 1000.0)])
    mid = await _login(app_client, admin_headers, "t@x.com")
    await _seed(mid, "azure/n", [(NOW - timedelta(hours=1), 0.01), (NOW - timedelta(hours=1), None)])
    b = (await app_client.get("/me/spending")).json()
    assert b["has_unpriced"] is True


async def test_topup_by_percent_of_the_quota(app_client: AsyncClient, admin_headers: dict[str, str]) -> None:
    r = await app_client.put("/admin/budget", headers=admin_headers, json={
        "total_amount": 1200, "currency": "USD", "twd_per_usd": 32, "start_date": "2026-01-01",
        "end_date": "2026-12-31", "month_weights": [100] * 12, "reserve_percent": 0, "borrow_percent": 0,
        "member_alerts_enabled": False, "enforce": True, "advanced_allowance_usd": 8, "topup_max_usd": 4})
    assert r.status_code == 200, r.text
    mid = await _login(app_client, admin_headers, "a@x.com")
    await _seed(mid, "azure/m", [(NOW - timedelta(hours=1), 4.0)])
    b = (await app_client.get("/me/spending")).json()
    assert b["twd_per_usd"] == 32
    assert b["quota_usd"] == 8 and b["outlook"] is None  # one active day says little
    assert b["quota"]["percent"] == 50 and b["quota"]["topup"] == {"max_percent": 50, "left": 2}
    csrf = {CSRF_HEADER: app_client.cookies.get("aiapi_csrf") or ""}

    async def topup(body: dict) -> tuple[int, dict]:
        r = await app_client.post("/me/budget/topups", headers=csrf, json={"purpose": "期末專題報告", **body})
        return r.status_code, r.json()
    status, q = await topup({"percent": 25})
    assert (status, q["percent"]) == (201, 40)
    status, err = await topup({"percent": 51})
    assert status == 409 and "50%" in str(err)
    assert (await topup({"amount_usd": 1}))[0] == 201  # what an already open page still sends
    for bad in ({}, {"percent": 0}, {"percent": 5, "amount_usd": 1}):
        assert (await topup(bad))[0] == 422


async def test_exchange_rate_for_the_currency_switch(
    app_client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    assert (await app_client.get("/me/exchange-rate")).status_code == 401
    await _login(app_client, admin_headers, "r@x.com")
    r = await app_client.get("/me/exchange-rate")
    assert (r.status_code, r.json()) == (200, {"twd_per_usd": None})
