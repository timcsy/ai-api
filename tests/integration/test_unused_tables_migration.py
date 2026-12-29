# ruff: noqa: S608 — SQL built from constants in this file
"""Migration 0038 renames unused tables: rows stay, members can still be deleted, and it undoes."""
from __future__ import annotations

import asyncio
from typing import Any

from sqlalchemy.ext.asyncio import create_async_engine

from alembic import command
from tests.integration.test_device_migration import _alembic_config

NOW = "'2026-01-01'"


def _sql(url: str, *steps: str) -> list[Any]:
    async def run() -> list[Any]:
        engine = create_async_engine(url)
        rows: list[Any] = []
        async with engine.begin() as conn:
            for q in steps:
                r = await conn.exec_driver_sql(q)
                rows = [tuple(x) for x in r] if r.returns_rows else []
        await engine.dispose()
        return rows

    return asyncio.run(run())


def test_rename_keeps_rows_and_undoes(postgres_url: str) -> None:
    wipe = ("DROP SCHEMA public CASCADE", "CREATE SCHEMA public")
    cfg = _alembic_config(postgres_url)
    tables = "SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename LIKE 'unused%%'"
    try:
        _sql(postgres_url, *wipe)
        command.upgrade(cfg, "0037_org_rules")
        _sql(
            postgres_url,
            "INSERT INTO members (id, email, display_name, provider, status, is_admin, created_at, created_by, org_id) "
            f"SELECT 'm', 'm@x.com', 'm', 'local_password', 'active', false, {NOW}, 'x', id FROM organizations LIMIT 1",
            f"INSERT INTO member_tags (member_id, tag, added_by, added_at) VALUES ('m', 't', 'x', {NOW})",
        )
        command.upgrade(cfg, "0038_mark_unused_tables")
        assert len(_sql(postgres_url, tables)) == 7
        assert _sql(postgres_url, "SELECT member_id, tag FROM unused_member_tags") == [("m", "t")]
        command.downgrade(cfg, "0037_org_rules")
        assert _sql(postgres_url, tables) == []
        assert _sql(postgres_url, "SELECT member_id, tag FROM member_tags") == [("m", "t")]
        command.upgrade(cfg, "0038_mark_unused_tables")
        _sql(postgres_url, "DELETE FROM members WHERE id = 'm'")
        assert _sql(postgres_url, "SELECT * FROM unused_member_tags") == []  # still follows its member
    finally:
        _sql(postgres_url, *wipe)
