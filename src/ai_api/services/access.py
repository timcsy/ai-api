"""Which models a key can use right now (spec 061) — the only place that decides.

An ordinary key belongs to a person and reaches every model open to everyone or
granted to them. A key
made only of service allocations keeps its fixed list, because those are exempt
from personal limits. Allocations live on as the hidden per-person-per-model
record (status, per-model limits): the first use of an open model creates one, so
the previous version of the program can still be rolled back to.
"""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from ulid import ULID

from ai_api.models import (
    Allocation,
    AllocationOrigin,
    AllocationStatus,
    Credential,
    CredentialAllocation,
    Member,
    ModelCatalog,
    SelfServiceReclaimLock,
)
from ai_api.services import pricing
from ai_api.services.model_access import ModelAccessService, open_to_org

_BLOCKED = (AllocationStatus.paused, AllocationStatus.quarantined)


def _by_name(name: str, slugs: Iterable[str]) -> str | None:
    """Exact slug, or the only slug whose part after the provider is `name`."""
    pool = set(slugs)
    if name in pool or "/" in name:
        return name if name in pool else None
    matches = [s for s in pool if s.split("/", 1)[-1] == name]
    return matches[0] if len(matches) == 1 else None


@dataclass
class _Scope:
    linked: dict[str, Allocation]  # this key's own entries, by model
    owned: list[Allocation]  # the person's non-service entries, newest first
    open: dict[str, ModelCatalog]  # models open to the person
    fixed: bool  # a service key
    locks: frozenset[str] = frozenset()  # taken away and not yet unlocked by an admin

    def slugs(self) -> set[str]:
        granted = (AllocationStatus.active, *_BLOCKED)
        return {
            *self.linked,
            *self.open,
            *(a.resource_model for a in self.owned if a.status in granted),
        }

    def entry(self, slug: str) -> Allocation | None:
        """What governs this person's use of `slug`; None → never used."""
        mine = self.linked.get(slug)
        if self.fixed or (mine is not None and mine.is_service_allocation):
            return mine
        rows = [a for a in self.owned if a.resource_model == slug]
        rows.sort(key=lambda a: mine is None or a.id != mine.id)  # this key's own first
        for a in rows:
            if a.status in _BLOCKED:
                return a
        active = [a for a in rows if a.status == AllocationStatus.active]
        revoked = [
            a
            for a in rows
            if a.status == AllocationStatus.revoked
            # Unlocking a self-service entry means "may use it again".
            and (a.origin != AllocationOrigin.self_service or slug in self.locks)
        ]
        # The latest decision wins: taking the model away also covers any duplicate
        # entry granted before that, and granting it again afterwards restores it.
        granted = max((pricing._aware(a.created_at) for a in active), default=None)
        for a in revoked:
            if granted is None or (a.revoked_at and pricing._aware(a.revoked_at) > granted):
                return a
        return active[0] if active else None

    def find(self, name: str) -> str | None:
        # The key's own models first: a new open model must not make a bare name
        # that worked yesterday ambiguous.
        return _by_name(name, self.linked) or (
            None if self.fixed else _by_name(name, self.slugs())
        )

    def usable(self) -> list[str]:
        out = []
        for slug in self.slugs():
            entry = self.entry(slug)
            if entry is None or entry.status == AllocationStatus.active:
                out.append(slug)
        return sorted(out)


class AccessService:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def _scope(self, credential: Credential) -> _Scope:
        linked = {
            a.resource_model: a
            for a in (
                await self._s.execute(
                    select(Allocation)
                    .join(CredentialAllocation, CredentialAllocation.allocation_id == Allocation.id)
                    .where(CredentialAllocation.credential_id == credential.id)
                )
            ).scalars()
        }
        if linked and all(a.is_service_allocation for a in linked.values()):
            member = await self._s.get(Member, credential.member_id)
            closed = await ModelAccessService(self._s).closed_to(member.org_id) if member else set()
            return _Scope({m: a for m, a in linked.items() if m not in closed}, [], {}, fixed=True)
        return await self._person_scope(credential.member_id, linked)

    async def _person_scope(self, member_id: str, linked: dict[str, Allocation]) -> _Scope:
        owned = await self._s.execute(
            select(Allocation)
            .where(
                Allocation.member_id == member_id,
                Allocation.is_service_allocation.is_(False),
            )
            .order_by(Allocation.created_at.desc())
        )
        catalog = list(
            await self._s.scalars(
                select(ModelCatalog).where(
                    or_(
                        and_(ModelCatalog.status == "active", ModelCatalog.self_service_enabled.is_(True)),
                        ModelCatalog.org_ids.is_not(None),
                    )
                )
            )
        )
        member = await self._s.get(Member, member_id)
        # Kept to other organisations: gone even for someone granted it earlier.
        closed = {m.slug for m in catalog if member is not None and not open_to_org(m, member.org_id)}
        models = (
            await ModelAccessService(self._s).visible_to_member(
                member, [m for m in catalog if m.status == "active" and m.self_service_enabled]
            )
            if member is not None
            else []
        )
        locks = await self._s.execute(
            select(SelfServiceReclaimLock.model_slug).where(
                SelfServiceReclaimLock.member_id == member_id
            )
        )
        return _Scope(
            {m: a for m, a in linked.items() if m not in closed},
            [a for a in owned.scalars() if a.resource_model not in closed],
            {m.slug: m for m in models},
            fixed=False,
            locks=frozenset(locks.scalars()),
        )

    async def models_for(self, member_id: str) -> dict[str, Allocation | None]:
        """Every model this person can use → their record of it (None: not used yet)."""
        scope = await self._person_scope(member_id, {})
        return {slug: scope.entry(slug) for slug in scope.usable()}

    async def usable_models(self, credential: Credential) -> Sequence[str]:
        return (await self._scope(credential)).usable()

    async def find(self, credential: Credential, name: str) -> str | None:
        """The usable model `name` stands for, or None."""
        scope = await self._scope(credential)
        slug = scope.find(name)
        return slug if slug in scope.usable() else None

    async def resolve(self, credential: Credential, name: str) -> Allocation | None:
        """The entry a call to `name` is recorded and limited under; None → not open.

        The entry may be paused, quarantined or revoked: the caller says which.
        """
        scope = await self._scope(credential)
        slug = scope.find(name)
        if slug is None:
            return None
        entry = scope.entry(slug)
        if entry is not None and (slug in scope.linked or entry.status != AllocationStatus.active):
            return entry
        # First use by this person, or by this key. One at a time per person, and
        # committed here: streamed calls are recorded over another connection.
        await self._s.execute(
            select(Member.id).where(Member.id == credential.member_id).with_for_update()
        )
        scope = await self._scope(credential)
        entry = scope.entry(slug)
        if entry is None:
            entry = await self._first_use(credential.member_id, scope.open[slug]) if slug in scope.open else None
        if entry is not None and slug not in scope.linked:
            self._s.add(
                CredentialAllocation(
                    credential_id=credential.id, allocation_id=entry.id, resource_model=slug
                )
            )
        await self._s.commit()
        return entry

    async def resolve_for_member(self, member_id: str, slug: str) -> Allocation | None:
        """Like `resolve`, for a call the platform makes for someone, without a key."""
        await self._s.execute(select(Member.id).where(Member.id == member_id).with_for_update())
        scope = await self._person_scope(member_id, {})
        entry = scope.entry(slug)
        if entry is None and slug in scope.open:
            entry = await self._first_use(member_id, scope.open[slug])
        await self._s.commit()
        return entry

    async def _first_use(self, member_id: str, model: ModelCatalog) -> Allocation:
        member = await self._s.get_one(Member, member_id)
        entry = Allocation(
            id=str(ULID()),
            member_id=member.id,
            subject_snapshot=member.email,
            resource_model=model.slug,
            status=AllocationStatus.active,
            created_at=datetime.now(UTC),
            created_by="first-use",
            # A temporary account is limited by its groups' money, and must not take a
            # part of the monthly token pool: no quota, and left out of rebalancing.
            quota_tokens_per_month=None if member.is_temporary else model.self_service_default_quota,
            origin=AllocationOrigin.self_service,
            is_service_allocation=False,
            quota_locked=member.is_temporary,
        )
        self._s.add(entry)
        await self._s.flush()
        return entry
