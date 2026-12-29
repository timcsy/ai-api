"""Which organisation an account belongs to: rules for new ones, moves for the rest
(spec 064 R6). A rule only acts when an account is made; an existing account is
moved by a platform admin or not at all. Neither ever makes anyone an admin."""
from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from ulid import ULID

from ai_api.auth.audit import record as audit_record
from ai_api.models import DEFAULT_ORG_ID, ActorType, AuditEventType, OrgRule
from ai_api.org_scope import current_org
from ai_api.services import organizations, people
from ai_api.services.access import AccessService
from ai_api.services.groups import GroupService
from ai_api.services.join_rules import JoinRuleService, matches
from ai_api.services.organizations import OrganizationService, OrgError

logger = logging.getLogger(__name__)


def first_match(rules: Sequence[OrgRule], member: Any) -> OrgRule | None:
    return next((r for r in rules if matches(r.conditions, member)), None)


async def place(db: AsyncSession, member: Any) -> None:
    """Give a new account its organisation, before it is saved. Never stops a sign-in."""
    org_id = current_org()  # made by an organisation's admin, or for one
    if org_id is None:
        try:
            async with db.begin_nested():
                rule = first_match(await OrgRuleService(db).every(), member)
                org_id = rule.org_id if rule else None
        except Exception:
            logger.exception("organisation rules failed; using the default one")
    member.org_id = org_id or DEFAULT_ORG_ID
    member.org_disabled = await organizations.is_disabled(db, member.org_id)


class OrgRuleService:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def every(self) -> list[OrgRule]:
        """In the order they are tried."""
        return list(await self._s.scalars(select(OrgRule).order_by(OrgRule.position, OrgRule.id)))

    async def get(self, rule_id: str) -> OrgRule:
        rule = await self._s.get(OrgRule, rule_id)
        if rule is None:
            raise LookupError("rule not found")
        return rule

    async def add(self, org_id: str, conditions: dict[str, Any], *, by: str | None) -> OrgRule:
        if not conditions.get("email_domain") and not conditions.get("email_suffix"):
            # Anything else is chosen by whoever signs up, so it would prove nothing.
            raise OrgError("email_needed", "a rule needs an email domain or ending")
        if conditions.get("email_suffix", "@")[0] not in "@.":
            raise OrgError("open_ending", "an ending starts with '@' or '.', or it also fits other domains")
        await OrganizationService(self._s).get(org_id)
        now = datetime.now(UTC)
        last = max((r.position for r in await self.every()), default=0)
        rule = OrgRule(
            id=str(ULID()), org_id=org_id, conditions=conditions, position=last + 1,
            created_at=now, created_by=by or "bootstrap-admin",
        )
        self._s.add(rule)
        await self._s.flush()
        await self._audit(rule, by, "added", {"conditions": conditions})
        return rule

    async def delete(self, rule_id: str, *, by: str | None) -> None:
        rule = await self.get(rule_id)
        await self._s.delete(rule)
        await self._s.flush()
        await self._audit(rule, by, "deleted", {})

    async def reorder(self, ids: Sequence[str], *, by: str | None) -> None:
        rules = {r.id: r for r in await self.every()}
        if sorted(ids) != sorted(rules):
            raise OrgError("not_all_rules", "give every rule once")
        for position, rule_id in enumerate(ids, 1):
            rules[rule_id].position = position
        await self._s.flush()
        for rule_id in ids[:1]:
            await self._audit(rules[rule_id], by, "reordered", {"order": list(ids)})

    async def suggestions(self) -> list[dict[str, Any]]:
        """People the rules would put elsewhere. Nobody is moved by this."""
        rules = await self.every()
        if not rules:
            return []
        out = []
        for m in await people.active(self._s):
            rule = None if m.is_temporary else first_match(rules, m)
            if rule is not None and rule.org_id != m.org_id:
                out.append(
                    {
                        "member_id": m.id,
                        "email": m.email,
                        "display_name": m.display_name,
                        "from_org_id": m.org_id,
                        "to_org_id": rule.org_id,
                    }
                )
        return out

    async def _audit(self, rule: OrgRule, by: str | None, action: str, details: dict[str, Any]) -> None:
        await audit_record(
            self._s,
            event_type=AuditEventType.org_rule_changed,
            actor_type=ActorType.admin,
            actor_id=by,
            target_type="org_rule",
            target_id=rule.id,
            details={"action": action, "to_org_id": rule.org_id, **details},
        )


class MoveService:
    """Puts one person into another organisation. What they used before stays where it was."""

    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def _check(self, member_id: str, org_id: str) -> Any:
        await OrganizationService(self._s).get(org_id)
        member = (await people.by_ids(self._s, [member_id])).get(member_id)
        if member is None:
            raise LookupError("member not found")
        if member.is_temporary:
            raise OrgError("temporary_account", "a temporary account belongs to its group")
        if member.org_id == org_id:
            raise OrgError("same_org", "already in this organization")
        return member

    async def _do(self, member: Any, org_id: str) -> None:
        await GroupService(self._s).forget_member(member.id)
        member.org_id, member.is_org_admin = org_id, False
        member.org_disabled = await organizations.is_disabled(self._s, org_id)
        await self._s.flush()
        await JoinRuleService(self._s).on_sign_in(member)  # its new organisation's groups

    async def preview(self, member_id: str, org_id: str) -> dict[str, Any]:
        """Really does it, looks, and undoes it, so this cannot differ from the move."""
        member = await self._check(member_id, org_id)
        access, groups = AccessService(self._s), GroupService(self._s)
        was_admin = member.is_org_admin
        before = set(await access.models_for(member_id))
        leaves = sorted(g.name for g, _ in await groups.details_of(member_id))
        trial = await self._s.begin_nested()
        try:
            await self._do(member, org_id)
            after = set(await access.models_for(member_id))
            joins = sorted(g.name for g, _ in await groups.details_of(member_id))
        finally:
            await trial.rollback()
            await self._s.refresh(member)
        return {
            "leaves_groups": leaves,
            "joins_groups": joins,
            "gains_models": sorted(after - before),
            "loses_models": sorted(before - after),
            "stops_running_organization": was_admin,
        }

    async def move(self, member_id: str, org_id: str, *, by: str | None) -> None:
        member = await self._check(member_id, org_id)
        old = member.org_id
        await self._do(member, org_id)
        # One row for each side; neither says which the other one is.
        for side, direction in ((old, "left"), (org_id, "joined")):
            await audit_record(
                self._s,
                event_type=AuditEventType.member_moved,
                actor_type=ActorType.admin,
                actor_id=by,
                target_type="member",
                target_id=member_id,
                org_id=side,
                details={"direction": direction},
            )
