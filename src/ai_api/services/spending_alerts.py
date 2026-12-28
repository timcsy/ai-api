"""Tell a member the same day when they spend far more than usual (spec 059).

Says why and what to do next. At most once per member per day; nobody else sees it.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from ulid import ULID

from ai_api.models import (
    Allocation,
    CallOutcome,
    CallRecord,
    Member,
    MemberStatus,
    ModelCatalog,
    SpendingAlert,
)
from ai_api.services import spending
from ai_api.services.budget import MemberUsage, ModelCosts, local_midnight
from ai_api.services.model_access import ModelAccessService
from ai_api.services.notifier_email import _public_base_url, send_member_email

USUAL_DAYS = 14
TIMES_USUAL = 3
LONG_CONTEXT_TOKENS = 100_000  # average input per call
MIN_TIMES_CHEAPER = 2


def unusual_members(usage: MemberUsage, today: date, threshold: Decimal) -> dict[str, Decimal]:
    """Members over the threshold and well above their own usual active day."""
    out = {}
    for member_id, days in usage.items():
        total = sum(days.get(today, {}).values(), Decimal(0))
        usual = [
            sum(m.values(), Decimal(0))
            for d, m in days.items()
            if today - timedelta(days=USUAL_DAYS) <= d < today
        ]
        if total >= threshold and (not usual or total >= TIMES_USUAL * sum(usual) / len(usual)):
            out[member_id] = total
    return out


async def _reasons(
    db: AsyncSession, member_id: str, today: date, now: datetime, costs: ModelCosts
) -> tuple[list[str], float | None]:
    """Reason codes, and how many times the default model the costliest one is."""
    rows = [
        (at, Decimal(str(cost or 0)), prompt or 0, model or "")
        for at, cost, prompt, model in await db.execute(
            select(
                CallRecord.started_at, CallRecord.cost_usd, CallRecord.prompt_tokens, CallRecord.model
            )
            .join(Allocation, Allocation.id == CallRecord.allocation_id)
            .where(
                Allocation.member_id == member_id,
                Allocation.is_service_allocation.is_(False),
                CallRecord.outcome == CallOutcome.success,
                CallRecord.started_at >= local_midnight(today),
                CallRecord.started_at <= now,
            )
            .order_by(CallRecord.started_at)
        )
    ]
    total = sum((r[1] for r in rows), Decimal(0))
    reasons = []

    pricey: dict[str, Decimal] = defaultdict(Decimal)
    for _, cost, _, model in rows:
        if (costs.multiples.get(model) or 0) >= MIN_TIMES_CHEAPER and model not in costs.everyday:
            pricey[model] += cost
    times = None
    if sum(pricey.values(), Decimal(0)) * 2 > total:
        reasons.append("expensive_model")
        times = costs.multiples[max(pricey, key=lambda m: pricey[m])]

    if rows and sum(r[2] for r in rows) / len(rows) >= LONG_CONTEXT_TOKENS:
        reasons.append("long_context")

    start, window = 0, Decimal(0)
    for at, cost, _, _ in rows:
        window += cost
        while at - rows[start][0] > timedelta(hours=1):
            window -= rows[start][1]
            start += 1
        if window * 2 > total:
            reasons.append("burst")
            break
    return reasons, times


def _email(today_usd: Decimal, reasons: list[str], cheaper: ModelCatalog | None, times: float | None) -> str:
    why = {
        "expensive_model": "用的模型較貴。",
        "long_context": "對話太長：每一步都會重讀整段對話，越長越貴。做完一件事就開新對話，可以省下很多。",
        "burst": "短時間大量使用：若不是你本人，請到「金鑰」頁撤銷可疑的金鑰；也請確認程式沒有重複執行。",
    }
    if cheaper is not None:
        why["expensive_model"] += (
            f"日常工作可以換成主力模型 {cheaper.display_name}，同樣用量的花費相差約 {times:g} 倍。"
            "重要、規則很多或不能出錯的工作，仍建議用進階模型。"
        )
    lines = [f"  - {why[r]}" for r in reasons] or ["  - 用量比平常多，沒有其他明顯原因。"]
    return (
        "你好，\n\n"
        f"你今天已使用約 ${today_usd:.2f} 美元，比平常多不少。這只是提醒，你仍可照常使用。\n\n"
        + "\n".join(lines)
        + f"\n\n查看花費：\n{_public_base_url()}/dashboard\n\n— AI API Manager\n"
    )


async def alert_members(
    db: AsyncSession, now: datetime, usage: MemberUsage, threshold: Decimal, costs: ModelCosts
) -> int:
    today = spending.local_day_start(now).date()
    unusual = unusual_members(usage, today, threshold)
    if not unusual:
        return 0
    done = set(
        (await db.execute(select(SpendingAlert.member_id).where(SpendingAlert.day == today))).scalars()
    )
    members = (
        await db.execute(
            select(Member).where(
                Member.id.in_(unusual.keys() - done), Member.status == MemberStatus.active
            )
        )
    ).scalars().all()
    for member in members:
        reasons, times = await _reasons(db, member.id, today, now, costs)
        cheaper = None
        if (
            "expensive_model" in reasons
            and costs.default is not None
            and await ModelAccessService(db).is_accessible(member, costs.default)
        ):
            cheaper = costs.default
        alert = SpendingAlert(
            id=str(ULID()),
            member_id=member.id,
            day=today,
            today_usd=unusual[member.id],
            reasons=reasons,
            suggested_model=cheaper.slug if cheaper else None,
            times_cheaper=Decimal(str(times)) if cheaper and times else None,
            emailed=False,
            created_at=now,
        )
        db.add(alert)
        # Saved before mailing: a crash may lose one mail but never sends it twice.
        await db.commit()
        alert.emailed = await send_member_email(
            db,
            to=member.email,
            subject="[AI API] 今天的花費比平常多",
            body=_email(unusual[member.id], reasons, cheaper, times),
        )
        await db.commit()
    return len(members)
