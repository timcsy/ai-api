"""The migrated database and the ORM models must describe the same schema.

Tests build tables from the models, production from the migrations: a difference
means the tests check rules that production does not have (or the reverse).
"""
from __future__ import annotations

import asyncio

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from ai_api.config import get_settings
from tests.integration.test_device_migration import _alembic_config


def test_no_drift_between_migrations_and_models(postgres_url: str) -> None:
    from alembic import command

    async def wipe() -> None:
        engine = create_async_engine(postgres_url)
        async with engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA public CASCADE"))
            await conn.execute(text("CREATE SCHEMA public"))
        await engine.dispose()

    cfg = _alembic_config(postgres_url)
    try:
        asyncio.run(wipe())
        command.upgrade(cfg, "head")
        command.check(cfg)  # raises with the list of differences
    finally:
        asyncio.run(wipe())
        get_settings.cache_clear()
