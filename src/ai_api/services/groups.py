"""Groups (spec 063): the only code that reads or writes who is in which group."""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import ColumnElement, Select, and_, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from ulid import ULID

from ai_api.auth.audit import record as audit_record
from ai_api.models import (
    DEFAULT_ORG_ID,
    ActorType,
    AuditEventType,
    Group,
    GroupMember,
    JoinCode,
    JoinedBy,
)
from ai_api.org_scope import current_org
from ai_api.services import people


class GroupError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _aware(t: datetime) -> datetime:
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def in_force(g: Group, now: datetime | None = None) -> bool:
    now = now or datetime.now(UTC)
    return (g.starts_at is None or _aware(g.starts_at) <= now) and (
        g.ends_at is None or _aware(g.ends_at) > now
    )


def _running(now: datetime) -> tuple[ColumnElement[bool], ColumnElement[bool]]:
    """`in_force`, for queries."""
    return (
        or_(Group.starts_at.is_(None), Group.starts_at <= now),
        or_(Group.ends_at.is_(None), Group.ends_at > now),
    )


def memberships() -> Select[tuple[str, str, str]]:
    """(member_id, group_id, group_name) of everyone in a group whose period is running."""
    now = datetime.now(UTC)
    return (
        select(GroupMember.member_id, Group.id.label("group_id"), Group.name.label("group_name"))
        .join(Group, Group.id == GroupMember.group_id)
        .where(GroupMember.removed_at.is_(None), *_running(now))
    )


def clean_name(name: str) -> str:
    name = " ".join(name.split())
    if not 1 <= len(name) <= 64:
        raise GroupError("invalid_name", "a group name has 1 to 64 characters")
    return name


# What may be set on a group; the rest is decided by the system.
FIELDS = ("name", "note", "starts_at", "ends_at", "total_usd", "share_usd", "open_max_usd", "open_max_count")


class GroupService:
    def __init__(self, session: AsyncSession, *, actor: ActorType = ActorType.admin) -> None:
        self._s = session
        self._actor = actor  # whose doing it is, for the audit trail

    # --- who is in what -------------------------------------------------

    async def ids_of(self, member_id: str) -> set[str]:
        """Groups that count for this person right now."""
        rows = await self._s.execute(memberships().where(GroupMember.member_id == member_id))
        return {r.group_id for r in rows}

    async def ids_by_member(self) -> dict[str, set[str]]:
        out: dict[str, set[str]] = {}
        for r in await self._s.execute(memberships()):
            out.setdefault(r.member_id, set()).add(r.group_id)
        return out

    async def allowances_of(
        self, member_id: str, now: datetime
    ) -> list[tuple[Group, GroupMember]]:
        """Groups with money of their own whose period is running."""
        rows = await self._s.execute(
            select(Group, GroupMember)
            .join(GroupMember, GroupMember.group_id == Group.id)
            .where(
                GroupMember.member_id == member_id,
                GroupMember.removed_at.is_(None),
                Group.total_usd.is_not(None),
                *_running(now),
            )
        )
        return [(g, m) for g, m in rows]

    async def open_totals(self, now: datetime) -> dict[str, Decimal]:
        """Totals of the groups that have not ended, including those yet to start."""
        rows = await self._s.execute(
            select(Group.id, Group.total_usd).where(
                Group.total_usd.is_not(None), or_(Group.ends_at.is_(None), Group.ends_at > now)
            )
        )
        return {i: Decimal(t) for i, t in rows if t is not None}

    async def org_of(self, group_ids: Iterable[str]) -> str:
        """The one organisation all these groups are in."""
        ids = set(group_ids)
        rows = await self._s.execute(select(Group.id, Group.org_id).where(Group.id.in_(ids)))
        found = dict(rows.tuples().all())
        if ids - found.keys():
            raise GroupError("unknown_group", f"no such group: {', '.join(sorted(ids - found.keys()))}")
        if len(set(found.values())) != 1:
            raise GroupError("several_organizations", "the groups must be of one organization")
        return next(iter(found.values()))

    async def names(self, org_id: str | None = None) -> dict[str, str]:
        """Of every group, or of one organisation's."""
        stmt = select(Group.id, Group.name)
        if org_id is not None:
            stmt = stmt.where(Group.org_id == org_id)
        return dict((await self._s.execute(stmt)).tuples().all())

    async def labels_by_member(self, member_ids: Sequence[str]) -> dict[str, list[dict[str, str]]]:
        """For lists of people: every group they are in, including ended ones."""
        out: dict[str, list[dict[str, str]]] = {}
        rows = await self._s.execute(
            select(GroupMember.member_id, Group.id, Group.name)
            .join(Group, Group.id == GroupMember.group_id)
            .where(GroupMember.removed_at.is_(None), GroupMember.member_id.in_(member_ids))
            .order_by(Group.name)
        )
        for member_id, group_id, name in rows:
            out.setdefault(member_id, []).append({"id": group_id, "name": name})
        return out

    async def details_of(self, member_id: str) -> list[tuple[Group, GroupMember]]:
        rows = await self._s.execute(
            select(Group, GroupMember)
            .join(GroupMember, GroupMember.group_id == Group.id)
            .where(GroupMember.member_id == member_id, GroupMember.removed_at.is_(None))
            .order_by(Group.name)
        )
        return [(g, m) for g, m in rows]

    async def members(self, group_id: str) -> list[tuple[Any, GroupMember]]:
        """(member, membership), managers first."""
        rows = {
            r.member_id: r
            for r in await self._s.scalars(
                select(GroupMember).where(
                    GroupMember.group_id == group_id, GroupMember.removed_at.is_(None)
                )
            )
        }
        found = [(m, rows[m.id]) for m in (await people.by_ids(self._s, rows)).values()]
        return sorted(
            found, key=lambda x: (not x[1].is_manager, x[0].display_name or "", x[0].email)
        )

    async def membership(self, group_id: str, member_id: str) -> GroupMember | None:
        row = await self._s.get(GroupMember, (group_id, member_id))
        return row if row is not None and row.removed_at is None else None

    async def current_by_member(self, member_ids: Sequence[str]) -> dict[str, set[str]]:
        """Every group of these people that has not ended, including those yet to start."""
        out: dict[str, set[str]] = {}
        rows = await self._s.execute(
            select(GroupMember.member_id, Group.id)
            .join(Group, Group.id == GroupMember.group_id)
            .where(
                GroupMember.member_id.in_(member_ids),
                GroupMember.removed_at.is_(None),
                or_(Group.ends_at.is_(None), Group.ends_at > datetime.now(UTC)),
            )
        )
        for member_id, group_id in rows:
            out.setdefault(member_id, set()).add(group_id)
        return out

    # --- running one's own groups ---------------------------------------

    async def managed_by(self, member_id: str) -> list[Group]:
        return [g for g, m in await self.details_of(member_id) if m.is_manager]

    async def may_open(self, member: Any, *, lock: bool = False) -> tuple[Decimal, int] | None:
        """(largest total, how many more) this person may open; None if not at all.
        Only a place given by hand counts: rules and codes never hand out this right."""
        if member.is_temporary:
            return None
        stmt = (
            select(Group.open_max_usd, Group.open_max_count)
            .join(GroupMember, GroupMember.group_id == Group.id)
            .where(
                GroupMember.member_id == member.id,
                GroupMember.removed_at.is_(None),
                GroupMember.source.in_((JoinedBy.manual.value, JoinedBy.tag.value)),
                Group.open_max_usd.is_not(None),
                *_running(datetime.now(UTC)),
            )
            .order_by(Group.open_max_usd.desc())
        )
        if lock:  # two requests at once must not both take the last one
            stmt = stmt.with_for_update(of=GroupMember)
        best = (await self._s.execute(stmt)).first()
        if best is None or best.open_max_usd is None:
            return None
        opened = await self._s.scalar(
            select(func.count(Group.id)).where(
                Group.opened_by == member.id,
                or_(Group.ends_at.is_(None), Group.ends_at > datetime.now(UTC)),
            )
        )
        return Decimal(best.open_max_usd), int(best.open_max_count or 0) - int(opened or 0)

    # --- groups ---------------------------------------------------------

    async def overview(self) -> list[tuple[Group, int, int]]:
        """Every group with its number of people and of managers."""
        here = and_(GroupMember.group_id == Group.id, GroupMember.removed_at.is_(None))
        rows = await self._s.execute(
            select(
                Group,
                func.count(GroupMember.member_id),
                func.count(GroupMember.member_id).filter(GroupMember.is_manager.is_(True)),
            )
            .outerjoin(GroupMember, here)
            .group_by(Group.id)
            .order_by(Group.name)
        )
        return [(g, n, managers) for g, n, managers in rows]

    async def get(self, group_id: str) -> Group:
        g = await self._s.get(Group, group_id)
        if g is None:
            raise LookupError("group not found")
        return g

    async def require(self, group_ids: Iterable[str]) -> None:
        missing = set(group_ids) - (await self.names()).keys()
        if missing:
            raise GroupError("unknown_group", f"no such group: {', '.join(sorted(missing))}")

    async def ids_named(self, names: Iterable[str]) -> list[str]:
        """Ids for these names, creating the groups that do not exist (model import)."""
        known = {n: i for i, n in (await self.names(current_org() or DEFAULT_ORG_ID)).items()}
        out = []
        for name in names:
            if name not in known:
                known[name] = (await self.create({"name": name}, by=None)).id
            out.append(known[name])
        return out

    async def create(
        self,
        values: dict[str, Any],
        *,
        by: str | None,
        opened_by: str | None = None,
        org_id: str | None = None,
    ) -> Group:
        g = Group(
            opened_by=opened_by,
            id=str(ULID()),
            org_id=org_id or current_org() or DEFAULT_ORG_ID,
            created_at=datetime.now(UTC),
            created_by=by or "bootstrap-admin",
        )
        self._assign(g, {"name": "", **values})
        await self._free_name(g)
        self._s.add(g)
        await self._s.flush()
        await self._audit(AuditEventType.group_created, g.id, by, _plain(values), org_id=g.org_id)
        return g

    async def update(self, group_id: str, values: dict[str, Any], *, by: str | None) -> Group:
        g = await self.get(group_id)
        self._assign(g, values)
        await self._free_name(g)
        await self._s.flush()
        if "ends_at" in values:
            await self._refresh_expiry([m.id for m, _ in await self.members(group_id)])
        await self._audit(AuditEventType.group_updated, g.id, by, _plain(values), org_id=g.org_id)
        return g

    async def delete(self, group_id: str, *, by: str | None) -> None:
        g = await self.get(group_id)
        inside = [m.id for m, _ in await self.members(group_id)]
        for row in await self._s.scalars(select(GroupMember).where(GroupMember.group_id == group_id)):
            await self._s.delete(row)
        for code in await self._s.scalars(select(JoinCode).where(JoinCode.group_id == group_id)):
            await self._s.delete(code)
        await self._s.flush()
        await self._s.delete(g)
        await self._s.flush()
        await self._refresh_expiry(inside)
        await self._audit(
            AuditEventType.group_deleted, group_id, by, {"name": g.name, "member_ids": inside},
            org_id=g.org_id,
        )

    def _assign(self, g: Group, values: dict[str, Any]) -> None:
        for field in FIELDS:
            if field in values:
                v = values[field]
                setattr(g, field, clean_name(v or "") if field == "name" else v or None)
        if g.starts_at and g.ends_at and _aware(g.ends_at) <= _aware(g.starts_at):
            raise GroupError("invalid_period", "the end must be after the start")
        for field in ("total_usd", "share_usd", "open_max_usd", "open_max_count"):
            if (getattr(g, field) or 1) <= 0:
                raise GroupError("invalid_amount", f"{field} must be positive")
        if g.share_usd and (not g.total_usd or g.share_usd > g.total_usd):
            raise GroupError("invalid_share", "a share needs a total and cannot be larger than it")
        if bool(g.open_max_usd) != bool(g.open_max_count):
            raise GroupError("invalid_open", "opening groups needs both an amount and a number")

    async def _free_name(self, g: Group) -> None:
        with self._s.no_autoflush:
            taken = await self._s.scalar(
                select(Group.id).where(
                    Group.org_id == g.org_id, Group.name == g.name, Group.id != g.id
                )
            )
        if taken is not None:
            raise GroupError("name_taken", "another group already has this name")

    # --- membership -----------------------------------------------------

    async def add(
        self,
        group_id: str,
        member_ids: Iterable[str],
        *,
        by: str | None,
        source: JoinedBy = JoinedBy.manual,
        source_id: str | None = None,
        manager: bool | None = None,
        share: Decimal | None = None,
    ) -> list[str]:
        """Put people in; returns who was not in yet. Only adding by hand (or by a
        code someone typed) brings back a person who was taken out by hand."""
        org_id = (await self.get(group_id)).org_id
        wanted = list(dict.fromkeys(member_ids))
        found = await people.by_ids(self._s, wanted)
        if len([m for m in found.values() if m.org_id == org_id]) != len(wanted):
            raise LookupError("member not found")
        rows = {
            r.member_id: r
            for r in await self._s.scalars(
                select(GroupMember).where(
                    GroupMember.group_id == group_id, GroupMember.member_id.in_(wanted)
                )
            )
        }
        now = datetime.now(UTC)
        added = []
        for mid in wanted:
            row = rows.get(mid)
            if row is not None and row.removed_at is not None and source == JoinedBy.rule:
                continue
            if row is None:
                row = GroupMember(group_id=group_id, member_id=mid, is_manager=False)
                self._s.add(row)
            elif row.removed_at is None:
                if manager is not None:
                    row.is_manager = manager
                continue
            row.source, row.source_id = source.value, source_id
            row.added_at, row.added_by = now, by or "bootstrap-admin"
            row.removed_at = row.removed_by = None
            row.is_manager = bool(manager)
            row.share_usd = share
            added.append(mid)
        await self._s.flush()
        await self._refresh_expiry(added)
        if added or manager is not None:
            await self._audit(
                AuditEventType.group_members_added,
                group_id,
                by,
                {"member_ids": wanted if manager is not None else added, "source": source.value,
                 "source_id": source_id, "is_manager": manager},
                org_id=org_id,
                system=source == JoinedBy.rule,
            )
        return added

    async def remove(self, group_id: str, member_ids: Iterable[str], *, by: str | None) -> list[str]:
        """Take people out by hand; rules will not put them back."""
        wanted = list(member_ids)
        rows = list(
            await self._s.scalars(
                select(GroupMember).where(
                    GroupMember.group_id == group_id,
                    GroupMember.member_id.in_(wanted),
                    GroupMember.removed_at.is_(None),
                )
            )
        )
        for row in rows:
            row.removed_at, row.removed_by = datetime.now(UTC), by or "bootstrap-admin"
            row.is_manager = False
        await self._s.flush()
        gone = [r.member_id for r in rows]
        await self._refresh_expiry(gone)
        if gone:
            await self._audit(
                AuditEventType.group_members_removed, group_id, by, {"member_ids": gone},
                org_id=(await self.get(group_id)).org_id,
            )
        return gone

    async def forget_member(self, member_id: str) -> None:
        """For someone leaving the organisation. Also forgets being taken out by hand,
        so that rules apply afresh should they ever come back."""
        await self._s.execute(delete(GroupMember).where(GroupMember.member_id == member_id))

    async def _refresh_expiry(self, member_ids: Iterable[str]) -> None:
        """A temporary account lasts as long as the last of its groups."""
        for m in (await people.by_ids(self._s, member_ids)).values():
            if m.is_temporary:
                ends = [g.ends_at for g, _ in await self.details_of(m.id)]
                known = [_aware(e) for e in ends if e is not None]
                m.expires_at = (
                    None if len(known) < len(ends) else max(known, default=datetime.now(UTC))
                )
        await self._s.flush()

    async def joined_through(self, source: JoinedBy, source_id: str) -> list[tuple[str, str]]:
        """(group_id, member_id) of the people a rule or code brought in and who are still there."""
        rows = await self._s.execute(
            select(GroupMember.group_id, GroupMember.member_id).where(
                GroupMember.source == source.value,
                GroupMember.source_id == source_id,
                GroupMember.removed_at.is_(None),
            )
        )
        return [(g, m) for g, m in rows]

    async def placed(self, group_ids: Iterable[str]) -> dict[tuple[str, str], bool]:
        """(group_id, member_id) → True if in, False if taken out by hand."""
        rows = await self._s.execute(
            select(GroupMember.group_id, GroupMember.member_id, GroupMember.removed_at).where(
                GroupMember.group_id.in_(list(group_ids))
            )
        )
        return {(g, m): removed is None for g, m, removed in rows}

    async def _audit(
        self, event: AuditEventType, group_id: str, by: str | None, details: dict[str, Any],
        *, org_id: str, system: bool = False,
    ) -> None:
        await audit_record(
            self._s,
            event_type=event,
            actor_type=ActorType.system if system else self._actor,
            actor_id=by,
            target_type="group",
            target_id=group_id,
            org_id=org_id,
            details=details,
        )


def _plain(values: dict[str, Any]) -> dict[str, Any]:
    return {
        k: str(v) if isinstance(v, Decimal | datetime) else v for k, v in values.items() if k in FIELDS
    }
