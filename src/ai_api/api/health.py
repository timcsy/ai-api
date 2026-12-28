"""Health check endpoints."""
from __future__ import annotations

from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import inspect, text

from ai_api.db import get_engine

router = APIRouter()

_schema_ok = False


@router.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


async def _schema_is_behind() -> bool:
    """True when the database still needs a migration this code ships with.

    An unknown version means a newer schema (the code was rolled back): fine,
    because migrations only add. No version table means a development database.
    """
    async with get_engine().connect() as conn:
        if not await conn.run_sync(lambda c: inspect(c).has_table("alembic_version")):
            return False
        current = await conn.scalar(text("SELECT version_num FROM alembic_version"))
    scripts = ScriptDirectory.from_config(Config("alembic.ini"))
    known = {r.revision for r in scripts.walk_revisions()}
    return current in known and current != scripts.get_current_head()


@router.get("/readyz", include_in_schema=False)
async def readyz() -> JSONResponse:
    """Readiness: hold traffic until the schema is migrated. Checked until it passes
    once, so a later database hiccup does not take every pod out of service."""
    global _schema_ok
    if not _schema_ok:
        if await _schema_is_behind():
            return JSONResponse({"status": "database migration pending"}, status_code=503)
        _schema_ok = True
    return JSONResponse({"status": "ok"})
