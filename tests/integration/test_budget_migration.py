"""059: migration 0028 adds three tables and can be reverted (Postgres)."""
from __future__ import annotations

import asyncio

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from ai_api.config import get_settings
from tests.integration.test_device_migration import _alembic_config


def test_migration_0028_roundtrip(postgres_url: str) -> None:
    from alembic import command

    async def run(*sql: str) -> list[tuple]:
        engine = create_async_engine(postgres_url)
        out: list[tuple] = []
        async with engine.begin() as conn:
            for q in sql:
                r = await conn.execute(text(q))
                if r.returns_rows:
                    out = [tuple(x) for x in r.all()]
        await engine.dispose()
        return out

    tables = (
        "SELECT table_name FROM information_schema.tables WHERE table_name IN "
        "('budget_config', 'budget_days', 'spending_alerts') ORDER BY 1"
    )
    wipe = ("DROP SCHEMA public CASCADE", "CREATE SCHEMA public")
    cfg = _alembic_config(postgres_url)
    try:
        asyncio.run(run(*wipe))
        command.upgrade(cfg, "0028_annual_budget")
        assert len(asyncio.run(run(tables))) == 3
        command.downgrade(cfg, "0027_model_role")
        assert asyncio.run(run(tables)) == []

        # 0029 adds the enforcement columns; an existing budget stays switched off.
        command.upgrade(cfg, "0028_annual_budget")
        asyncio.run(run(
            "INSERT INTO budget_config (id, total_amount, currency, twd_per_usd, start_date, end_date, "
            "month_weights, reserve_percent, borrow_percent, member_alerts_enabled, updated_at) VALUES "
            "(1, 1, 'USD', 32, '2026-01-01', '2026-12-31', '[]', 10, 20, true, now())"
        ))
        command.upgrade(cfg, "0029_budget_enforcement")
        assert asyncio.run(run("SELECT enforce, topup_max_count, topup_pool_percent FROM budget_config")) == [(False, 2, 15)]
        command.downgrade(cfg, "0028_annual_budget")
        assert asyncio.run(run("SELECT id FROM budget_config")) == [(1,)]

        # 0032 adds one empty column to the daily record.
        command.upgrade(cfg, "0032_monthly_quota")
        asyncio.run(run(
            "INSERT INTO budget_days (day, state, allotment_usd, spent_usd, would_affect, alerted_members, "
            "exhausted, updated_at) VALUES ('2026-01-01', 'ample', 1, 0, 0, 0, false, now())"
        ))
        assert asyncio.run(run("SELECT quota_usd FROM budget_days")) == [(None,)]
        command.downgrade(cfg, "0031_key_lifetime")
        assert asyncio.run(run("SELECT day FROM budget_days")) != []
    finally:
        asyncio.run(run(*wipe))
        get_settings.cache_clear()
