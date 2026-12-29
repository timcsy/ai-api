"""Alembic env.py — async migration runner reading DATABASE_URL from settings."""
from __future__ import annotations

import asyncio
import logging
import time
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import async_engine_from_config

from ai_api import models  # noqa: F401  -- import models so they register on Base.metadata
from ai_api.config import get_settings
from ai_api.db import Base
from alembic import context

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

settings = get_settings()
config.set_main_option("sqlalchemy.url", settings.database_url)

target_metadata = Base.metadata
logger = logging.getLogger("alembic.runtime.migration")

# No code uses these any more. Kept until the maintainer says to drop them (2026-12-29).
RETIRED_TABLES = {
    "member_tags",
    "tag_rules",
    "pool_config",
    "rebalance_log",
    "source_restrictions",
    "self_service_reclaim_locks",
    "anomaly_config",
}


def include_name(name: str | None, type_: str, _parents: object) -> bool:
    return not (type_ == "table" and name in RETIRED_TABLES)


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


# A schema change that waits for a lock makes every later query on that table wait
# too. So give up quickly, let them through, and try again; nothing is half done,
# because the whole upgrade is one transaction.
LOCK_SECONDS = 3
PAUSE_SECONDS = 5
TRIES = 45  # six minutes; the deployment gives up at eight


def do_run_migrations(connection: Connection) -> None:
    for left in reversed(range(TRIES)):
        try:
            return _migrate_once(connection)
        except DBAPIError as exc:
            if getattr(exc.orig, "sqlstate", None) != "55P03" or not left:  # lock_not_available
                raise
            connection.rollback()
            logger.warning("tables are busy; trying again in %s s", PAUSE_SECONDS)
            time.sleep(PAUSE_SECONDS)


def _migrate_once(connection: Connection) -> None:
    if connection.dialect.name == "postgresql":
        connection.exec_driver_sql(f"SET lock_timeout = '{LOCK_SECONDS}s'")
        connection.commit()
    context.configure(
        connection=connection, target_metadata=target_metadata, include_name=include_name
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
