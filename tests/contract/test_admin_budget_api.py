"""059 US1: /admin/budget — settings, preview, overview (SQLite)."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, update

from ai_api.db import get_sessionmaker
from ai_api.models import AuditEventType, AuthAuditLog, BudgetConfig, BudgetDay, PriceList
from ai_api.services import spending
from tests.contract.test_me_spending import _seed
from tests.contract.test_me_usage import _login

NOW = datetime(2026, 3, 10, 1, 0, tzinfo=UTC)  # 09:00 in Taiwan
BODY = {
    "total_amount": 38400, "currency": "TWD", "twd_per_usd": 32,
    "start_date": "2026-01-01", "end_date": "2026-12-31", "month_weights": [100] * 12,
    "reserve_percent": 0, "borrow_percent": 0, "member_daily_alert_usd": None,
    "member_alerts_enabled": True,
    "enforce": False, "advanced_allowance_usd": None, "topup_max_usd": None, "topup_max_count": 2,
    "topup_pool_percent": 15, "member_daily_cap_usd": None,
}


@pytest.fixture(autouse=True)
def _fixed_now(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(spending, "utcnow", lambda: NOW)


async def test_requires_admin(app_client: AsyncClient) -> None:
    assert (await app_client.get("/admin/budget")).status_code == 401
    assert (await app_client.put("/admin/budget", json=BODY)).status_code == 401


async def test_unset_gives_suggestions_and_no_overview(app_client: AsyncClient, admin_headers: dict[str, str]) -> None:
    b = (await app_client.get("/admin/budget", headers=admin_headers)).json()
    assert b["config"] is None and b["overview"] is None and b["days"] == []
    s = b["suggested"]
    assert (s["reserve_percent"], s["borrow_percent"], s["twd_per_usd"]) == (10, 20, 32)
    assert len(s["month_weights"]) == 12 and s["month_weights"][6] < s["month_weights"][8]
    assert s["total_amount"] is None and s["enforce"] is False


async def test_preview_computes_without_saving(app_client: AsyncClient, admin_headers: dict[str, str]) -> None:
    mid = await _login(app_client, admin_headers, "a@x.com")
    await _seed(mid, "azure/m", [(NOW - timedelta(days=d), 1.0) for d in range(1, 9)])
    r = await app_client.post("/admin/budget/preview", headers=admin_headers, json=BODY)
    assert r.status_code == 200, r.text
    o = r.json()
    assert o["phase"] == "active" and o["state"] == "ample"
    assert o["total_usd"] == pytest.approx(1200)
    assert o["month_allotment_usd"] == pytest.approx(120)
    assert o["month_spent_usd"] == pytest.approx(8)
    assert o["everyday_configured"] is False
    async with get_sessionmaker()() as s:
        for m in (BudgetConfig, BudgetDay):
            assert await s.scalar(select(func.count()).select_from(m)) == 0


async def test_save_update_audit_and_delete(app_client: AsyncClient, admin_headers: dict[str, str]) -> None:
    r = await app_client.put("/admin/budget", headers=admin_headers, json=BODY)
    assert r.status_code == 200, r.text
    assert r.json()["config"] == BODY and r.json()["overview"]["phase"] == "active"
    r = await app_client.put("/admin/budget", headers=admin_headers, json={**BODY, "total_amount": 64000})
    assert r.json()["overview"]["total_usd"] == pytest.approx(2000)
    assert (await app_client.delete("/admin/budget", headers=admin_headers)).status_code == 204
    assert (await app_client.get("/admin/budget", headers=admin_headers)).json()["config"] is None
    async with get_sessionmaker()() as s:
        n = await s.scalar(select(func.count()).select_from(AuthAuditLog).where(
            AuthAuditLog.event_type == AuditEventType.budget_config_updated))
    assert n == 3


@pytest.mark.parametrize("bad", [
    {"total_amount": 0}, {"currency": "EUR"}, {"twd_per_usd": 0}, {"end_date": "2026-01-10"},
    {"end_date": "2030-01-01"}, {"month_weights": [1] * 11}, {"month_weights": [0] * 12},
    {"month_weights": [-1] + [1] * 11}, {"reserve_percent": 51}, {"borrow_percent": 101},
    {"member_daily_alert_usd": 0}, {"advanced_allowance_usd": 0}, {"topup_max_count": 21},
    {"topup_pool_percent": 101}, {"member_daily_cap_usd": -1}, {"topup_max_usd": 0},
])
async def test_invalid(app_client: AsyncClient, admin_headers: dict[str, str], bad: dict) -> None:
    for call in (app_client.put("/admin/budget", headers=admin_headers, json={**BODY, **bad}),
                 app_client.post("/admin/budget/preview", headers=admin_headers, json={**BODY, **bad})):
        assert (await call).status_code == 422


@pytest.mark.parametrize(("start", "end", "phase"), [
    ("2026-04-01", "2027-03-31", "not_started"), ("2025-01-01", "2025-12-31", "ended")])
async def test_outside_the_period(app_client: AsyncClient, admin_headers: dict[str, str], start: str, end: str, phase: str) -> None:
    o = (await app_client.post("/admin/budget/preview", headers=admin_headers,
                               json={**BODY, "start_date": start, "end_date": end})).json()
    assert o["phase"] == phase and o["state"] is None and o["runs_out_on"] is None


async def test_unpriced_calls_are_reported(app_client: AsyncClient, admin_headers: dict[str, str]) -> None:
    mid = await _login(app_client, admin_headers, "a@x.com")
    await _seed(mid, "azure/free", [(NOW - timedelta(hours=1), None)])
    o = (await app_client.post("/admin/budget/preview", headers=admin_headers, json=BODY)).json()
    assert o["unpriced_calls"] == 1


async def test_enforcement_fields_and_unpriced_list(app_client: AsyncClient, admin_headers: dict[str, str]) -> None:
    for slug, price in (("azure/priced", {"input_per_1k": "0.001", "output_per_1k": "0.002"}), ("azure/free", None)):
        r = await app_client.post("/admin/catalog/models", headers=admin_headers, json={
            "slug": slug, "provider": "azure", "display_name": slug, "description": "d",
            "capabilities": ["chat"], "recommended_for": ["coding"], "suggested_price": price})
        assert r.status_code == 201, r.text
    async with get_sessionmaker()() as s:  # priced "now", which is after the fixed clock
        await s.execute(update(PriceList).values(effective_from=NOW - timedelta(days=30)))
        await s.commit()
    b = (await app_client.put("/admin/budget", headers=admin_headers, json={**BODY, "advanced_allowance_usd": 8})).json()
    assert b["unpriced_models"] == ["azure/free"] and b["topups"] == []
    o = b["overview"]
    assert o["advanced_limit_usd"] == 8 and o["exhausted"] is False
    assert o["in_force"] == {"advanced_allowance_usd": 8, "topup_max_usd": 8, "member_daily_cap_usd": 10}


async def test_turning_it_on_takes_effect_without_waiting_for_the_hourly_job(app_client: AsyncClient, admin_headers: dict[str, str]) -> None:
    b = (await app_client.put("/admin/budget", headers=admin_headers, json={**BODY, "enforce": True})).json()
    assert [d["day"] for d in b["days"]] == ["2026-03-10"]
    assert b["days"][0]["advanced_limit_usd"] == 5
