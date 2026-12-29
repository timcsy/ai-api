"""Codes that let people join a group by themselves (spec 063 R8, R9)."""
from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from ulid import ULID

from ai_api.auth.audit import record as audit_record
from ai_api.models import ActorType, AuditEventType, Group, JoinCode, JoinedBy
from ai_api.services import organizations, people
from ai_api.services.crypto import decrypt_str, encrypt_str
from ai_api.services.groups import GroupError, GroupService

# No 0/O, 1/I/L: people copy these off a screen. 10 characters is about 49 bits.
ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
LENGTH = 10


class CodeError(ValueError):
    """Shown to the person as is."""

    def __init__(self, code: str, message: str, status: int = 410) -> None:
        super().__init__(message)
        self.code, self.status = code, status


def random_text(length: int, alphabet: str = ALPHABET) -> str:
    return "".join(secrets.choice(alphabet) for _ in range(length))


def _aware(t: datetime) -> datetime:
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def _hash(code: str) -> str:
    return hashlib.sha256("".join(c for c in code.upper() if c.isalnum()).encode()).hexdigest()


def new_accounts_allowed(g: Group) -> bool:
    """Anyone may hold a code, so without an end and a total nothing bounds the loss."""
    return g.ends_at is not None and g.total_usd is not None


class JoinCodeService:
    def __init__(self, session: AsyncSession, *, actor: ActorType = ActorType.member) -> None:
        self._s = session
        self._groups = GroupService(session, actor=actor)

    async def of_group(self, group_id: str) -> list[dict[str, Any]]:
        rows = await self._s.scalars(
            select(JoinCode).where(JoinCode.group_id == group_id).order_by(JoinCode.created_at.desc())
        )
        return [self._public(c, decrypt_str(c.code_enc)) for c in rows]

    @staticmethod
    def _public(c: JoinCode, code: str) -> dict[str, Any]:
        return {
            "id": c.id,
            "code": code,
            "max_uses": c.max_uses,
            "uses": c.uses,
            "expires_at": _aware(c.expires_at).isoformat(),
            "disabled": c.disabled_at is not None,
            "created_at": _aware(c.created_at).isoformat(),
        }

    async def create(
        self, group_id: str, *, max_uses: int, expires_at: datetime, by: str
    ) -> dict[str, Any]:
        g = await self._groups.get(group_id)
        now = datetime.now(UTC)
        if expires_at <= now or (g.ends_at is not None and expires_at > _aware(g.ends_at)):
            raise GroupError("invalid_expiry", "a code ends in the future, and not after its group")
        text = random_text(LENGTH)
        code = f"{text[:5]}-{text[5:]}"
        row = JoinCode(
            id=str(ULID()),
            group_id=group_id,
            code_hash=_hash(code),
            code_enc=encrypt_str(code),
            max_uses=max_uses,
            uses=0,
            expires_at=expires_at,
            created_at=now,
            created_by=by,
        )
        self._s.add(row)
        await self._s.flush()
        await self._audit(
            AuditEventType.join_code_created, row, by,
            {"max_uses": max_uses, "expires_at": expires_at.isoformat()},
        )
        return self._public(row, code)

    async def disable(
        self, group_id: str, code_id: str, *, by: str, remove_joined: bool = False
    ) -> int:
        """Returns how many people were taken out."""
        row = await self._s.get(JoinCode, code_id)
        if row is None or row.group_id != group_id:
            raise LookupError("code not found")
        if row.disabled_at is None:
            row.disabled_at = datetime.now(UTC)
            await self._s.flush()
            await self._audit(AuditEventType.join_code_disabled, row, by, {})
        if not remove_joined:
            return 0
        joined = [m for _, m in await self._groups.joined_through(JoinedBy.code, code_id)]
        managers = {m.id for m, gm in await self._groups.members(group_id) if gm.is_manager}
        return len(await self._groups.remove(group_id, [m for m in joined if m not in managers], by=by))

    async def look_up(self, code: str, *, member_id: str | None = None) -> tuple[JoinCode, Group]:
        """The code and its group, locked until the transaction ends so that two people
        cannot take the last place. Raises CodeError when it does not let anyone in."""
        row = await self._s.scalar(
            select(JoinCode).where(JoinCode.code_hash == _hash(code)).with_for_update()
        )
        if row is None:
            raise CodeError("unknown_code", "找不到這個加入碼，請檢查有沒有打錯。", 404)
        g = await self._groups.get(row.group_id)
        now = datetime.now(UTC)
        if row.disabled_at is not None or await organizations.is_disabled(self._s, g.org_id):
            raise CodeError("code_off", "這個加入碼已停用，請向主辦人要新的。")
        if _aware(row.expires_at) <= now or (g.ends_at is not None and _aware(g.ends_at) <= now):
            raise CodeError("code_expired", "這個加入碼已過期，請向主辦人要新的。")
        inside = member_id is not None and await self._groups.membership(g.id, member_id) is not None
        if row.uses >= row.max_uses and not inside:
            raise CodeError("code_full", "這個加入碼的人數已滿，請找主辦人。")
        return row, g

    async def join(self, row: JoinCode, g: Group, member_id: str) -> None:
        if await people.org_of(self._s, member_id) != g.org_id:
            raise CodeError("wrong_org", "這個加入碼屬於另一個組織，你的帳號不能加入。請找主辦人。", 409)
        # What is promised to everybody who can come in adds up to the total.
        share = None if g.total_usd is None else Decimal(g.total_usd) / row.max_uses
        if await self._groups.add(
            g.id, [member_id], by=member_id, source=JoinedBy.code, source_id=row.id, share=share
        ):
            row.uses += 1
            await self._s.flush()

    async def _audit(
        self, event: AuditEventType, row: JoinCode, by: str, details: dict[str, Any]
    ) -> None:
        await audit_record(
            self._s,
            event_type=event,
            actor_type=ActorType.member,
            actor_id=by,
            target_type="group",
            target_id=row.group_id,
            org_id=await self._groups.org_of([row.group_id]),
            details={"code_id": row.id, **details},
        )
