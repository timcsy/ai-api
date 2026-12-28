"""058: migration 0027 adds the role columns, keeps rows, and can be reverted (Postgres)."""
from __future__ import annotations

import asyncio

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from ai_api.config import get_settings
from tests.integration.test_device_migration import _alembic_config


def test_migration_0027_roundtrip(postgres_url: str) -> None:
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

    columns = (
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'model_catalog' "
        "AND column_name IN ('role', 'is_install_default')"
    )
    wipe = ("DROP SCHEMA public CASCADE", "CREATE SCHEMA public")
    cfg = _alembic_config(postgres_url)
    try:
        asyncio.run(run(*wipe))
        command.upgrade(cfg, "0026_model_provider_credential")
        asyncio.run(run(
            "INSERT INTO model_catalog (slug, provider, display_name, family, description, modality_input, "
            "modality_output, capabilities, context_window, cost_tier, recommended_for, tags, example_request, "
            "status, created_at, updated_at, default_access, allowed_tags, denied_tags, self_service_enabled) VALUES "
            "('azure/old', 'azure', 'Old', 'g', '', '[]', '[]', '[]', 1, 'low', '[]', '[]', '{}', 'active', "
            "now(), now(), 'open', '[]', '[]', false)"
        ))
        command.upgrade(cfg, "0027_model_role")
        assert asyncio.run(run("SELECT slug, role, is_install_default FROM model_catalog")) == [("azure/old", None, False)]
        command.downgrade(cfg, "0026_model_provider_credential")
        assert asyncio.run(run(columns)) == []
        assert asyncio.run(run("SELECT slug FROM model_catalog")) == [("azure/old",)]
    finally:
        asyncio.run(run(*wipe))
        get_settings.cache_clear()
