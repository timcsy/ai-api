"""Daily housekeeping for keys and call ownership (spec 061)."""
from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import and_, case, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ai_api.auth import audit
from ai_api.models import (
    ActorType,
    Allocation,
    AuditEventType,
    CallRecord,
    Credential,
    CredentialAllocation,
    Member,
)
from ai_api.services.credentials import IDLE_AFTER, OWN_DEVICE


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


async def idle_keys(db: AsyncSession) -> Sequence[Credential]:
    """Forgotten keys to switch off. Never program or service keys: a script that runs
    once a term would stop without anyone knowing why.

    Sign-ins unused for 90 days, plus keys from before kinds existed that were
    never used at all in 90 days.
    """
    cutoff = datetime.now(UTC) - IDLE_AFTER
    service = (
        select(CredentialAllocation.credential_id)
        .join(Allocation, Allocation.id == CredentialAllocation.allocation_id)
        .where(Allocation.is_service_allocation)
    )
    rows = await db.execute(
        select(Credential)
        .where(
            Credential.revoked_at.is_(None),
            Credential.disabled_at.is_(None),
            Credential.id.not_in(service),
            or_(
                and_(
                    Credential.kind == OWN_DEVICE,
                    func.coalesce(Credential.last_used_at, Credential.created_at) < cutoff,
                ),
                and_(
                    Credential.kind.is_(None),
                    Credential.last_used_at.is_(None),
                    Credential.created_at < cutoff,
                ),
            ),
        )
        .order_by(Credential.created_at)
    )
    return list(rows.scalars())


async def disable_idle_keys(db: AsyncSession) -> int:
    keys = await idle_keys(db)
    now = datetime.now(UTC)
    for key in keys:
        key.disabled_at = now
        await audit.record(
            db,
            event_type=AuditEventType.credential_disabled_idle,
            actor_type=ActorType.system,
            target_type="credential",
            target_id=key.id,
            details={"member_id": key.member_id},
        )
    await db.commit()
    return len(keys)
