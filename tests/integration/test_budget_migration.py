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
    finally:
        asyncio.run(run(*wipe))
        get_settings.cache_clear()
