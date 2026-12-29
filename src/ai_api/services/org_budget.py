"""An organisation's own limit within the annual budget (spec 064 R4, R5).

An organisation with a limit is a pool of its own: its limit is set aside from the
platform's money, and from then on neither side's spending touches the other's.
The limit holds whether or not the platform enforces its budget.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ai_api.models import BudgetConfig
from ai_api.org_scope import whole_platform
from ai_api.services import organizations, spending
from ai_api.services.usage import spent_by_org

ZERO = Decimal(0)
PACE_DAYS = 7


@dataclass(frozen=True)
class OrgBudget:
    org_id: str
    name: str
    limit: Decimal
    spent: Decimal
    stops: bool  # when used up: everything, instead of all but everyday models
    member_quota: Decimal | None

    @property
    def left(self) -> Decimal:
        return max(self.limit - self.spent, ZERO)

    @property
    def used_up(self) -> bool:
        return self.spent >= self.limit

    @property
    def percent(self) -> int:
        return int(self.spent * 100 / self.limit)


def _period(cfg: BudgetConfig | None, now: datetime) -> tuple[datetime, datetime]:
    """The annual budget's, or the calendar year while there is none. End excluded."""
    today = spending.local_day_start(now).date()
    first, last = date(today.year, 1, 1), date(today.year, 12, 31)
    if cfg is not None and cfg.start_date <= today <= cfg.end_date:
        first, last = cfg.start_date, cfg.end_date
    return spending.local_midnight(first), spending.local_midnight(last + timedelta(days=1))


async def period(db: AsyncSession) -> tuple[datetime, datetime]:
    with whole_platform():  # only the dates are used
        cfg = await db.get(BudgetConfig, 1)
    return _period(cfg, spending.utcnow())


async def _with_spending(
    db: AsyncSession, orgs: Iterable[Any], cfg: BudgetConfig | None = None
) -> list[OrgBudget]:
    limited = {o.id: o for o in orgs if o.limit_usd is not None}
    if not limited:  # the usual case, so the usual call asks nothing more
        return []
    since, until = _period(cfg, spending.utcnow()) if cfg else await period(db)
    spent = await spent_by_org(db, since, until, list(limited))
    return [
        OrgBudget(
            org_id=o.id,
            name=o.name,
            limit=Decimal(o.limit_usd or 0),
            spent=spent.get(o.id, ZERO),
            stops=o.when_used_up == "stop",
            member_quota=None if o.member_quota_usd is None else Decimal(o.member_quota_usd),
        )
        for o in limited.values()
    ]


async def every(db: AsyncSession, cfg: BudgetConfig | None = None) -> list[OrgBudget]:
    """Organisations with a limit. `cfg`: settings being tried out, for their dates."""
    return await _with_spending(db, await organizations.OrganizationService(db).every(), cfg)


async def of_org(db: AsyncSession, org_id: str) -> OrgBudget | None:
    org = await organizations.find(db, org_id)
    return next(iter(await _with_spending(db, [org] if org else [])), None)


def set_aside(budgets: Iterable[OrgBudget]) -> Decimal:
    """What the rest of the platform cannot spend: limits, or more where more is gone."""
    return sum((max(b.limit, b.spent) for b in budgets), ZERO)


async def runs_out_on(db: AsyncSession, b: OrgBudget) -> date | None:
    """At the pace of the last week; None if not within this period."""
    now = spending.utcnow()
    recent = await spent_by_org(db, now - timedelta(days=PACE_DAYS), now, [b.org_id])
    pace = recent.get(b.org_id, ZERO) / PACE_DAYS
    today = spending.local_day_start(now).date()
    if b.used_up:
        return today
    if not pace:
        return None
    _, until = await period(db)
    days = min(int(b.left / pace), 10_000)
    day = today + timedelta(days=days)
    return day if spending.local_midnight(day) < until else None
