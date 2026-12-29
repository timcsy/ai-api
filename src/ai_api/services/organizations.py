"""Organisations: who is in them, who runs them, whether they are on (spec 064)."""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from ulid import ULID

from ai_api.auth.audit import record as audit_record
from ai_api.models import DEFAULT_ORG_ID, ActorType, AuditEventType, Organization
from ai_api.services import people


class OrgError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


async def is_disabled(session: AsyncSession, org_id: str) -> bool:
    org = await session.get(Organization, org_id)
    return org is not None and org.disabled_at is not None


async def find(session: AsyncSession, org_id: str) -> Organization | None:
    return await session.get(Organization, org_id)


async def name_if_several(session: AsyncSession, org_id: str) -> str | None:
    """With a single organisation nobody needs to hear that there is such a thing."""
    names = dict((await session.execute(select(Organization.id, Organization.name))).tuples().all())
    return names.get(org_id) if len(names) > 1 else None


class OrganizationService:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def get(self, org_id: str) -> Organization:
        org = await self._s.get(Organization, org_id)
        if org is None:
            raise LookupError("organization not found")
        return org

    async def every(self) -> list[Organization]:
        rows = list(await self._s.scalars(select(Organization).order_by(Organization.name)))
        return sorted(rows, key=lambda o: o.id != DEFAULT_ORG_ID)

    async def create(self, name: str, *, by: str | None) -> Organization:
        org = Organization(id=str(ULID()), name=await self._free(name, None), created_at=datetime.now(UTC))
        self._s.add(org)
        await self._s.flush()
        await self._audit(AuditEventType.org_created, org.id, by, {"name": org.name})
        return org

    async def update(
        self,
        org_id: str,
        *,
        name: str | None = None,
        disabled: bool | None = None,
        limits: dict[str, Any] | None = None,
        by: str | None,
    ) -> Organization:
        """`limits`: any of limit_usd, when_used_up, member_quota_usd; None there clears."""
        org = await self.get(org_id)
        changed: dict[str, Any] = {}
        if name is not None:
            org.name = changed["name"] = await self._free(name, org_id)
        if disabled is not None and disabled != (org.disabled_at is not None):
            if disabled and org_id == DEFAULT_ORG_ID:
                raise OrgError("default_org", "the default organization cannot be switched off")
            org.disabled_at = datetime.now(UTC) if disabled else None
            changed["disabled"] = disabled
            await people.set_org_disabled(self._s, org_id, disabled)
        for field, value in (limits or {}).items():
            if getattr(org, field) != value:
                setattr(org, field, value)
                changed[field] = None if value is None else str(value)
        if org.limit_usd is None and org.member_quota_usd is not None:
            if "member_quota_usd" in changed:
                raise OrgError("no_limit", "a monthly quota needs a limit first")
            org.member_quota_usd = None
        await self._s.flush()
        if changed:
            await self._audit(AuditEventType.org_updated, org_id, by, changed)
        return org

    async def add_admin(self, org_id: str, member_id: str, *, by: str | None) -> None:
        member = await self._insider(org_id, member_id)
        if member.is_temporary:
            raise OrgError("temporary_account", "a temporary account cannot run an organization")
        if not member.is_org_admin:
            member.is_org_admin = True
            await self._s.flush()
            await self._audit(AuditEventType.org_admin_added, org_id, by, {"member_id": member_id})

    async def remove_admin(self, org_id: str, member_id: str, *, by: str | None) -> None:
        member = await self._insider(org_id, member_id)
        if member.is_org_admin:
            member.is_org_admin = False
            await self._s.flush()
            await self._audit(AuditEventType.org_admin_removed, org_id, by, {"member_id": member_id})

    async def _insider(self, org_id: str, member_id: str) -> Any:
        await self.get(org_id)
        member = (await people.by_ids(self._s, [member_id])).get(member_id)
        if member is None or member.org_id != org_id:
            raise LookupError("member not found")
        return member

    async def _free(self, name: str, org_id: str | None) -> str:
        name = " ".join(name.split())
        if not 1 <= len(name) <= 64:
            raise OrgError("invalid_name", "a name has 1 to 64 characters")
        same = select(Organization.id).where(func.lower(Organization.name) == name.lower())
        if await self._s.scalar(same) not in (None, org_id):
            raise OrgError("name_taken", "another organization already has this name")
        return name

    async def _audit(
        self, event: AuditEventType, org_id: str, by: str | None, details: dict[str, Any]
    ) -> None:
        await audit_record(
            self._s,
            event_type=event,
            actor_type=ActorType.admin,
            actor_id=by,
            target_type="organization",
            target_id=org_id,
            org_id=org_id,
            details=details,
        )
