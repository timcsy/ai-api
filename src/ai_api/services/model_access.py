"""Phase 5: model access policy — two-stage filtering (credential gate ∩ access policy).

Used by:
- catalog list/detail endpoints to filter what each member can see
- proxy router as defensive secondary check before upstream call
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai_api.models import (
    DefaultAccess,
    Member,
    MemberStatus,
    ModelCatalog,
    ProviderCredential,
    ProviderCredentialStatus,
)
from ai_api.services.groups import GroupService


def evaluate_visibility(
    model: Any,
    member_groups: set[str],
    active_providers: set[str],
    names: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Why someone can or cannot use a model: {visible, reason_chain}. Pure; stops
    at the first reason that blocks. `names` turns group ids into names."""
    names = names or {}

    def say(ids: set[str]) -> list[str]:
        return sorted(names.get(i, i) for i in ids)

    chain: list[dict[str, Any]] = []
    has_cred = model.provider in active_providers
    chain.append({"check": "credential_gate", "pass": has_cred, "provider": model.provider})
    if not has_cred:
        return {"visible": False, "reason_chain": chain}

    blocked = set(model.denied_groups or []) & member_groups
    chain.append({"check": "denied_groups", "pass": not blocked, "groups": say(blocked)})
    if blocked:
        return {"visible": False, "reason_chain": chain}

    is_open = model.default_access == DefaultAccess.open
    chain.append({"check": "default_access", "pass": True, "open": is_open})
    if is_open:
        return {"visible": True, "reason_chain": chain}

    allowed = set(model.allowed_groups or [])
    hits = allowed & member_groups
    chain.append({"check": "allowed_groups", "pass": bool(hits), "groups": say(hits or allowed)})
    return {"visible": bool(hits), "reason_chain": chain}


def access_policy_allows(model: Any, member_groups: set[str]) -> bool:
    """A denied group always wins; otherwise open to all, or to the allowed groups."""
    if set(model.denied_groups or []) & member_groups:
        return False
    if model.default_access == DefaultAccess.open:
        return True
    return bool(set(model.allowed_groups or []) & member_groups)


class ModelAccessService:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def get_member_groups(self, member_id: str) -> set[str]:
        return await GroupService(self._s).ids_of(member_id)

    async def get_providers_with_active_credentials(self) -> set[str]:
        stmt = select(ProviderCredential.provider).where(
            ProviderCredential.status == ProviderCredentialStatus.active
        ).distinct()
        return set((await self._s.execute(stmt)).scalars().all())

    async def visible_to_member(
        self, member: Member, models: list[ModelCatalog]
    ) -> list[ModelCatalog]:
        """Filter `models` to those this member can see (credential gate ∩ access policy)."""
        groups = await self.get_member_groups(member.id)
        active_providers = await self.get_providers_with_active_credentials()
        return [
            m
            for m in models
            if m.provider in active_providers and access_policy_allows(m, groups)
        ]

    async def is_accessible(self, member: Member, model: ModelCatalog) -> bool:
        """Proxy-time defensive check for a single model."""
        active = await self.get_providers_with_active_credentials()
        if model.provider not in active:
            return False
        return access_policy_allows(model, await self.get_member_groups(member.id))

    async def explain(self, member: Member, models: list[ModelCatalog]) -> list[dict[str, Any]]:
        groups = GroupService(self._s)
        mine, names = await groups.ids_of(member.id), await groups.names()
        providers = await self.get_providers_with_active_credentials()
        return [evaluate_visibility(m, mine, providers, names) for m in models]

    async def models_using(self, group_id: str) -> list[ModelCatalog]:
        rows = await self._s.scalars(select(ModelCatalog).order_by(ModelCatalog.slug))
        return [
            m for m in rows if group_id in {*(m.allowed_groups or []), *(m.denied_groups or [])}
        ]

    async def effect_of_leaving(self, group_id: str) -> list[dict[str, Any]]:
        """Per person: the models they would gain or lose without this group."""
        models = await self.models_using(group_id)
        if not models:
            return []
        inside = {m: ids for m, ids in (await GroupService(self._s).ids_by_member()).items() if group_id in ids}
        people = await self._s.scalars(
            select(Member)
            .where(Member.id.in_(inside), Member.status == MemberStatus.active)
            .order_by(Member.email)
        )
        out = []
        for p in people:
            now, then = inside[p.id], inside[p.id] - {group_id}
            gains = [m.slug for m in models if not access_policy_allows(m, now) and access_policy_allows(m, then)]
            loses = [m.slug for m in models if access_policy_allows(m, now) and not access_policy_allows(m, then)]
            if gains or loses:
                out.append({
                    "member_id": p.id, "email": p.email, "display_name": p.display_name,
                    "gains": gains, "loses": loses,
                })
        return out

    async def forget_group(self, group_id: str) -> None:
        for m in await self.models_using(group_id):
            m.allowed_groups = [g for g in m.allowed_groups if g != group_id]
            m.denied_groups = [g for g in m.denied_groups if g != group_id]
        await self._s.flush()
