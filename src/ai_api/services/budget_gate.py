"""Annual-budget limits on model calls, and self-service top-ups (spec 060).

`check()` is the only thing on the request path. It reads a policy cached for a
minute, computed hourly by `budget.run_check`; while the switch is off it does
nothing else. Any failure lets the call through: a missed limit costs a little
money, a broken limiter would stop the whole school.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from ulid import ULID

from ai_api.auth import audit
from ai_api.models import (
    ActorType,
    Allocation,
    AuditEventType,
    BudgetConfig,
    BudgetDay,
    BudgetTopup,
    CallOutcome,
    CallRecord,
    Member,
    ModelCatalog,
)
from ai_api.services import model_roles, pricing, spending

logger = logging.getLogger(__name__)

CACHE_SECONDS = 60
STALE_AFTER = timedelta(hours=26)


class TopupUnavailableError(ValueError):
    """Shown to the member as is."""


@dataclass(frozen=True)
class Policy:
    state: str
    exhausted: bool
    advanced_limit: Decimal | None  # None → no number known, do not limit
    daily_cap: Decimal | None
    topup_max: Decimal | None
    topup_max_count: int
    topup_pool: Decimal
    everyday: frozenset[str]
    unpriced: frozenset[str]
    suggestion: str | None  # display name of the default everyday model


_cache: tuple[float, Policy | None] | None = None


def reset_cache() -> None:
    global _cache
    _cache = None


async def _unpriced(db: AsyncSession, models: list[ModelCatalog]) -> frozenset[str]:
    prices = await pricing.current_price_map(db, spending.utcnow())
    return frozenset(
        m.slug
        for m in models
        if m.status == "active" and pricing.price_for_slug(prices, m.provider, m.slug) is None
    )


async def unpriced_models(db: AsyncSession) -> list[str]:
    models = list((await db.execute(select(ModelCatalog))).scalars())
    return sorted(await _unpriced(db, models))


async def _load_policy(db: AsyncSession) -> Policy | None:
    """None when the budget is not set, not enforced, or outside its period."""
    cfg = await db.get(BudgetConfig, 1)
    if cfg is None or not cfg.enforce:
        return None
    now = spending.utcnow()
    today = spending.local_day_start(now).date()
    if not cfg.start_date <= today <= cfg.end_date:
        return None
    day = (
        await db.execute(select(BudgetDay).order_by(BudgetDay.day.desc()).limit(1))
    ).scalar_one_or_none()
    fresh = (
        day is not None
        and now - pricing._aware(day.updated_at) <= STALE_AFTER
        and day.day.replace(day=1) == today.replace(day=1)
    )
    if day is not None and now - pricing._aware(day.updated_at) > STALE_AFTER:
        logger.error("budget check has not run since %s; not limiting by state", day.updated_at)
    allowance = cfg.advanced_allowance_usd or (day.allowance_usd if day else None)
    models = list((await db.execute(select(ModelCatalog))).scalars())
    default = model_roles.install_default(models)
    return Policy(
        state=day.state if day and fresh else "ample",
        exhausted=bool(day and fresh and day.exhausted),
        advanced_limit=day.advanced_limit_usd if day and fresh else allowance,
        daily_cap=cfg.member_daily_cap_usd or (day.daily_cap_usd if day else None),
        topup_max=cfg.topup_max_usd or allowance,
        topup_max_count=cfg.topup_max_count,
        topup_pool=(day.allotment_usd if day and fresh else Decimal(0)) * cfg.topup_pool_percent / 100,
        everyday=frozenset(m.slug for m in models if model_roles.effective_role(m) == "everyday"),
        unpriced=await _unpriced(db, models),
        suggestion=default.display_name if default else None,
    )


async def _policy(db: AsyncSession) -> Policy | None:
    global _cache
    if _cache is None or time.monotonic() - _cache[0] > CACHE_SECONDS:
        _cache = (time.monotonic(), await _load_policy(db))
    return _cache[1]


async def _spent(db: AsyncSession, member_id: str, everyday: frozenset[str]) -> tuple[Decimal, Decimal]:
    """(today on all models, this month on advanced models)."""
    now = spending.utcnow()
    today = case((CallRecord.started_at >= spending.local_day_start(now), CallRecord.cost_usd), else_=0)
    rows = await db.execute(
        select(CallRecord.model, func.sum(CallRecord.cost_usd), func.sum(today))
        .join(Allocation, Allocation.id == CallRecord.allocation_id)
        .where(
            Allocation.member_id == member_id,
            Allocation.is_service_allocation.is_(False),
            CallRecord.outcome == CallOutcome.success,
            CallRecord.started_at >= spending.local_month_start(now),
        )
        .group_by(CallRecord.model)
    )
    day = month = Decimal(0)
    for model, cost, cost_today in rows:
        day += Decimal(str(cost_today or 0))
        if model not in everyday:
            month += Decimal(str(cost or 0))
    return day, month


async def _topups(db: AsyncSession, member_id: str | None = None) -> tuple[int, Decimal]:
    """How many, and how much, this month: one member's or everybody's."""
    stmt = select(func.count(), func.coalesce(func.sum(BudgetTopup.amount_usd), 0)).where(
        BudgetTopup.month == spending.local_month_start(spending.utcnow()).date()
    )
    if member_id is not None:
        stmt = stmt.where(BudgetTopup.member_id == member_id)
    count, total = (await db.execute(stmt)).one()
    return int(count), Decimal(str(total))


async def _decide(db: AsyncSession, p: Policy, member_id: str, model: str) -> str | None:
    if p.exhausted:
        return "全校的年度 AI 預算已用完，目前所有模型都暫停。請向管理員詢問何時恢復。"
    if model in p.unpriced:
        return f"模型 {model} 還沒有設定定價，無法計入預算，暫時不能使用。請通知管理員補上定價，或改用其他模型。"
    everyday = model in p.everyday
    instead = (
        f"可以先換成主力模型 {p.suggestion}（在 Codex 用 /model 切換；清單裡沒有的話，先到網站的「分配」領取）。"
        if p.suggestion
        else ""
    )
    if p.state == "saving" and not everyday:
        return f"本月預算只夠大家使用主力模型，進階模型暫停到下個月 1 日。{instead}"
    if p.daily_cap is None and (everyday or p.advanced_limit is None):
        return None
    today, advanced = await _spent(db, member_id, p.everyday)
    if p.daily_cap is not None and today >= p.daily_cap:
        return (
            f"你今天的花費已達每日安全上限 ${p.daily_cap:.2f}，明天 0 點恢復。"
            "如果這不是你自己用的，請到網站的「金鑰」頁撤銷可疑的金鑰。"
        )
    if everyday or p.advanced_limit is None:
        return None
    limit = p.advanced_limit + (await _topups(db, member_id))[1]
    if advanced < limit:
        return None
    return (
        f"你本月的進階模型額度 ${limit:.2f} 已用完，下個月 1 日恢復。{instead}"
        "若確實需要，可到網站首頁自助加額，填用途後立即生效。"
    )


async def governs(db: AsyncSession, allocation: Allocation) -> bool:
    """Whether the personal budget limits this allocation right now."""
    if allocation.is_service_allocation or allocation.member_id is None:
        return False
    try:
        async with db.begin_nested():
            return await _policy(db) is not None
    except Exception:
        logger.exception("budget policy unavailable; keeping the per-model quota")
        return False


async def check(db: AsyncSession, allocation: Allocation, model: str) -> str | None:
    """None to let the call through, otherwise the message to show the caller."""
    if allocation.is_service_allocation or allocation.member_id is None:
        return None
    try:
        # A savepoint, so a failed query here cannot poison the caller's transaction.
        async with db.begin_nested():
            policy = await _policy(db)
            if policy is None:
                return None
            return await _decide(db, policy, allocation.member_id, model)
    except Exception:
        logger.exception("budget check failed; letting the call through")
        return None


async def allowance(db: AsyncSession, member_id: str) -> dict[str, Any] | None:
    """What this member sees about their own advanced-model money; None when not enforced."""
    p = await _load_policy(db)
    if p is None or p.advanced_limit is None:
        return None
    count, extra = await _topups(db, member_id)
    _, used = await _spent(db, member_id, p.everyday)
    return {
        "state": p.state,
        "limit_usd": round(float(p.advanced_limit + extra), 2),
        "used_usd": round(float(used), 2),
        "topup_max_usd": round(float(p.topup_max or 0), 2),
        "topups_left": 0 if p.state == "saving" else max(p.topup_max_count - count, 0),
    }


async def add_topup(
    db: AsyncSession, member_id: str, amount: Decimal, purpose: str
) -> dict[str, Any]:
    # Locking the settings row makes concurrent requests take turns on the shared pool.
    await db.execute(select(BudgetConfig.id).with_for_update())
    p = await _load_policy(db)
    if p is None or p.topup_max is None:
        raise TopupUnavailableError("目前沒有限制進階模型，不需要加額。")
    if p.exhausted:
        raise TopupUnavailableError("全校的年度預算已用完，無法加額。")
    if p.state == "saving":
        raise TopupUnavailableError("本月預算只夠大家使用主力模型，下個月 1 日才能再加額。")
    if amount > p.topup_max:
        raise TopupUnavailableError(f"單次最多加 ${p.topup_max:.2f}。")
    if (await _topups(db, member_id))[0] >= p.topup_max_count:
        raise TopupUnavailableError(f"本月的加額次數（{p.topup_max_count} 次）已用完，下個月 1 日恢復。")
    left = p.topup_pool - (await _topups(db))[1]
    if amount > left:
        raise TopupUnavailableError(
            f"全校本月可加額的金額只剩 ${max(left, Decimal(0)):.2f}。可以改填較小的金額，或先用主力模型。"
        )
    now = spending.utcnow()
    topup = BudgetTopup(
        id=str(ULID()),
        member_id=member_id,
        month=spending.local_month_start(now).date(),
        amount_usd=amount,
        purpose=purpose,
        created_at=now,
    )
    db.add(topup)
    await audit.record(
        db,
        event_type=AuditEventType.budget_topup,
        actor_type=ActorType.member,
        actor_id=member_id,
        target_type="budget_topup",
        target_id=topup.id,
        details={"amount_usd": str(amount), "purpose": purpose},
    )
    await db.commit()
    out = await allowance(db, member_id)
    assert out is not None
    return out


async def month_topups(db: AsyncSession) -> list[dict[str, Any]]:
    """For admins to look back at; nobody has to approve anything."""
    rows = await db.execute(
        select(BudgetTopup, Member.display_name, Member.email)
        .join(Member, Member.id == BudgetTopup.member_id)
        .where(BudgetTopup.month == spending.local_month_start(spending.utcnow()).date())
        .order_by(BudgetTopup.created_at.desc())
    )
    return [
        {
            "member": name or email,
            "amount_usd": float(t.amount_usd),
            "purpose": t.purpose,
            "created_at": t.created_at,
        }
        for t, name, email in rows
    ]
