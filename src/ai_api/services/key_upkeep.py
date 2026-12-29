"""Daily housekeeping for keys and call ownership (spec 061)."""
from __future__ import annotations

from sqlalchemy import case, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ai_api.models import Allocation, CallRecord, Member


async def fill_call_owners(db: AsyncSession) -> int:
    """Name the owner on calls written by a version that did not record it.

    That happens while a deployment is under way, or after rolling back. The key
    was never stored for those calls, so it stays unknown.
    """
    entry = select(Allocation).where(Allocation.id == CallRecord.allocation_id)
    owner = entry.with_only_columns(Allocation.member_id).scalar_subquery()
    source = entry.with_only_columns(
        case((Allocation.is_service_allocation, "service"), else_="personal")
    ).scalar_subquery()
    org = (
        select(Member.org_id)
        .join(Allocation, Allocation.member_id == Member.id)
        .where(Allocation.id == CallRecord.allocation_id)
        .scalar_subquery()
    )
    result = await db.execute(
        update(CallRecord)
        .where(CallRecord.member_id.is_(None), CallRecord.allocation_id.is_not(None))
        .values(member_id=owner, org_id=org, allowance_source=source)
        .execution_options(synchronize_session=False)
    )
    await db.commit()
    return int(getattr(result, "rowcount", 0))
