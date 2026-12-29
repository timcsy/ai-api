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
    AuthAuditLog,
    CallRecord,
    Credential,
    CredentialAllocation,
    Member,
)
from ai_api.services import people
from ai_api.services.credentials import IDLE_AFTER, OWN_DEVICE, _aware
from ai_api.services.notifier_email import _public_base_url, send_member_email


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


def _mail(keys: Sequence[Credential], *, off: bool) -> tuple[str, str]:
    site = _public_base_url()
    days = IDLE_AFTER.days
    if off:
        subject = f"你有 {len(keys)} 把太久沒用的金鑰已停用"
        text = (
            f"你在 AI API 平台（{site}）有 {len(keys)} 把金鑰超過 {days} 天沒有使用，為了安全已經停用。"
            "你的帳號和其他金鑰不受影響。\n\n"
            "如果之後要用，在電腦上重新登入就會有新的金鑰。需要恢復舊的，請聯絡管理員。\n\n停用的金鑰：\n"
        )
    else:
        subject = f"你有 {len(keys)} 把金鑰超過 {days} 天沒用"
        text = (
            f"你在 AI API 平台（{site}）有 {len(keys)} 把金鑰超過 {days} 天沒有使用。\n\n"
            f"如果不再需要，請到「開始使用」頁撤回，避免外流後被別人使用：\n{site}/start#keys\n"
            "還要用的話，不必做任何事。\n\n太久沒用的金鑰：\n"
        )
    names = "".join(f"・{k.name}（建立於 {k.created_at:%Y-%m-%d}）\n" for k in keys)
    return f"[AI API] {subject}", f"你好，\n\n{text}{names}\n— AI API Manager\n"


async def _tell(db: AsyncSession, keys: Sequence[Credential], *, off: bool) -> tuple[list[Credential], list[str]]:
    """One mail per owner. Returns the keys told about, and owners it did not reach."""
    of: dict[str, list[Credential]] = {}
    for key in keys:
        of.setdefault(key.member_id, []).append(key)
    owners = await people.by_ids(db, of)
    told: list[Credential] = []
    failed: list[str] = []
    for member_id, theirs in of.items():
        owner = owners[member_id]
        if "@" not in owner.email or not owner.usable:
            continue
        subject, body = _mail(theirs, off=off)
        if await send_member_email(db, to=owner.email, subject=subject, body=body):
            told += theirs
        else:
            failed.append(member_id)
    return told, failed


async def disable_and_tell(db: AsyncSession) -> tuple[int, int, list[str]]:
    """Run by hand (keys off, owners told, owners not reached)."""
    keys = await idle_keys(db)
    await disable_idle_keys(db)
    told, failed = await _tell(db, keys, off=True)
    return len(keys), len({k.member_id for k in told}), failed


async def remind(db: AsyncSession) -> tuple[int, list[str]]:
    """Every day; switches nothing off. A key is mentioned once per idle period."""
    keys = await idle_keys(db)
    rows = await db.execute(
        select(AuthAuditLog.target_id, func.max(AuthAuditLog.created_at))
        .where(AuthAuditLog.event_type == AuditEventType.credential_idle_reminded)
        .group_by(AuthAuditLog.target_id)
    )
    last = dict(rows.tuples().all())
    due = [k for k in keys if k.id not in last or (k.last_used_at and _aware(k.last_used_at) > _aware(last[k.id]))]
    told, failed = await _tell(db, due, off=False)
    for key in told:
        await audit.record(
            db,
            event_type=AuditEventType.credential_idle_reminded,
            actor_type=ActorType.system,
            target_type="credential",
            target_id=key.id,
            details={"member_id": key.member_id},
        )
    await db.commit()
    return len({k.member_id for k in told}), failed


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
