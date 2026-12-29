"""Everything read or written inside `only_org` stays in that organisation (spec 064)."""
from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import delete, exists, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from ai_api.db import Base
from ai_api.models import (
    Allocation,
    AllocationStatus,
    BudgetConfig,
    CallOutcome,
    CallRecord,
    Group,
    GroupMember,
    JoinCode,
    Member,
    MemberProvider,
    MemberStatus,
    ModelCatalog,
    Organization,
)
from ai_api.org_scope import OrgScopeError, how_owned, only_org, whole_platform

NOW = datetime.now(UTC)


def _member(i: str, org: str) -> Member:
    return Member(id=i, email=f"{i}@x", provider=MemberProvider.local_password, display_name=i,
                  status=MemberStatus.active, created_at=NOW, created_by="t", org_id=org)


@pytest.fixture(params=["sqlite", "postgres"])
async def db(request: pytest.FixtureRequest, tmp_path: Path) -> AsyncIterator[AsyncSession]:
    pg = None
    url = f"sqlite+aiosqlite:///{tmp_path}/o.db"
    if request.param == "postgres":
        from testcontainers.postgres import PostgresContainer

        pg = PostgresContainer("postgres:15-alpine", driver="asyncpg").start()
        url = pg.get_connection_url()
    engine = create_async_engine(url)
    async with engine.begin() as c:
        await c.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as s:
        for org in ("aa", "bb"):
            s.add_all([Organization(id=org, name=org, created_at=NOW), _member(f"m-{org}", org),
                       Group(id=f"g-{org}", org_id=org, name="同名", created_at=NOW, created_by="t")])
            await s.flush()
            s.add(Allocation(id=f"al-{org}", member_id=f"m-{org}", subject_snapshot="x", resource_model="z/m",
                             status=AllocationStatus.active, created_at=NOW, created_by="t"))
            await s.flush()
            s.add_all([
                GroupMember(group_id=f"g-{org}", member_id=f"m-{org}", source="manual", added_at=NOW, added_by="t"),
                JoinCode(id=f"j-{org}", group_id=f"g-{org}", code_hash=org, code_enc=b"x", max_uses=1,
                         expires_at=NOW, created_at=NOW, created_by="t"),
                CallRecord(id=f"c-{org}", request_id=org, allocation_id=f"al-{org}", member_id=f"m-{org}",
                           org_id=org, subject=org, model="z/m", outcome=CallOutcome.success, started_at=NOW,
                           finished_at=NOW, status_code=200, cost_usd=Decimal(3)),
            ])
        await s.commit()
        s.expunge_all()
        yield s
    await engine.dispose()
    if pg:
        pg.stop()


async def test_reads_are_limited(db: AsyncSession) -> None:
    with only_org("aa"):
        for cls, key in ((Member, "m-"), (Group, "g-"), (Allocation, "al-"), (JoinCode, "j-"), (CallRecord, "c-"), (Organization, "")):
            assert list(await db.scalars(select(cls.id))) == [f"{key}aa"], cls
            assert await db.scalar(select(func.count()).select_from(cls)) == 1, cls
            assert await db.get(cls, f"{key}bb") is None, cls
        assert await db.scalar(select(func.sum(CallRecord.cost_usd))) == 3
        assert await db.get(GroupMember, ("g-bb", "m-bb")) is None
        joined = select(Member.id, Group.id).join(GroupMember, GroupMember.member_id == Member.id).join(Group)
        assert (await db.execute(joined)).all() == [("m-aa", "g-aa")]
        # inside subqueries too: nothing of the other organisation can be tested for
        inner = select(CallRecord.id).where(CallRecord.id == "c-bb")
        assert not await db.scalar(select(exists(inner)))
        assert (await db.scalars(select(Group.id).where(Group.id.in_(select(GroupMember.group_id))))).all() == ["g-aa"]
        sub = select(Member.id).subquery()
        assert (await db.execute(select(sub))).all() == [("m-aa",)]
    assert await db.scalar(select(func.count()).select_from(Member)) == 2


async def test_bulk_writes_are_limited(db: AsyncSession) -> None:
    with only_org("aa"):
        await db.execute(update(Member).values(display_name="new"))
        await db.execute(delete(CallRecord))
        await db.commit()
    db.expunge_all()
    assert dict((await db.execute(select(Member.id, Member.display_name))).tuples().all()) == {"m-aa": "new", "m-bb": "m-bb"}
    assert list(await db.scalars(select(CallRecord.id))) == ["c-bb"]


async def test_new_rows_belong_to_the_organisation(db: AsyncSession) -> None:
    with only_org("aa"):
        m = _member("m-new", "aa")
        m.org_id = None  # type: ignore[assignment]
        db.add(m)
        await db.flush()
        assert m.org_id == "aa"
        db.add(_member("m-foreign", "bb"))
        with pytest.raises(OrgScopeError):
            await db.flush()
        await db.rollback()
        db.add(GroupMember(group_id="g-bb", member_id="m-aa", source="manual", added_at=NOW, added_by="t"))
        with pytest.raises(OrgScopeError):
            await db.flush()
        await db.rollback()


async def test_an_object_cannot_be_given_away(db: AsyncSession) -> None:
    with only_org("aa"):
        (await db.get_one(Member, "m-aa")).org_id = "bb"
        with pytest.raises(OrgScopeError):
            await db.flush()
        await db.rollback()


async def test_platform_tables_and_raw_queries_are_refused(db: AsyncSession) -> None:
    with only_org("aa"):
        for stmt in (select(BudgetConfig), text("select 1"), select(Member.__table__),
                     select(Member.id).where(exists(select(BudgetConfig.id)))):
            with pytest.raises(OrgScopeError):
                await db.execute(stmt)
        assert list(await db.scalars(select(ModelCatalog))) == []  # everyone may read the catalogue
        with whole_platform():
            assert await db.scalar(select(func.count()).select_from(Member)) == 2
        assert await db.scalar(select(func.count()).select_from(Member)) == 1


def test_every_table_says_whose_it_is() -> None:
    """A new table must be placed here on purpose; until then organisation admins cannot read it."""
    groups: dict[str, set[str]] = {}
    for m in Base.registry.mappers:
        groups.setdefault(how_owned(m) or "platform", set()).add(m.local_table.name)
    assert groups == {
        "org": {"organizations", "members", "groups", "join_rules", "call_records", "auth_audit_log", "org_rules"},
        "member": {"allocations", "budget_topups", "credentials", "device_authorizations", "group_members",
                   "invitation_tokens", "oauth_authorizations", "self_service_reclaim_locks", "sessions",
                   "spending_alerts"},
        "group": {"join_codes"},
        "credential": {"credential_allocations"},
        "shared": {"model_catalog", "price_list"},
        "platform": {"anomaly_config", "auto_register_rules", "budget_config", "budget_days",
                     "email_whitelist", "notification_config", "notification_dedup_bucket",
                     "notification_record", "oauth_config", "oidc_states", "password_attempts", "pool_config",
                     "provider_credentials", "rebalance_log", "source_restrictions", "stored_responses"},
    }
