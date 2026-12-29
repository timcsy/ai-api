"""Tell a member the same day when they spend far more than usual (spec 059).

Says why and what to do next. At most once per member per day; nobody else sees it.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from ulid import ULID

from ai_api.auth import audit
from ai_api.models import (
    ActorType,
    Allocation,
    AuditEventType,
    AuthAuditLog,
    CallOutcome,
    CallRecord,
    Member,
    MemberStatus,
    ModelCatalog,
    SpendingAlert,
)
from ai_api.services import org_budget, people, spending
from ai_api.services.budget import MemberUsage, ModelCosts
from ai_api.services.model_access import ModelAccessService
from ai_api.services.notifier_email import _public_base_url, org_budget_text, send_member_email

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
) -> list[str]:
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
                CallRecord.started_at >= spending.local_midnight(today),
                CallRecord.started_at <= now,
            )
            .order_by(CallRecord.started_at)
        )
    ]
    total = sum((r[1] for r in rows), Decimal(0))
    reasons = []

    pricey = sum(
        (
            cost
            for _, cost, _, model in rows
            if (costs.multiples.get(model) or 0) >= MIN_TIMES_CHEAPER
            and model not in costs.everyday
        ),
        Decimal(0),
    )
    if pricey * 2 > total:
        reasons.append("expensive_model")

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
    return reasons


def _email(today_usd: Decimal, reasons: list[str], cheaper: ModelCatalog | None) -> str:
    why = {
        "expensive_model": "用的模型較貴。",
        "long_context": "對話太長：每一步都會重讀整段對話，越長越貴。做完一件事就開新對話，可以省下很多。",
        "burst": "短時間大量使用：若不是你本人，請到網站的「開始使用」頁撤銷可疑的金鑰；也請確認程式沒有重複執行。",
    }
    if cheaper is not None:
        why["expensive_model"] += (
            f"日常工作可以換成主力模型 {cheaper.display_name}，同樣的工作花費少很多。"
            "重要、規則很多或不能出錯的工作，仍建議用能力較強的模型。"
        )
    lines = [f"  - {why[r]}" for r in reasons] or ["  - 用量比平常多，沒有其他明顯原因。"]
    return (
        "你好，\n\n"
        f"你今天已使用約 ${today_usd:.2f} 美元，比平常多不少。這封信只是提醒。\n\n"
        + "\n".join(lines)
        + f"\n\n查看用量：\n{_public_base_url()}/dashboard\n\n— AI API Manager\n"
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
        reasons = await _reasons(db, member.id, today, now, costs)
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
            body=_email(unusual[member.id], reasons, cheaper),
        )
        await db.commit()
    return len(members)


async def alert_fast(db: AsyncSession, member: Member, now: datetime, *, subject: str, body: str) -> bool:
    """Many calls within an hour (spec 066). Shares the one-a-day limit above."""
    start = spending.local_day_start(now)
    already = await db.scalar(
        select(SpendingAlert.id).where(SpendingAlert.member_id == member.id, SpendingAlert.day == start.date())
    )
    if already is not None:
        return False
    today = await db.scalar(
        select(func.sum(CallRecord.cost_usd)).where(
            CallRecord.member_id == member.id, CallRecord.started_at >= start
        )
    )
    alert = SpendingAlert(
        id=str(ULID()),
        member_id=member.id,
        day=start.date(),
        today_usd=Decimal(str(today or 0)),
        reasons=["fast"],
        emailed=False,
        created_at=now,
    )
    db.add(alert)
    # Saved before mailing, as above.
    await db.commit()
    alert.emailed = await send_member_email(db, to=member.email, subject=subject, body=body)
    await db.commit()
    return True


ORG_STEPS = (80, 100)  # percent of an organisation's limit


async def _already_told(db: AsyncSession, b: org_budget.OrgBudget) -> int:
    """The highest step announced in this period for the limit as it is now."""
    since, _ = await org_budget.period(db)
    rows = await db.scalars(
        select(AuthAuditLog.details).where(
            AuthAuditLog.event_type == AuditEventType.org_budget_alert,
            AuthAuditLog.target_id == b.org_id,
            AuthAuditLog.created_at >= since,
        )
    )
    return max((d["step"] for d in rows if d and Decimal(d["limit_usd"]) == b.limit), default=0)


async def alert_organizations(db: AsyncSession) -> None:
    """Once per step: the platform's admins by the usual notice, its own admins by mail."""
    for b in await org_budget.every(db):
        step = max((s for s in ORG_STEPS if b.percent >= s), default=0)
        if step <= await _already_told(db, b):
            continue
        await audit.record(
            db,
            event_type=AuditEventType.org_budget_alert,
            actor_type=ActorType.system,
            target_type="organization",
            target_id=b.org_id,
            org_id=b.org_id,
            details={"step": step, "limit_usd": str(b.limit), "name": b.name, "stops": b.stops},
        )
        await db.commit()  # before mailing, so a crash cannot send it twice
        subject, body = org_budget_text(b.name, step, b.stops)
        for admin in await people.org_admins(db):
            if admin.org_id == b.org_id and admin.usable:
                await send_member_email(db, to=admin.email, subject=subject, body=body)
