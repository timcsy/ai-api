"""New pods must not take traffic while the database schema is behind the code."""
from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from ai_api.api import health
from ai_api.config import get_settings
from ai_api.db import dispose_engine, reset_engine_for_testing
from tests.integration.test_device_migration import _alembic_config


async def _ready(url: str) -> int:
    reset_engine_for_testing(url)
    try:
        return (await health.readyz()).status_code
    finally:
        await dispose_engine()


def test_not_ready_until_migrated(postgres_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from alembic import command

    async def run(*sql: str) -> None:
        engine = create_async_engine(postgres_url)
        async with engine.begin() as conn:
            for q in sql:
                await conn.execute(text(q))
        await engine.dispose()

    wipe = ("DROP SCHEMA public CASCADE", "CREATE SCHEMA public")
    cfg = _alembic_config(postgres_url)

    def ready() -> int:
        monkeypatch.setattr(health, "_schema_ok", False)
        return asyncio.run(_ready(postgres_url))

    try:
        asyncio.run(run(*wipe))
        assert ready() == 200  # no migration bookkeeping (local development)
        command.upgrade(cfg, "head")
        assert ready() == 200
        command.downgrade(cfg, "-1")
        assert ready() == 503
        # Rolling the code back leaves a newer schema behind: the old code must still serve.
        asyncio.run(run("UPDATE alembic_version SET version_num = '9999_future'"))
        assert ready() == 200
    finally:
        asyncio.run(run(*wipe))
        get_settings.cache_clear()
