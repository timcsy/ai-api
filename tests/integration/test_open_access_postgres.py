"""Spec 061 on real Postgres: the migration keeps history intact, the previous
version can still write, and simultaneous first uses create one entry."""
# ruff: noqa: S608 — fixed test values, no user input
from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from httpx import AsyncClient
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import create_async_engine
from ulid import ULID

from ai_api.config import get_settings
from ai_api.db import get_sessionmaker
from ai_api.models import Allocation, Credential, CredentialAllocation, ModelCatalog
from ai_api.services.access import AccessService
from ai_api.services.allocations import AllocationService
from ai_api.services.key_upkeep import fill_call_owners
from tests.integration.test_device_migration import _alembic_config


def test_migration_0030_fills_owners_and_accepts_old_writes(postgres_url: str) -> None:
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

    def member(i: str) -> str:
        return (
            "INSERT INTO members (id, email, provider, display_name, status, created_at, created_by, is_admin)"
            f" VALUES ('{i}', '{i}@x', 'external', 'x', 'active', now(), 't', false)"
        )

    def call(i: str, alloc: str) -> str:
        return (
            "INSERT INTO call_records (id, request_id, allocation_id, model, started_at, finished_at,"
            f" status_code, outcome, total_tokens, cost_usd) VALUES ('{i}', 'r', {alloc}, 'm', now(), now(),"
            " 200, 'success', 7, 0.5)"
        )

    totals = "SELECT count(*), sum(total_tokens), sum(cost_usd) FROM call_records"
    wipe = ("DROP SCHEMA public CASCADE", "CREATE SCHEMA public")
    cfg = _alembic_config(postgres_url)
    try:
        asyncio.run(run(*wipe))
        command.upgrade(cfg, "0029_budget_enforcement")
        asyncio.run(
            run(
                member("m1"),
                "INSERT INTO allocations (id, member_id, subject_snapshot, resource_model, status, created_at,"
                " created_by, is_service_allocation, quota_locked, origin)"
                " VALUES ('a1', 'm1', 'x', 'm', 'active', now(), 't', true, false, 'admin')",
                call("c1", "'a1'"),
                call("c2", "NULL"),
            )
        )
        before = asyncio.run(run(totals))
        command.upgrade(cfg, "0030_open_access")
        assert asyncio.run(run(totals)) == before
        owners = "SELECT id, org_id, member_id, credential_id, allowance_source FROM call_records ORDER BY id"
        assert asyncio.run(run(owners)) == [
            ("c1", "default", "m1", None, "service"),
            ("c2", None, None, None, None),
        ]
        # The previous version, still running, knows nothing of the new columns.
        asyncio.run(run(member("m2"), call("c3", "'a1'")))
        assert asyncio.run(run("SELECT org_id FROM members WHERE id = 'm2'")) == [("default",)]
        assert asyncio.run(run(owners))[2] == ("c3", None, None, None, None)
        command.downgrade(cfg, "0029_budget_enforcement")
        assert asyncio.run(run("SELECT count(*) FROM call_records")) == [(3,)]
    finally:
        asyncio.run(run(*wipe))
        get_settings.cache_clear()


async def test_fill_call_owners(app_client: AsyncClient, make_member) -> None:  # type: ignore[no-untyped-def]
    member_id = await make_member("old@x.com")
    async with get_sessionmaker()() as s:
        alloc = (await AllocationService(s).create(member_id=member_id, resource_model="m")).allocation
        now = datetime.now(UTC)
        await s.execute(
            text(
                "INSERT INTO call_records (id, request_id, allocation_id, started_at, finished_at, status_code, outcome)"
                " VALUES ('c1', 'r', :a, :n, :n, 200, 'success')"
            ),
            {"a": alloc.id, "n": now},
        )
        await s.commit()
        assert await fill_call_owners(s) == 1
        assert await fill_call_owners(s) == 0
        row = (await s.execute(text("SELECT org_id, member_id, allowance_source FROM call_records"))).one()
    assert tuple(row) == ("default", member_id, "personal")


async def test_simultaneous_first_use_creates_one_entry(
    app_client: AsyncClient, make_member, make_provider_credential  # type: ignore[no-untyped-def]
) -> None:
    await make_provider_credential(provider="azure")
    member_id = await make_member("race@x.com")
    now = datetime.now(UTC)
    async with get_sessionmaker()() as s:
        s.add(
            ModelCatalog(
                slug="azure/new", provider="azure", display_name="n", family="f", description="d",
                modality_input=["text"], modality_output=["text"], capabilities=[], tags=[],
                context_window=1, cost_tier="low", recommended_for="x", example_request={},
                official_doc_url="https://x", status="active", created_at=now, updated_at=now,
                default_access="open", allowed_tags=[], denied_tags=[], self_service_enabled=True,
            )
        )
        keys = [
            Credential(
                id=str(ULID()), member_id=member_id, name="k", token_fingerprint=str(i) * 64,
                token_prefix="p", created_at=now,
            )
            for i in range(2)
        ]
        s.add_all(keys)
        await s.commit()

    async def use(key: Credential) -> str:
        async with get_sessionmaker()() as s:
            entry = await AccessService(s).resolve(key, "new")
            assert entry is not None
            return entry.id

    ids = await asyncio.gather(*(use(keys[i % 2]) for i in range(8)))
    assert len(set(ids)) == 1
    async with get_sessionmaker()() as s:
        assert await s.scalar(select(func.count()).select_from(Allocation)) == 1
        assert await s.scalar(select(func.count()).select_from(CredentialAllocation)) == 2
