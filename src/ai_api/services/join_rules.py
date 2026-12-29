"""Rules that put people into groups at sign-in (spec 063). Fixed conditions, no model calls."""
from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from ulid import ULID

from ai_api.auth.audit import record as audit_record
from ai_api.models import (
    ActorType,
    AuditEventType,
    JoinedBy,
    JoinRule,
    MemberProvider,
)
from ai_api.services import people
from ai_api.services.groups import GroupError, GroupService

logger = logging.getLogger(__name__)

# How much of a name a pattern sees. With the limits below this bounds the work,
# because patterns now run at every sign-in.
NAME_MAX = 64
MAX_REPEATS = 10
MAX_OPEN_REPEATS = 3


class UnsafeRegexError(ValueError):
    """A pattern that does not compile or could take very long to check."""


def guard_regex(pattern: str) -> str:
    """Check a pattern and return it anchored to the whole text."""
    raw = pattern.strip()
    if not raw:
        raise UnsafeRegexError("empty pattern")
    if re.search(r"\)[+*{]", raw):
        raise UnsafeRegexError("a repeated group can take very long to check")
    if re.search(r"\\[1-9]|\(\?P=", raw):
        raise UnsafeRegexError("back-references are not supported")
    if len(re.findall(r"[+*{]", raw)) > MAX_REPEATS:
        raise UnsafeRegexError("too many repeats")
    if len(re.findall(r"[+*]|\{\d*,\d*\}", raw)) > MAX_OPEN_REPEATS:
        raise UnsafeRegexError("too many open-ended repeats")
    try:
        re.compile(raw)
    except re.error as exc:
        raise UnsafeRegexError(f"not a valid pattern: {exc}") from exc
    return raw if raw.startswith("^") and raw.endswith("$") else f"^(?:{raw})$"


class Conditions(BaseModel):
    """All given conditions must hold. The name is the part before '@'."""

    model_config = ConfigDict(extra="forbid")

    everyone: Literal[True] | None = None
    signin: Literal["google", "password"] | None = None
    email_domain: str | None = Field(default=None, min_length=1, max_length=255)
    email_suffix: str | None = Field(default=None, min_length=1, max_length=255)
    name_starts: str | None = Field(default=None, min_length=1, max_length=NAME_MAX)
    name_ends: str | None = Field(default=None, min_length=1, max_length=NAME_MAX)
    name_contains: str | None = Field(default=None, min_length=1, max_length=NAME_MAX)
    name_pattern: str | None = Field(default=None, max_length=256)
    login_pattern: str | None = Field(default=None, max_length=256)

    @field_validator("email_domain")
    @classmethod
    def _domain(cls, v: str | None) -> str | None:
        return v.strip().lower().removeprefix("@") if v else v

    @field_validator("email_suffix", "name_starts", "name_ends", "name_contains")
    @classmethod
    def _text(cls, v: str | None) -> str | None:
        return v.strip().lower() if v else v

    @field_validator("name_pattern", "login_pattern")
    @classmethod
    def _pattern(cls, v: str | None) -> str | None:
        return guard_regex(v) if v is not None else v

    @model_validator(mode="after")
    def _some(self) -> Conditions:
        given = self.model_dump(exclude_none=True)
        if not given or any(v == "" for v in given.values()):
            raise ValueError("give at least one condition")
        if self.everyone and len(given) > 1:
            raise ValueError("'everyone' cannot be combined with other conditions")
        return self


def matches(conditions: dict[str, Any], member: Any) -> bool:
    """Pure. An address only counts as an email when the sign-in service verified
    it, so the email conditions hold for Google accounts only."""
    login = member.email.lower()
    name, _, domain = login.partition("@")
    name = name[:NAME_MAX]
    google = member.provider == MemberProvider.google_oidc
    checks = {
        "everyone": lambda v: True,
        "signin": lambda v: member.provider
        == (MemberProvider.google_oidc if v == "google" else MemberProvider.local_password),
        "email_domain": lambda v: google and domain == v,
        "email_suffix": lambda v: google and login.endswith(v),
        "name_starts": name.startswith,
        "name_ends": name.endswith,
        "name_contains": lambda v: v in name,
        "name_pattern": lambda v: re.fullmatch(v, name) is not None,
        "login_pattern": lambda v: re.fullmatch(v, login[: 2 * NAME_MAX]) is not None,
    }
    # An unknown condition must not make a rule wider than what was written.
    return bool(conditions) and all(k in checks and checks[k](v) for k, v in conditions.items())


class JoinRuleService:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session
        self._groups = GroupService(session)

    async def every(self) -> list[JoinRule]:
        return list(await self._s.scalars(select(JoinRule).order_by(JoinRule.created_at, JoinRule.id)))

    async def get(self, rule_id: str) -> JoinRule:
        rule = await self._s.get(JoinRule, rule_id)
        if rule is None:
            raise LookupError("rule not found")
        return rule

    async def save(self, rule_id: str | None, values: dict[str, Any], *, by: str | None) -> JoinRule:
        now = datetime.now(UTC)
        if "group_ids" in values:
            values = {**values, "org_id": await self._groups.org_of(values["group_ids"])}
        if rule_id is None:
            rule = JoinRule(
                id=str(ULID()), created_at=now, created_by=by or "bootstrap-admin", **values
            )
            self._s.add(rule)
        else:
            rule = await self.get(rule_id)
            if values.get("org_id", rule.org_id) != rule.org_id:
                raise GroupError("several_organizations", "a rule stays in its organization")
            for k, v in values.items():
                setattr(rule, k, v)
        rule.updated_at = now
        await self._s.flush()
        await self._audit(rule, by, {"action": "saved", **values})
        return rule

    async def delete(self, rule_id: str, *, by: str | None) -> None:
        rule = await self.get(rule_id)
        await self._s.delete(rule)
        await self._s.flush()
        await self._audit(rule, by, {"action": "deleted", "name": rule.name})

    async def forget_group(self, group_id: str) -> None:
        """A deleted group leaves every rule; a rule with no group left is switched off."""
        for rule in await self.every():
            if group_id in rule.group_ids:
                rule.group_ids = [g for g in rule.group_ids if g != group_id]
                rule.enabled = rule.enabled and bool(rule.group_ids)
        await self._s.flush()

    async def preview(self, conditions: dict[str, Any], group_ids: Sequence[str]) -> dict[str, Any]:
        """Who the rule covers among today's active members. Writes nothing."""
        org_id = await self._groups.org_of(group_ids)
        matched = [
            m
            for m in await people.active(self._s, org_id)
            # People with a join code choose their own name, so it proves nothing.
            if not m.is_temporary and matches(conditions, m)
        ]
        placed = await self._groups.placed(group_ids)
        joining, taken_out = [], 0
        for m in matched:
            states = [placed.get((g, m.id)) for g in group_ids]
            if None in states:
                joining.append(m)
            elif False in states:
                taken_out += 1
        return {
            "matched": len(matched),
            "joining": len(joining),
            "already_in": len(matched) - len(joining) - taken_out,
            "taken_out": taken_out,
            "members": [
                {"id": m.id, "email": m.email, "display_name": m.display_name} for m in joining
            ],
        }

    async def apply(self, rule_id: str, *, by: str | None) -> int:
        """Run one rule over the existing members; returns how many people joined."""
        rule = await self.get(rule_id)
        found = await self.preview(rule.conditions, rule.group_ids)
        ids = [m["id"] for m in found["members"]]
        joined: set[str] = set()
        for group_id in rule.group_ids:
            joined |= set(
                await self._groups.add(
                    group_id, ids, by=by, source=JoinedBy.rule, source_id=rule.id
                )
            )
        await self._audit(rule, by, {"action": "applied", "joined": len(joined)})
        return len(joined)

    async def joined_count(self, rule_id: str) -> int:
        """How many people are in a group because of this rule."""
        return len({m for _, m in await self._groups.joined_through(JoinedBy.rule, rule_id)})

    async def take_out(self, rule_id: str, *, by: str | None) -> int:
        """Remove the people this rule brought in."""
        by_group: dict[str, list[str]] = {}
        for group_id, member_id in await self._groups.joined_through(JoinedBy.rule, rule_id):
            by_group.setdefault(group_id, []).append(member_id)
        for group_id, ids in by_group.items():
            await self._groups.remove(group_id, ids, by=by)
        return len({m for ids in by_group.values() for m in ids})

    async def on_sign_in(self, member: Any) -> None:
        """Never stops a sign-in: a failure is logged and undone on its own."""
        if member.is_temporary:
            return
        try:
            async with self._s.begin_nested():
                rules = [r for r in await self.every() if r.enabled and r.org_id == member.org_id]
                for rule in rules:
                    if matches(rule.conditions, member):
                        for group_id in rule.group_ids:
                            await self._groups.add(
                                group_id, [member.id], by=None, source=JoinedBy.rule, source_id=rule.id
                            )
        except Exception:
            logger.exception("join rules failed for member %s", member.id)

    async def _audit(self, rule: JoinRule, by: str | None, details: dict[str, Any]) -> None:
        await audit_record(
            self._s,
            event_type=AuditEventType.join_rule_changed,
            actor_type=ActorType.admin,
            actor_id=by,
            target_type="join_rule",
            target_id=rule.id,
            org_id=rule.org_id,
            details=details,
        )
