"""Annual-budget limits on model calls, and self-service top-ups (spec 060).

`check()` is the only thing on the request path. It reads a policy cached for a
minute, computed hourly by `budget.run_check`; while the switch is off it does
nothing else. Any failure lets the call through: a missed limit costs a little
money, a broken limiter would stop everybody.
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
    quota: Decimal | None  # per member this month; None → not known yet, do not limit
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


def _in_period(cfg: BudgetConfig) -> bool:
    return cfg.start_date <= spending.local_day_start(spending.utcnow()).date() <= cfg.end_date


async def _build_policy(db: AsyncSession, cfg: BudgetConfig) -> Policy:
    now = spending.utcnow()
    month = spending.local_month_start(now).date()
    day = (
        await db.execute(select(BudgetDay).order_by(BudgetDay.day.desc()).limit(1))
    ).scalar_one_or_none()
    fresh = day is not None and now - pricing._aware(day.updated_at) <= STALE_AFTER
    if day is not None and not fresh:
        logger.error("budget check has not run since %s; not limiting by state", day.updated_at)
    if day is not None and day.day.replace(day=1) != month:
        day = None  # last month's numbers say nothing about this one
    now_ok = day if fresh else None  # the state must be recent; the quota holds all month
    quota = day.quota_usd if day else None
    models = list((await db.execute(select(ModelCatalog))).scalars())
    default = model_roles.install_default(models)
    return Policy(
        state=now_ok.state if now_ok else "ample",
        exhausted=bool(now_ok and now_ok.exhausted),
        quota=quota,
        daily_cap=cfg.member_daily_cap_usd or (day.daily_cap_usd if day else None),
        topup_max=cfg.topup_max_usd or quota,
        topup_max_count=cfg.topup_max_count,
        topup_pool=(now_ok.allotment_usd if now_ok else Decimal(0)) * cfg.topup_pool_percent / 100,
        everyday=frozenset(m.slug for m in models if model_roles.effective_role(m) == "everyday"),
        unpriced=await _unpriced(db, models),
        suggestion=default.display_name if default else None,
    )


async def _load_policy(db: AsyncSession) -> Policy | None:
    """None when the budget is not set, not enforced, or outside its period."""
    cfg = await db.get(BudgetConfig, 1)
    if cfg is None or not cfg.enforce or not _in_period(cfg):
        return None
    return await _build_policy(db, cfg)


async def _policy(db: AsyncSession) -> Policy | None:
    global _cache
    if _cache is None or time.monotonic() - _cache[0] > CACHE_SECONDS:
        _cache = (time.monotonic(), await _load_policy(db))
    return _cache[1]


async def _spent(db: AsyncSession, member_id: str) -> tuple[Decimal, Decimal]:
    """(today, this month), on all models."""
    now = spending.utcnow()
    today = case((CallRecord.started_at >= spending.local_day_start(now), CallRecord.cost_usd), else_=0)
    day, month = (
        await db.execute(
            select(func.sum(today), func.sum(CallRecord.cost_usd))
            .join(Allocation, Allocation.id == CallRecord.allocation_id)
            .where(
                Allocation.member_id == member_id,
                Allocation.is_service_allocation.is_(False),
                CallRecord.outcome == CallOutcome.success,
                CallRecord.started_at >= spending.local_month_start(now),
            )
        )
    ).one()
    return Decimal(str(day or 0)), Decimal(str(month or 0))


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
        return "年度 AI 預算已用完，目前所有模型都暫停。請向管理員詢問何時恢復。"
    if model in p.unpriced:
        return f"模型 {model} 還沒有設定定價，無法計入預算，暫時不能使用。請通知管理員補上定價，或改用其他模型。"
    everyday = model in p.everyday
    instead = (
        f"可以先換成主力模型 {p.suggestion}（在 Codex 用 /model 切換）。"
        if p.suggestion
        else ""
    )
    if p.state == "saving" and not everyday:
        return f"本月預算只夠大家使用主力模型，其他模型暫停到下個月 1 日。{instead}"
    if p.daily_cap is None and (everyday or p.quota is None):
        return None
    today, month = await _spent(db, member_id)
    if p.daily_cap is not None and today >= p.daily_cap:
        return (
            f"你今天的花費已達每日安全上限 ${p.daily_cap:.2f}，明天 0 點恢復。"
            "如果這不是你自己用的，請到網站的「開始使用」頁撤銷可疑的金鑰。"
        )
    if everyday or p.quota is None or month < p.quota + (await _topups(db, member_id))[1]:
        return None
    return (
        f"你本月的額度已用完，下個月 1 日恢復。{instead}"
        "若確實需要其他模型，可到網站首頁自助加額，填用途後立即生效。"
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


async def quota(db: AsyncSession, member_id: str) -> dict[str, Any]:
    """What this member sees: one percentage, by the same numbers `_decide` uses."""
    month = spending.local_month_start(spending.utcnow()).date()
    cfg = await db.get(BudgetConfig, 1)
    out: dict[str, Any] = {
        "status": "not_started",
        "percent": None,
        "enforced": bool(cfg and cfg.enforce),
        "resets_on": (month + timedelta(days=32)).replace(day=1).isoformat(),
        "starts_on": cfg.start_date.isoformat() if cfg and cfg.start_date > month else None,
        "topup": None,
    }
    if cfg is None or not _in_period(cfg):
        return out
    out["starts_on"] = None
    p = await _build_policy(db, cfg)
    if p.quota is None:
        return out
    count, extra = await _topups(db, member_id)
    _, used = await _spent(db, member_id)
    out["percent"] = int(used * 100 / (p.quota + extra))  # rounded down: 100 means used up
    out["status"] = "counting"
    if not cfg.enforce:
        return out
    if p.exhausted or p.state == "saving":
        out["status"] = "exhausted" if p.exhausted else "saving"
        return out
    out["topup"] = {
        "max_percent": _as_percent(p.topup_max or Decimal(0), p.quota),
        "left": max(p.topup_max_count - count, 0),
    }
    return out


async def position(db: AsyncSession, member_id: str) -> tuple[Decimal, Decimal] | None:
    """(this month's quota with top-ups, used so far); None while there is no quota."""
    cfg = await db.get(BudgetConfig, 1)
    if cfg is None or not _in_period(cfg):
        return None
    p = await _build_policy(db, cfg)
    if p.quota is None:
        return None
    return p.quota + (await _topups(db, member_id))[1], (await _spent(db, member_id))[1]


async def twd_per_usd(db: AsyncSession) -> float | None:
    rate = await db.scalar(select(BudgetConfig.twd_per_usd).where(BudgetConfig.id == 1))
    return None if rate is None else float(rate)


def _as_percent(amount: Decimal, of: Decimal) -> int:
    return int(max(amount, Decimal(0)) * 100 / of)


async def add_topup(
    db: AsyncSession,
    member_id: str,
    purpose: str,
    *,
    percent: int | None = None,
    amount: Decimal | None = None,
) -> dict[str, Any]:
    """`percent` of the monthly quota, or `amount` from a page opened before spec 062."""
    # Locking the settings row makes concurrent requests take turns on the shared pool.
    await db.execute(select(BudgetConfig.id).with_for_update())
    p = await _load_policy(db)
    if p is None or p.quota is None or p.topup_max is None:
        raise TopupUnavailableError("目前沒有限制用量，不需要加額。")
    if p.exhausted:
        raise TopupUnavailableError("年度預算已用完，無法加額。")
    if p.state == "saving":
        raise TopupUnavailableError("本月預算只夠大家使用主力模型，下個月 1 日才能再加額。")
    if amount is None:
        amount = max((p.quota * (percent or 0) / 100).quantize(Decimal("0.01")), Decimal("0.01"))
        too_much = (percent or 0) > _as_percent(p.topup_max, p.quota)
    else:
        too_much = amount > p.topup_max
    if too_much:
        raise TopupUnavailableError(f"一次最多加 {_as_percent(p.topup_max, p.quota)}%。")
    if (await _topups(db, member_id))[0] >= p.topup_max_count:
        raise TopupUnavailableError(f"本月的加額次數（{p.topup_max_count} 次）已用完，下個月 1 日恢復。")
    left = p.topup_pool - (await _topups(db))[1]
    if amount > left:
        raise TopupUnavailableError(
            f"大家本月共用的加額快用完了，目前最多還能加 {_as_percent(left, p.quota)}%。"
            "可以改填較小的數字，或先用主力模型。"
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
    return await quota(db, member_id)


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
