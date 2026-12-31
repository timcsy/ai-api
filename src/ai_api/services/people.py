"""Looking people up, for the other modules (identity owns the table)."""
from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ai_api.models import Credential, Member


async def by_ids(session: AsyncSession, ids: Iterable[str]) -> dict[str, Member]:
    rows = await session.scalars(select(Member).where(Member.id.in_(list(ids))))
    return {m.id: m for m in rows}


async def labels(session: AsyncSession, ids: Iterable[str | None]) -> dict[str, dict[str, str | None]]:
    """How admin pages name people: always both, so any page can be matched with another."""
    found = await by_ids(session, {i for i in ids if i})
    return {i: {"email": m.email, "display_name": m.display_name} for i, m in found.items()}


async def active(session: AsyncSession, org_id: str | None = None) -> list[Member]:
    stmt = select(Member).where(Member.usable_now()).order_by(Member.email)
    if org_id is not None:
        stmt = stmt.where(Member.org_id == org_id)
    return list(await session.scalars(stmt))


async def org_of(session: AsyncSession, member_id: str) -> str | None:
    org_id: str | None = await session.scalar(select(Member.org_id).where(Member.id == member_id))
    return org_id


async def count_by_org(session: AsyncSession) -> dict[str, int]:
    rows = await session.execute(select(Member.org_id, func.count(Member.id)).group_by(Member.org_id))
    return dict(rows.tuples().all())


async def ids_in(session: AsyncSession, org_ids: Iterable[str]) -> set[str]:
    return set(await session.scalars(select(Member.id).where(Member.org_id.in_(list(org_ids)))))


async def org_admins(session: AsyncSession) -> list[Member]:
    rows = await session.scalars(
        select(Member).where(Member.is_org_admin.is_(True)).order_by(Member.email)
    )
    return list(rows)


async def set_org_disabled(session: AsyncSession, org_id: str, disabled: bool) -> None:
    await session.execute(
        update(Member).where(Member.org_id == org_id).values(org_disabled=disabled)
    )


async def is_platform_admin(
    session: AsyncSession, *, member_id: str | None = None, credential_id: str | None = None
) -> bool:
    """The person, or the owner of the key."""
    if credential_id is not None:
        member_id = await session.scalar(
            select(Credential.member_id).where(Credential.id == credential_id)
        )
    member = await session.get(Member, member_id) if member_id else None
    return member is not None and member.is_admin
