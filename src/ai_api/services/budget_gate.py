"""Limits on model calls, and self-service top-ups (specs 060, 063).

`check()` is the only thing on the request path. Money granted to a group comes
first and always counts. The annual budget's own rules come from a policy cached
for a minute, computed hourly by `budget.run_check`, and only while an admin has
them switched on. Any failure lets a member's call through: a missed limit costs
a little money, a broken limiter would stop everybody. Temporary accounts are the
exception: their group's total is all that bounds a leaked join code.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, replace
from datetime import date, timedelta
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
from ai_api.services import group_allowance, model_roles, org_budget, people, pricing, spending
from ai_api.services.group_allowance import Allowance
from ai_api.services.groups import GroupService
from ai_api.services.org_budget import OrgBudget

logger = logging.getLogger(__name__)

CACHE_SECONDS = 60
STALE_AFTER = timedelta(hours=26)


class TopupUnavailableError(ValueError):
    """Shown to the member as is."""


@dataclass(frozen=True)
class Policy:
    state: str  # the platform's, or "org_used_up"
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
_unpriced_cache: tuple[float, frozenset[str]] | None = None

_YEAR_USED_UP = "年度 AI 預算已用完，目前所有模型都暫停。請向管理員詢問何時恢復。"
_ORG_USED_UP = "你所屬組織的年度 AI 額度已用完，所有模型都停止。需要繼續請找組織的管理者。"
_BROKEN = "目前無法確認這個暫時帳號的額度，請稍後再試；持續發生請找主辦人。"


def reset_cache() -> None:
    global _cache, _unpriced_cache
    _cache = _unpriced_cache = None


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


async def _is_unpriced(db: AsyncSession, model: str) -> bool:
    global _unpriced_cache
    if _unpriced_cache is None or time.monotonic() - _unpriced_cache[0] > CACHE_SECONDS:
        _unpriced_cache = (time.monotonic(), frozenset(await unpriced_models(db)))
    return model in _unpriced_cache[1]


def _no_price(model: str) -> str:
    return f"模型 {model} 還沒有設定定價，無法計入預算，暫時不能使用。請通知管理員補上定價，或改用其他模型。"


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


async def _everyday(db: AsyncSession) -> tuple[frozenset[str], str | None]:
    """Everyday models, and the one to suggest."""
    models = list((await db.execute(select(ModelCatalog))).scalars())
    default = model_roles.install_default(models)
    return (
        frozenset(m.slug for m in models if model_roles.effective_role(m) == "everyday"),
        default.display_name if default else None,
    )


async def _for_org(db: AsyncSession, p: Policy | None, org: OrgBudget) -> Policy:
    """The platform's rules with this organisation's money in place of the platform's.
    Without the platform's (not enforced), only the organisation's own remain."""
    if p is None:
        everyday, suggestion = await _everyday(db)
        p = Policy("ample", False, None, None, None, 2, Decimal(0), everyday, frozenset(), suggestion)
    return replace(
        p,
        state="org_used_up" if org.used_up else "ample",
        exhausted=False,
        quota=org.member_quota or p.quota,
        topup_max=org.member_quota or p.topup_max,
        topup_pool=org.left,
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
    """(today, this month), on all models. What a group paid for is not personal use."""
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
                CallRecord.allowance_id.is_(None),
                CallRecord.started_at >= spending.local_month_start(now),
            )
        )
    ).one()
    return Decimal(str(day or 0)), Decimal(str(month or 0))


async def _topups(db: AsyncSession, member_id: str | None = None) -> tuple[int, Decimal]:
    """This month, one member's or everybody's: how many they took themselves, and how
    much in all. What an admin gave is only in the second."""
    own = case((BudgetTopup.by_admin, 0), else_=1)
    stmt = select(func.sum(own), func.coalesce(func.sum(BudgetTopup.amount_usd), 0)).where(
        BudgetTopup.month == _this_month()
    )
    if member_id is not None:
        stmt = stmt.where(BudgetTopup.member_id == member_id)
    count, total = (await db.execute(stmt)).one()
    return int(count or 0), Decimal(str(total))


async def _taken(db: AsyncSession) -> dict[str, Decimal]:
    """What members took themselves this month, out of what everybody shares."""
    rows = await db.execute(
        select(BudgetTopup.member_id, func.sum(BudgetTopup.amount_usd))
        .where(BudgetTopup.month == _this_month(), BudgetTopup.by_admin.is_(False))
        .group_by(BudgetTopup.member_id)
    )
    return {m: Decimal(str(a or 0)) for m, a in rows}


def _this_month() -> date:
    return spending.local_month_start(spending.utcnow()).date()


async def _platform_topups(db: AsyncSession) -> Decimal:
    """This month's, without organisations that have a limit of their own."""
    taken = await _taken(db)
    theirs = await people.ids_in(db, [b.org_id for b in await org_budget.every(db)])
    return sum((a for m, a in taken.items() if m not in theirs), Decimal(0))


async def _decide(db: AsyncSession, p: Policy, member_id: str, model: str) -> str | None:
    if p.exhausted:
        return _YEAR_USED_UP
    if model in p.unpriced:
        return _no_price(model)
    everyday = model in p.everyday
    instead = (
        f"可以先換成主力模型 {p.suggestion}（在 Codex 用 /model 切換）。"
        if p.suggestion
        else ""
    )
    if p.state == "org_used_up" and not everyday:
        return f"你所屬組織的年度 AI 額度已用完，目前只能使用主力模型。{instead}"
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


async def _why_stopped(db: AsyncSession, member_id: str, pots: list[Allowance]) -> str:
    if pots:
        pot = pots[-1]
        what = "總額度" if pot.group_left == 0 else "你的額度"
        return f"「{pot.name}」{what}已用完，所有模型都停止。需要繼續請找主辦人。"
    now = spending.utcnow()
    for g, _ in await GroupService(db).details_of(member_id):
        if g.starts_at is not None and pricing._aware(g.starts_at) > now:
            day = pricing._aware(g.starts_at).astimezone(spending.LOCAL_TZ)
            return f"「{g.name}」{day:%m/%d %H:%M} 才開始，到時就能使用。"
    return "這個暫時帳號目前沒有可用的額度。需要繼續請找主辦人。"


async def _org_of(db: AsyncSession, member_id: str) -> OrgBudget | None:
    member = await db.get(Member, member_id)
    return await org_budget.of_org(db, member.org_id) if member else None


async def _allowed(
    db: AsyncSession, member_id: str, model: str, *, temporary: bool, service: bool
) -> str | None:
    p = await _policy(db)
    org = await _org_of(db, member_id)
    if org is not None:
        if org.used_up and (temporary or org.stops):
            return _ORG_USED_UP
        if await _is_unpriced(db, model):
            return _no_price(model)
        p = await _for_org(db, p, org)
        if org.used_up:  # whatever a group still has would be this same money
            return await _decide(db, replace(p, quota=None) if service else p, member_id, model)
    if service:
        return None
    if p is not None and p.exhausted:
        return _YEAR_USED_UP
    pots = await group_allowance.of_member(db, member_id, spending.utcnow())
    if group_allowance.payer(pots):
        # Without a price a call costs nothing on paper, so a total could not hold.
        if not await _is_unpriced(db, model):
            return None
        if temporary:
            return _no_price(model)
    if temporary:
        return await _why_stopped(db, member_id, pots)
    return None if p is None else await _decide(db, p, member_id, model)


async def _is_temporary(db: AsyncSession, member_id: str) -> bool:
    member = await db.get(Member, member_id)
    return member is not None and member.is_temporary


async def governs(db: AsyncSession, allocation: Allocation) -> bool:
    """Whether limits belong to the person right now, not to this one model."""
    if allocation.is_service_allocation or allocation.member_id is None:
        return False
    if await _is_temporary(db, allocation.member_id):
        return True
    try:
        async with db.begin_nested():
            org = await _org_of(db, allocation.member_id)
            if (org and org.member_quota) or await _policy(db) is not None:
                return True
            now = spending.utcnow()
            pots = await group_allowance.of_member(db, allocation.member_id, now)
            return group_allowance.payer(pots) is not None
    except Exception:
        logger.exception("budget policy unavailable; keeping the per-model quota")
        return False


async def check(db: AsyncSession, allocation: Allocation, model: str) -> str | None:
    """None to let the call through, otherwise the message to show the caller."""
    if allocation.member_id is None:
        return None
    service = allocation.is_service_allocation
    temporary = not service and await _is_temporary(db, allocation.member_id)
    try:
        # A savepoint, so a failed query here cannot poison the caller's transaction.
        async with db.begin_nested():
            return await _allowed(
                db, allocation.member_id, model, temporary=temporary, service=service
            )
    except Exception:
        logger.exception("budget check failed (temporary=%s)", temporary)
        return _BROKEN if temporary else None


@dataclass(frozen=True)
class _Standing:
    """Everything one person can draw on right now."""

    cfg: BudgetConfig | None  # None outside the budget's period
    policy: Policy | None
    personal: tuple[Decimal, Decimal] | None  # (quota with top-ups, used)
    topups: int
    pots: list[Allowance]
    org: OrgBudget | None = None  # only one with a limit of its own

    @property
    def parts(self) -> list[tuple[Decimal, Decimal]]:
        own = [self.personal] if self.personal else []
        return [(a.size, a.mine) for a in self.pots] + own


async def _standing(db: AsyncSession, member_id: str) -> _Standing:
    pots = await group_allowance.of_member(db, member_id, spending.utcnow())
    cfg = await db.get(BudgetConfig, 1)
    if cfg is not None and not _in_period(cfg):
        cfg = None
    p = await _build_policy(db, cfg) if cfg else None
    org = await _org_of(db, member_id)
    if org is not None:
        p = await _for_org(db, p, org)
    if p is None or p.quota is None or await _is_temporary(db, member_id):
        return _Standing(cfg, p, None, 0, pots, org)
    count, extra = await _topups(db, member_id)
    return _Standing(cfg, p, (p.quota + extra, (await _spent(db, member_id))[1]), count, pots, org)


def _sources(st: _Standing, resets_on: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [
        {
            "kind": "group",
            "name": a.name,
            "percent": group_allowance.combined_percent([(a.size, a.mine)]),
            "expires_on": a.ends_at.isoformat() if a.ends_at else None,
            "note": "群組的總額度已用完" if a.group_left == 0 and a.mine < a.share else None,
        }
        for a in st.pots
    ]
    if st.personal:
        out.append(
            {
                "kind": "personal",
                "name": None,
                "percent": group_allowance.combined_percent([st.personal]),
                "expires_on": resets_on,
                "note": None,
            }
        )
    return out


async def quota(db: AsyncSession, member_id: str) -> dict[str, Any]:
    """What this member sees: one percentage, by the same numbers `check` uses."""
    month = spending.local_month_start(spending.utcnow()).date()
    cfg = await db.get(BudgetConfig, 1)
    temporary = await _is_temporary(db, member_id)
    st = await _standing(db, member_id)
    enforced = bool(cfg and cfg.enforce) or bool(st.org and st.org.member_quota)
    resets_on = (month + timedelta(days=32)).replace(day=1).isoformat()
    out: dict[str, Any] = {
        "status": "not_started",
        "percent": None,
        "enforced": enforced or temporary,
        "resets_on": resets_on,
        "starts_on": cfg.start_date.isoformat() if cfg and cfg.start_date > month and not temporary else None,
        "topup": None,
        "sources": _sources(st, resets_on),
    }
    granted = group_allowance.payer(st.pots) is not None
    if st.parts:
        out["percent"] = group_allowance.combined_percent(st.parts)
        out["status"] = "counting"
    if temporary and not granted:
        out["status"], out["percent"] = "stopped", 100
    if st.org and st.org.used_up:  # holds whether or not anything else is enforced
        stops = st.org.stops or temporary
        out["status"] = "org_stopped" if stops else "org_saving"
        out["percent"], out["enforced"] = 100, True
        return out
    p = st.policy
    if p is None or not enforced:
        return out
    if p.exhausted and st.parts:
        out["status"] = "exhausted"
    elif p.state == "saving" and st.personal and not granted:
        out["status"] = "saving"
    elif st.personal and p.quota:
        out["topup"] = {
            "max_percent": _as_percent(p.topup_max or Decimal(0), p.quota),
            "left": max(p.topup_max_count - st.topups, 0),
        }
    return out


async def position(db: AsyncSession, member_id: str) -> tuple[Decimal, Decimal] | None:
    """(all they can draw on, used so far); None while there is nothing to compare with."""
    parts = (await _standing(db, member_id)).parts
    if len(parts) > 1:
        parts = [(size, min(used, size)) for size, used in parts]
    size = sum((s for s, _ in parts), Decimal(0))
    return (size, sum((u for _, u in parts), Decimal(0))) if size else None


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
    if await _is_temporary(db, member_id):
        raise TopupUnavailableError("暫時帳號不能加額，需要更多請找主辦人。")
    # Locking the settings row makes concurrent requests take turns on the shared pool.
    await db.execute(select(BudgetConfig.id).with_for_update())
    p = await _load_policy(db)
    org = await _org_of(db, member_id)
    if org is not None and (p is not None or org.member_quota):
        p = await _for_org(db, p, org)
    if p is None or p.quota is None or p.topup_max is None:
        raise TopupUnavailableError("目前沒有限制用量，不需要加額。")
    if p.exhausted:
        raise TopupUnavailableError("年度預算已用完，無法加額。")
    if p.state == "org_used_up":
        raise TopupUnavailableError("你所屬組織的年度額度已用完，無法加額。")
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
    left = p.topup_pool if org else p.topup_pool - await _platform_topups(db)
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


@dataclass(frozen=True)
class MonthQuotas:
    """Everybody's at once, by the same numbers `check` uses."""

    enforced: bool
    starts_on: date | None  # the budget's first day while it is still ahead
    base: Decimal | None  # before what anyone was given on top
    by_member: dict[str, Decimal]


async def month_quotas(db: AsyncSession) -> MonthQuotas:
    cfg = await db.get(BudgetConfig, 1)
    today = spending.local_day_start(spending.utcnow()).date()
    running = cfg if cfg is not None and _in_period(cfg) else None
    base = (await _build_policy(db, running)).quota if running else None
    quota_of_org = {b.org_id: b.member_quota or base for b in await org_budget.every(db)}
    rows = await db.execute(
        select(BudgetTopup.member_id, func.sum(BudgetTopup.amount_usd))
        .where(BudgetTopup.month == _this_month())
        .group_by(BudgetTopup.member_id)
    )
    extra = {m: Decimal(str(a or 0)) for m, a in rows}
    out = {}
    for m in await people.active(db):
        size = quota_of_org.get(m.org_id, base)
        if size and not m.is_temporary:
            out[m.id] = size + extra.get(m.id, Decimal(0))
    ahead = cfg.start_date if cfg is not None and cfg.start_date > today else None
    return MonthQuotas(bool(cfg and cfg.enforce), ahead, base, out)


async def give(db: AsyncSession, member_id: str, amount: Decimal, note: str) -> str:
    """An admin lets one person use more until the month ends. The year's total stays."""
    quotas = await month_quotas(db)
    if member_id not in quotas.by_member:
        if quotas.starts_on:
            raise TopupUnavailableError(f"個人額度從 {quotas.starts_on} 開始計算，到時才能多給。")
        raise TopupUnavailableError("這個人目前沒有個人額度（暫時帳號請調整群組的額度）。")
    topup = BudgetTopup(
        id=str(ULID()), member_id=member_id, month=_this_month(), amount_usd=amount,
        purpose=note, created_at=spending.utcnow(), by_admin=True,
    )
    db.add(topup)
    await audit.record(
        db, event_type=AuditEventType.budget_topup, actor_type=ActorType.admin,
        target_type="member", target_id=member_id,
        details={"amount_usd": str(amount), "purpose": note},
    )
    await db.commit()
    return topup.id


async def take_back(db: AsyncSession, member_id: str, topup_id: str) -> bool:
    """Only what an admin gave."""
    topup = await db.get(BudgetTopup, topup_id)
    if topup is None or topup.member_id != member_id or not topup.by_admin:
        return False
    await db.delete(topup)
    await audit.record(
        db, event_type=AuditEventType.budget_topup, actor_type=ActorType.admin,
        target_type="member", target_id=member_id,
        details={"amount_usd": str(-topup.amount_usd), "purpose": topup.purpose},
    )
    await db.commit()
    return True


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
            "id": t.id,
            "member_id": t.member_id,
            "by_admin": t.by_admin,
            "display_name": name,
            "email": email,
            "amount_usd": float(t.amount_usd),
            "purpose": t.purpose,
            "created_at": t.created_at,
        }
        for t, name, email in rows
    ]
