"""Usage aggregation service."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Literal

from sqlalchemy import Integer, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ai_api.models import (
    Allocation,
    CallOutcome,
    CallRecord,
    Member,
    ModelCatalog,
)
from ai_api.services.groups import memberships

GroupBy = Literal["member", "allocation", "model", "group", "provider"]
Bucket = Literal["hour", "day"]


@dataclass(frozen=True)
class UsageItem:
    group_key: str
    display_name: str | None
    total_tokens: int
    prompt_tokens: int
    completion_tokens: int
    total_cost_usd: Decimal
    call_count: int
    is_service_allocation: bool | None = None
    # Phase 11: Responses API token breakdown (subsets of prompt/completion).
    reasoning_tokens: int = 0
    cached_tokens: int = 0
    email: str | None = None  # only when the item is a person


@dataclass(frozen=True)
class TimeseriesPoint:
    ts: datetime
    tokens: int
    cost_usd: Decimal
    call_count: int


@dataclass(frozen=True)
class HeatCell:
    weekday: int  # 0=Sunday .. 6=Saturday (UTC+8)
    hour: int  # 0..23 (UTC+8)
    tokens: int
    call_count: int


async def aggregate_usage(
    db: AsyncSession,
    *,
    group_by: GroupBy,
    from_: datetime,
    to: datetime,
    service_only: bool = False,
    member_id: str | None = None,
) -> list[UsageItem]:
    sum_total = func.coalesce(func.sum(CallRecord.total_tokens), 0).label("total")
    sum_prompt = func.coalesce(func.sum(CallRecord.prompt_tokens), 0).label("prompt")
    sum_completion = func.coalesce(func.sum(CallRecord.completion_tokens), 0).label("completion")
    sum_cost = func.coalesce(func.sum(CallRecord.cost_usd), 0).label("cost")
    sum_reasoning = func.coalesce(func.sum(CallRecord.reasoning_tokens), 0).label("reasoning")
    sum_cached = func.coalesce(func.sum(CallRecord.cached_tokens), 0).label("cached")
    cnt = func.count().label("cnt")

    base_filters = [
        CallRecord.outcome == CallOutcome.success,
        CallRecord.started_at >= from_,
        CallRecord.started_at < to,
    ]
    # Phase 018: member-scope. All three branches join Allocation, so adding the
    # filter here scopes every group_by to this member. None = existing (admin)
    # behaviour, unchanged.
    if member_id is not None:
        base_filters.append(Allocation.member_id == member_id)

    if group_by == "member":
        stmt = (
            select(
                Member.id,
                Member.email,
                Member.display_name,
                sum_total,
                sum_prompt,
                sum_completion,
                sum_cost,
                cnt,
                sum_reasoning,
                sum_cached,
            )
            .join(Allocation, Allocation.id == CallRecord.allocation_id)
            .join(Member, Member.id == Allocation.member_id)
            .where(*base_filters)
            .group_by(Member.id, Member.email, Member.display_name)
            .order_by(sum_total.desc())
        )
        if service_only:
            stmt = stmt.where(Allocation.is_service_allocation.is_(True))
        rows = (await db.execute(stmt)).all()
        return [
            UsageItem(
                group_key=r[0],
                display_name=r[2] or r[1],
                email=r[1],
                total_tokens=int(r[3] or 0),
                prompt_tokens=int(r[4] or 0),
                completion_tokens=int(r[5] or 0),
                total_cost_usd=Decimal(r[6] or 0),
                call_count=int(r[7]),
                reasoning_tokens=int(r[8] or 0),
                cached_tokens=int(r[9] or 0),
            )
            for r in rows
        ]

    if group_by == "allocation":
        alloc_stmt = (
            select(
                Allocation.id,
                Allocation.subject_snapshot,
                Allocation.is_service_allocation,
                sum_total,
                sum_prompt,
                sum_completion,
                sum_cost,
                cnt,
                sum_reasoning,
                sum_cached,
            )
            .join(CallRecord, CallRecord.allocation_id == Allocation.id)
            .where(*base_filters)
            .group_by(Allocation.id, Allocation.subject_snapshot, Allocation.is_service_allocation)
            .order_by(sum_total.desc())
        )
        if service_only:
            alloc_stmt = alloc_stmt.where(Allocation.is_service_allocation.is_(True))
        alloc_rows = (await db.execute(alloc_stmt)).all()
        return [
            UsageItem(
                group_key=r[0],
                display_name=r[1],
                total_tokens=int(r[3] or 0),
                prompt_tokens=int(r[4] or 0),
                completion_tokens=int(r[5] or 0),
                total_cost_usd=Decimal(r[6] or 0),
                call_count=int(r[7]),
                is_service_allocation=bool(r[2]),
                reasoning_tokens=int(r[8] or 0),
                cached_tokens=int(r[9] or 0),
            )
            for r in alloc_rows
        ]

    if group_by == "group":
        # Someone in several groups counts in each, so the rows can add up to
        # more than the total.
        inside = memberships().subquery()
        group_stmt = (
            select(
                inside.c.group_id,
                inside.c.group_name,
                sum_total,
                sum_prompt,
                sum_completion,
                sum_cost,
                cnt,
                sum_reasoning,
                sum_cached,
            )
            .join(Allocation, Allocation.id == CallRecord.allocation_id)
            .join(inside, inside.c.member_id == Allocation.member_id)
            .where(*base_filters)
            .group_by(inside.c.group_id, inside.c.group_name)
            .order_by(sum_total.desc())
        )
        if service_only:
            group_stmt = group_stmt.where(Allocation.is_service_allocation.is_(True))
        group_rows = (await db.execute(group_stmt)).all()
        return [
            UsageItem(
                group_key=r[0],
                display_name=r[1],
                total_tokens=int(r[2] or 0),
                prompt_tokens=int(r[3] or 0),
                completion_tokens=int(r[4] or 0),
                total_cost_usd=Decimal(r[5] or 0),
                call_count=int(r[6]),
                reasoning_tokens=int(r[7] or 0),
                cached_tokens=int(r[8] or 0),
            )
            for r in group_rows
        ]

    if group_by == "provider":
        # Phase 14: aggregate by ModelCatalog.provider. INNER JOIN catalog on
        # slug == CallRecord.model, so calls to un-catalogued models are excluded
        # (their provider is unknown). Independent variable names per the
        # multi-branch-select type lesson.
        provider_stmt = (
            select(
                ModelCatalog.provider,
                sum_total,
                sum_prompt,
                sum_completion,
                sum_cost,
                cnt,
                sum_reasoning,
                sum_cached,
            )
            .join(Allocation, Allocation.id == CallRecord.allocation_id)
            .join(ModelCatalog, ModelCatalog.slug == CallRecord.model)
            .where(*base_filters)
            .group_by(ModelCatalog.provider)
            .order_by(sum_total.desc())
        )
        if service_only:
            provider_stmt = provider_stmt.where(Allocation.is_service_allocation.is_(True))
        provider_rows = (await db.execute(provider_stmt)).all()
        return [
            UsageItem(
                group_key=r[0],
                display_name=r[0],
                total_tokens=int(r[1] or 0),
                prompt_tokens=int(r[2] or 0),
                completion_tokens=int(r[3] or 0),
                total_cost_usd=Decimal(r[4] or 0),
                call_count=int(r[5]),
                reasoning_tokens=int(r[6] or 0),
                cached_tokens=int(r[7] or 0),
            )
            for r in provider_rows
        ]

    # group_by == "model"
    model_stmt = (
        select(
            CallRecord.model,
            sum_total,
            sum_prompt,
            sum_completion,
            sum_cost,
            cnt,
            sum_reasoning,
            sum_cached,
        )
        .join(Allocation, Allocation.id == CallRecord.allocation_id)
        .where(*base_filters)
        .group_by(CallRecord.model)
        .order_by(sum_total.desc())
    )
    if service_only:
        model_stmt = model_stmt.where(Allocation.is_service_allocation.is_(True))
    model_rows = (await db.execute(model_stmt)).all()
    return [
        UsageItem(
            group_key=r[0] or "(none)",
            display_name=r[0],
            total_tokens=int(r[1] or 0),
            prompt_tokens=int(r[2] or 0),
            completion_tokens=int(r[3] or 0),
            total_cost_usd=Decimal(r[4] or 0),
            call_count=int(r[5]),
            reasoning_tokens=int(r[6] or 0),
            cached_tokens=int(r[7] or 0),
        )
        for r in model_rows
    ]


async def aggregate_usage_for_group_members(
    db: AsyncSession,
    *,
    group_id: str,
    from_: datetime,
    to: datetime,
    service_only: bool = False,
) -> list[UsageItem]:
    """Per-member usage of the people in one group."""
    sum_total = func.coalesce(func.sum(CallRecord.total_tokens), 0).label("total")
    sum_prompt = func.coalesce(func.sum(CallRecord.prompt_tokens), 0).label("prompt")
    sum_completion = func.coalesce(func.sum(CallRecord.completion_tokens), 0).label("completion")
    sum_cost = func.coalesce(func.sum(CallRecord.cost_usd), 0).label("cost")
    sum_reasoning = func.coalesce(func.sum(CallRecord.reasoning_tokens), 0).label("reasoning")
    sum_cached = func.coalesce(func.sum(CallRecord.cached_tokens), 0).label("cached")
    cnt = func.count().label("cnt")

    inside = memberships().subquery()
    group_member_ids = select(inside.c.member_id).where(inside.c.group_id == group_id)

    stmt = (
        select(
            Member.id,
            Member.email,
            Member.display_name,
            sum_total,
            sum_prompt,
            sum_completion,
            sum_cost,
            cnt,
            sum_reasoning,
            sum_cached,
        )
        .join(Allocation, Allocation.id == CallRecord.allocation_id)
        .join(Member, Member.id == Allocation.member_id)
        .where(
            CallRecord.outcome == CallOutcome.success,
            CallRecord.started_at >= from_,
            CallRecord.started_at < to,
            Allocation.member_id.in_(group_member_ids),
        )
        .group_by(Member.id, Member.email, Member.display_name)
        .order_by(sum_total.desc())
    )
    if service_only:
        stmt = stmt.where(Allocation.is_service_allocation.is_(True))
    rows = (await db.execute(stmt)).all()
    return [
        UsageItem(
            group_key=r[0],
            display_name=r[2] or r[1],
            email=r[1],
            total_tokens=int(r[3] or 0),
            prompt_tokens=int(r[4] or 0),
            completion_tokens=int(r[5] or 0),
            total_cost_usd=Decimal(r[6] or 0),
            call_count=int(r[7]),
            reasoning_tokens=int(r[8] or 0),
            cached_tokens=int(r[9] or 0),
        )
        for r in rows
    ]


async def count_unpriced_calls(
    db: AsyncSession,
    *,
    member_id: str,
    from_: datetime,
    to: datetime,
) -> int:
    """Count a member's successful calls that consumed tokens but recorded no
    cost (model had no price at call time). Drives the `has_unpriced` flag so the
    UI can mark the cost summary as an under-estimate (FR-006)."""
    stmt = (
        select(func.count())
        .select_from(CallRecord)
        .join(Allocation, Allocation.id == CallRecord.allocation_id)
        .where(
            CallRecord.outcome == CallOutcome.success,
            CallRecord.started_at >= from_,
            CallRecord.started_at < to,
            Allocation.member_id == member_id,
            CallRecord.total_tokens > 0,
            or_(CallRecord.cost_usd.is_(None), CallRecord.cost_usd == 0),
        )
    )
    return int(await db.scalar(stmt) or 0)


async def usage_timeseries(
    db: AsyncSession,
    *,
    allocation_id: str | None = None,
    member_id: str | None = None,
    bucket: Bucket,
    from_: datetime,
    to: datetime,
) -> list[TimeseriesPoint]:
    """Time-bucketed usage. `allocation_id=None` aggregates platform-wide (Phase
    14: every allocation summed per bucket); a concrete id scopes to one
    allocation (existing per-allocation behaviour, unchanged). `member_id` (Phase
    17) scopes to all of one member's allocations — used by the member dashboard,
    where scope comes from the session, never a client parameter."""
    # dialect-aware truncation
    dialect = db.bind.dialect.name if db.bind else "sqlite"
    if dialect == "postgresql":
        ts_expr = func.date_trunc(bucket, CallRecord.started_at)
    else:
        fmt = "%Y-%m-%d %H:00:00" if bucket == "hour" else "%Y-%m-%d 00:00:00"
        ts_expr = func.strftime(fmt, CallRecord.started_at)

    filters = [
        CallRecord.outcome == CallOutcome.success,
        CallRecord.started_at >= from_,
        CallRecord.started_at < to,
    ]
    if allocation_id is not None:
        filters.append(CallRecord.allocation_id == allocation_id)
    if member_id is not None:
        filters.append(Allocation.member_id == member_id)

    stmt = select(
        ts_expr.label("ts"),
        func.coalesce(func.sum(CallRecord.total_tokens), 0).label("tokens"),
        func.coalesce(func.sum(CallRecord.cost_usd), 0).label("cost"),
        func.count().label("cnt"),
    )
    if member_id is not None:
        # member-scope needs Allocation to resolve member ownership
        stmt = stmt.join(Allocation, Allocation.id == CallRecord.allocation_id)
    stmt = stmt.where(*filters).group_by(ts_expr).order_by(ts_expr)
    rows = (await db.execute(stmt)).all()
    out: list[TimeseriesPoint] = []
    for r in rows:
        ts_val = r[0]
        if isinstance(ts_val, str):
            ts_val = datetime.fromisoformat(ts_val.replace(" ", "T"))
        out.append(
            TimeseriesPoint(
                ts=ts_val,
                tokens=int(r[1] or 0),
                cost_usd=Decimal(r[2] or 0),
                call_count=int(r[3]),
            )
        )
    return out


async def usage_heatmap(
    db: AsyncSession,
    *,
    from_: datetime,
    to: datetime,
    allocation_id: str | None = None,
) -> list[HeatCell]:
    """Phase 14: weekday x hour usage heatmap, bucketed in UTC+8.

    Shifts started_at by +8h before extracting weekday/hour so the grid reflects
    local (Taiwan) time. weekday: 0=Sunday..6=Saturday (matches both Postgres
    `dow` and SQLite `%w`). Returns only non-empty cells (≤168). `allocation_id`
    (Phase 18 follow-up) scopes to one allocation for the per-allocation member
    view; None = platform-wide (admin)."""
    dialect = db.bind.dialect.name if db.bind else "sqlite"
    if dialect == "postgresql":
        shifted = CallRecord.started_at + timedelta(hours=8)
        weekday_expr = func.cast(func.extract("dow", shifted), Integer)
        hour_expr = func.cast(func.extract("hour", shifted), Integer)
    else:
        shifted = func.datetime(CallRecord.started_at, "+8 hours")
        weekday_expr = func.cast(func.strftime("%w", shifted), Integer)
        hour_expr = func.cast(func.strftime("%H", shifted), Integer)

    stmt = (
        select(
            weekday_expr.label("weekday"),
            hour_expr.label("hour"),
            func.coalesce(func.sum(CallRecord.total_tokens), 0).label("tokens"),
            func.count().label("cnt"),
        )
        .where(
            CallRecord.outcome == CallOutcome.success,
            CallRecord.started_at >= from_,
            CallRecord.started_at < to,
            *([CallRecord.allocation_id == allocation_id] if allocation_id else []),
        )
        .group_by(weekday_expr, hour_expr)
        .order_by(weekday_expr, hour_expr)
    )
    rows = (await db.execute(stmt)).all()
    return [
        HeatCell(
            weekday=int(r[0]),
            hour=int(r[1]),
            tokens=int(r[2] or 0),
            call_count=int(r[3]),
        )
        for r in rows
    ]


async def spent_from_groups(
    db: AsyncSession, group_ids: Sequence[str], member_id: str | None = None
) -> dict[str, tuple[Decimal, Decimal]]:
    """Per group: (what `member_id` used of its money, what everybody did)."""
    mine = case((CallRecord.member_id == member_id, CallRecord.cost_usd), else_=0)
    rows = await db.execute(
        select(CallRecord.allowance_id, func.sum(mine), func.sum(CallRecord.cost_usd))
        .where(CallRecord.allowance_id.in_(group_ids))
        .group_by(CallRecord.allowance_id)
    )
    return {g: (Decimal(str(m or 0)), Decimal(str(e or 0))) for g, m, e in rows}


async def spent_by_org(
    db: AsyncSession, since: datetime, until: datetime, org_ids: Sequence[str] | None = None
) -> dict[str, Decimal]:
    """Everything recorded for each organisation, `until` excluded."""
    stmt = select(CallRecord.org_id, func.sum(CallRecord.cost_usd)).where(
        CallRecord.org_id.is_not(None), CallRecord.started_at >= since, CallRecord.started_at < until
    )
    if org_ids is not None:
        stmt = stmt.where(CallRecord.org_id.in_(org_ids))
    rows = await db.execute(stmt.group_by(CallRecord.org_id))
    return {o: Decimal(str(c or 0)) for o, c in rows}


async def spent_from_group_by_member(db: AsyncSession, group_id: str) -> dict[str, Decimal]:
    rows = await db.execute(
        select(CallRecord.member_id, func.sum(CallRecord.cost_usd))
        .where(CallRecord.allowance_id == group_id, CallRecord.member_id.is_not(None))
        .group_by(CallRecord.member_id)
    )
    return {m: Decimal(str(c or 0)) for m, c in rows}


async def spent_at_supplier(
    db: AsyncSession, supplier_id: str, since: datetime | None, until: datetime
) -> tuple[Decimal, datetime | None]:
    """(what its models cost, the first call counted)."""
    stmt = select(func.sum(CallRecord.cost_usd), func.min(CallRecord.started_at)).where(
        CallRecord.supplier_id == supplier_id, CallRecord.started_at <= until
    )
    if since is not None:
        stmt = stmt.where(CallRecord.started_at >= since)
    cost, first = (await db.execute(stmt)).one()
    return Decimal(str(cost or 0)), first


@dataclass
class Spent:
    """One person's, split by who pays for it."""

    personal: Decimal = Decimal(0)  # counts against their monthly quota
    group: Decimal = Decimal(0)
    service: Decimal = Decimal(0)
    last_used_at: datetime | None = None
    models: dict[str, Decimal] = field(default_factory=dict)

    @property
    def total(self) -> Decimal:
        return self.personal + self.group + self.service


async def spent_by_person(db: AsyncSession, since: datetime) -> dict[str | None, Spent]:
    """Everything that was charged, so it adds up to the total. None: the account is gone."""
    person = func.coalesce(CallRecord.member_id, Allocation.member_id)
    service = func.coalesce(Allocation.is_service_allocation, False)
    by_group = CallRecord.allowance_id.is_not(None)
    rows = await db.execute(
        select(person, CallRecord.model, service, by_group,
               func.sum(CallRecord.cost_usd), func.max(CallRecord.started_at))
        .outerjoin(Allocation, Allocation.id == CallRecord.allocation_id)
        .where(CallRecord.outcome == CallOutcome.success, CallRecord.started_at >= since)
        .group_by(person, CallRecord.model, service, by_group)
    )
    out: dict[str | None, Spent] = {}
    for member_id, model, is_service, is_group, cost, last in rows:
        s = out.setdefault(member_id, Spent())
        amount = Decimal(str(cost or 0))
        if is_service:
            s.service += amount
        elif is_group:
            s.group += amount
        else:
            s.personal += amount
        if model:
            s.models[model] = s.models.get(model, Decimal(0)) + amount
        s.last_used_at = max(filter(None, (s.last_used_at, last)), default=None)
    return out


async def refused_for_quota(db: AsyncSession, since: datetime) -> tuple[int, int]:
    """(people, calls) that were stopped because something was used up."""
    people, calls = (
        await db.execute(
            select(
                func.count(func.distinct(func.coalesce(CallRecord.member_id, Allocation.member_id))),
                func.count(),
            )
            .outerjoin(Allocation, Allocation.id == CallRecord.allocation_id)
            .where(
                CallRecord.started_at >= since,
                CallRecord.outcome.in_((
                    CallOutcome.rejected_budget,
                    CallOutcome.rejected_quota_exceeded,
                    CallOutcome.rejected_cost_quota_exceeded,
                )),
            )
        )
    ).one()
    return int(people), int(calls)


async def spent_by_model(db: AsyncSession, since: datetime) -> dict[str, float]:
    rows = await db.execute(
        select(CallRecord.model, func.sum(CallRecord.cost_usd))
        .where(CallRecord.started_at >= since, CallRecord.model.is_not(None))
        .group_by(CallRecord.model)
    )
    return {str(model): float(cost or 0) for model, cost in rows}
