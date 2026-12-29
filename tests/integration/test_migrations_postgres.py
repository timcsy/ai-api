"""Run the full Alembic migration chain against a real Postgres.

The prod deploy runs `alembic upgrade head` on Postgres; our other migration
checks only used SQLite, which masked an ordering bug in 0002 (dropping a column
before its dependent index — Postgres auto-drops the index, SQLite's batch
table-copy didn't). This test reproduces the prod path so such bugs are caught.
"""
from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

ROOT = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.integration


@pytest.fixture
def fresh_pg_url() -> str:
    try:
        from testcontainers.postgres import PostgresContainer
    except Exception as e:  # pragma: no cover
        pytest.skip(f"testcontainers not available: {e}")
    with PostgresContainer("postgres:15-alpine", driver="asyncpg") as pg:
        yield pg.get_connection_url()


def _alembic(url: str, target: str) -> subprocess.Popen[str]:
    env = {
        **os.environ,
        "DATABASE_URL": url,
        "PROVIDER_KEY_ENC_KEY": "wG4iqV3qxGqQfp_8ARDqVU93G8YzxBOFnHTL98_3l9I=",
    }
    return subprocess.Popen(
        [sys.executable, "-m", "alembic", "upgrade", target],
        cwd=ROOT, env=env, stderr=subprocess.PIPE, text=True,
    )


def test_alembic_upgrade_head_on_postgres(fresh_pg_url: str) -> None:
    run = _alembic(fresh_pg_url, "head")
    _, err = run.communicate()
    assert run.returncode == 0, f"alembic upgrade head failed on Postgres:\n{err}"


async def test_a_busy_table_neither_fails_the_upgrade_nor_blocks_others(fresh_pg_url: str) -> None:
    """A long request holds `members` while 0034 wants to change it."""
    first = _alembic(fresh_pg_url, "0033_groups")
    assert first.wait() == 0
    engine = create_async_engine(fresh_pg_url)
    async with engine.connect() as busy, engine.connect() as other:
        await busy.execute(text("select count(*) from members"))
        run = _alembic(fresh_pg_url, "0034_group_allowances")
        slowest = 0.0
        for _ in range(40):  # 8 seconds, past the first refusal
            t = time.monotonic()
            await other.execute(text("select count(*) from members"))
            await other.commit()
            slowest = max(slowest, time.monotonic() - t)
            await asyncio.sleep(0.2)
        assert run.poll() is None  # still trying
        await busy.rollback()
        assert await asyncio.to_thread(run.wait, 30) == 0
        assert slowest < 4
        assert await other.scalar(text("select version_num from alembic_version")) == "0034_group_allowances"
    await engine.dispose()
