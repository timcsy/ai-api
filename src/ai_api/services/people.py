"""Looking people up, for the other modules (identity owns the table)."""
from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai_api.models import Member, MemberStatus


async def by_ids(session: AsyncSession, ids: Iterable[str]) -> dict[str, Member]:
    rows = await session.scalars(select(Member).where(Member.id.in_(list(ids))))
    return {m.id: m for m in rows}


async def active(session: AsyncSession) -> list[Member]:
    rows = await session.scalars(
        select(Member).where(Member.status == MemberStatus.active).order_by(Member.email)
    )
    return list(rows)
