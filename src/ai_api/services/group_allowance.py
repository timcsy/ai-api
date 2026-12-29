"""What a person may use from their groups, and in which order (spec 063 R3-R6).

A group with a total is an allowance its people share. Whichever ends first pays
first. It holds whether or not the annual budget is enforced: the total is the
only limit on what a leaked join code can cost.
"""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from ai_api.services.groups import GroupError, GroupService
from ai_api.services.usage import spent_from_groups

ZERO = Decimal(0)


@dataclass(frozen=True)
class Allowance:
    """One group's allowance as seen by one person."""

    group_id: str
    name: str
    ends_at: datetime | None
    share: Decimal
    mine: Decimal
    total: Decimal
    everyone: Decimal

    @property
    def group_left(self) -> Decimal:
        return max(self.total - self.everyone, ZERO)

    @property
    def left(self) -> Decimal:
        return max(min(self.share - self.mine, self.group_left), ZERO)

    @property
    def size(self) -> Decimal:
        return self.mine + self.left


def in_order(allowances: Iterable[Allowance]) -> list[Allowance]:
    """Soonest to end first; without an end last."""
    never = datetime.max.replace(tzinfo=UTC)
    return sorted(allowances, key=lambda a: (a.ends_at or never, a.group_id))


def combined_percent(parts: Sequence[tuple[Decimal, Decimal]]) -> int:
    """One figure for several (size, used). Rounded down: 100 means nothing is left."""
    if len(parts) > 1:  # being over on one must not hide what is left on another
        parts = [(size, min(used, size)) for size, used in parts]
    size = sum((s for s, _ in parts), ZERO)
    return int(sum((u for _, u in parts), ZERO) * 100 / size) if size else 100


async def of_member(db: AsyncSession, member_id: str, now: datetime) -> list[Allowance]:
    rows = await GroupService(db).allowances_of(member_id, now)
    if not rows:  # most people, so most calls stop here after one query
        return []
    spent = await spent_from_groups(db, [g.id for g, _ in rows], member_id)
    out = []
    for g, m in rows:
        total = Decimal(g.total_usd or 0)
        mine, everyone = spent.get(g.id, (ZERO, ZERO))
        ends = g.ends_at
        out.append(
            Allowance(
                group_id=g.id,
                name=g.name,
                ends_at=ends.replace(tzinfo=UTC) if ends and ends.tzinfo is None else ends,
                share=Decimal(g.share_usd or m.share_usd or total),
                mine=mine,
                total=total,
                everyone=everyone,
            )
        )
    return in_order(out)


def payer(allowances: Iterable[Allowance]) -> Allowance | None:
    return next((a for a in allowances if a.left > 0), None)


async def used_by_group(db: AsyncSession, group_ids: Sequence[str]) -> dict[str, Decimal]:
    return {g: everyone for g, (_, everyone) in (await spent_from_groups(db, group_ids)).items()}


async def promised(db: AsyncSession, now: datetime) -> Decimal:
    """What groups that have not ended may still spend."""
    totals = await GroupService(db).open_totals(now)
    used = await used_by_group(db, list(totals))
    return sum((max(t - used.get(g, ZERO), ZERO) for g, t in totals.items()), ZERO)


async def check_total(db: AsyncSession, group_id: str, total: Decimal | None) -> None:
    used = (await used_by_group(db, [group_id])).get(group_id, ZERO)
    if used and (total is None or total < used):
        raise GroupError("below_used", f"already used {used:.2f}; the total cannot be lower")
