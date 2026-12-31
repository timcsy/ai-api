"""What an admin asks first: is there enough, where does it go, who needs me (spec 071).

Money decides the order everywhere: most input is cached and nearly free, so tokens
rank people and models wrongly. Every list comes with the rest of its total, so
what is shown always adds up. Reads only through the owning services.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ai_api.services import (
    allocations,
    budget,
    budget_gate,
    model_access,
    model_catalog,
    people,
    pricing,
    spending,
    suppliers,
    usage,
)
from ai_api.services.usage import Spent

ZERO = Decimal(0)
TOP = 5
DAYS = 30
CLOSE = 80  # percent of a person's quota, or of a supplier's amount


def _share(part: Decimal, whole: Decimal) -> int:
    return round(part * 100 / whole) if whole else 0


async def _names(db: AsyncSession, ids: set[str]) -> dict[str, str]:
    return {i: m.display_name or m.email for i, m in (await people.by_ids(db, ids)).items()}


async def _spending(db: AsyncSession, by_person: dict[str | None, Spent]) -> dict[str, Any]:
    total = sum((s.total for s in by_person.values()), ZERO)
    per_model: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for s in by_person.values():
        for slug, cost in s.models.items():
            per_model[slug] += cost
    who = sorted(((m, s) for m, s in by_person.items() if m), key=lambda x: -x[1].total)
    top = who[:TOP]
    who_is = await people.by_ids(db, {m for m, _ in top})
    known = {m.slug: m.display_name for m in await model_catalog.every(db)}
    models = sorted(per_model.items(), key=lambda x: -x[1])[:TOP]
    gone = by_person.get(None, Spent())

    def payer(kind: str) -> float:
        return float(sum((getattr(s, kind) for m, s in by_person.items() if m), ZERO))

    return {
        "days": DAYS,
        "total_usd": float(total),
        "people": [
            {"id": m, "name": (p.display_name or p.email) if (p := who_is.get(m)) else "（已移除）",
             "email": p.email if p else None, "cost_usd": float(s.total),
             "percent": _share(s.total, total), "service": s.service > s.personal + s.group}
            for m, s in top
        ],
        "people_count": len(who),
        "people_rest_usd": float(total - sum((s.total for _, s in top), ZERO)),
        "models": [
            {"slug": slug, "name": known.get(slug, slug), "cost_usd": float(c), "percent": _share(c, total)}
            for slug, c in models
        ],
        "models_count": len(per_model),
        "models_rest_usd": float(total - sum((c for _, c in models), ZERO)),
        "payers": {
            "personal_usd": payer("personal"), "group_usd": payer("group"),
            "service_usd": payer("service"), "removed_usd": float(gone.total),
        },
    }


async def _suppliers(db: AsyncSession) -> list[dict[str, Any]]:
    keep = ("id", "name", "amount_usd", "spent_usd", "percent", "runs_out_on", "end_date")
    return [{k: s[k] for k in keep} for s in await suppliers.money(db) if s["enabled"]]


def _soon(s: dict[str, Any], today: date) -> str | None:
    if (s["percent"] or 0) >= CLOSE:
        return f"已用 {s['percent']}%"
    if s["end_date"] and (left := (date.fromisoformat(s["end_date"]) - today).days) <= 30:
        return f"{max(left, 0)} 天後到期" if left >= 0 else "已經到期"
    return None


async def _attention(db: AsyncSession, bought: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Empty when there is nothing to do."""
    out: list[dict[str, Any]] = []
    stopped = [a for a in await allocations.exceptions(db) if a.status.value != "active"]
    names = await _names(db, {a.member_id for a in stopped if a.member_id})
    models = {m.slug: m for m in await model_catalog.every(db)}
    for a in stopped:
        name = models[a.resource_model].display_name if a.resource_model in models else a.resource_model
        out.append({
            "kind": "stopped", "to": f"/admin/member/{a.member_id}", "allocation_id": a.id,
            "title": f"{names.get(a.member_id or '', a.subject_snapshot)} 不能使用 {name}",
            "detail": "短時間用量暴增，先前由系統擋下" if a.status.value == "quarantined" else "已被暫停",
            "status": a.status.value,
        })
    for slug in await budget_gate.unpriced_models(db):
        out.append({"kind": "unpriced", "to": "/admin/model/prices",
                    "title": f"{models[slug].display_name} 還沒有定價", "detail": "花費會算成 0，額度開始後會被拒絕"})
    keys = await model_access.ModelAccessService(db).get_providers_with_active_credentials()
    for m in models.values():
        if m.status == "active" and not model_access.has_key(m, keys):
            out.append({"kind": "unreachable", "to": "/admin/model",
                        "title": f"{m.display_name} 目前沒人能用", "detail": "接到的供應商金鑰已停用或不存在"})
    today = spending.local_day_start(spending.utcnow()).date()
    for s in bought:
        if why := _soon(s, today):
            out.append({"kind": "supplier", "to": "/admin/providers", "title": f"供應商 {s['name']} {why}",
                        "detail": "可以把模型切換到別家，或準備下一筆採購"})
    return out


async def overview(db: AsyncSession) -> dict[str, Any]:
    now = spending.utcnow()
    cfg = await budget.get_config(db)
    bought = await _suppliers(db)
    everyone = (await money(db))["members"].values()
    refused = await usage.refused_for_quota(db, now - timedelta(days=7))
    return {
        "budget": await budget.overview(db, cfg) if cfg else None,
        "period": {"start": cfg.start_date, "end": cfg.end_date, "enforce": cfg.enforce} if cfg else None,
        "suppliers": bought,
        "attention": await _attention(db, bought),
        "people_near_limit": {
            "used_up": sum(1 for p in everyone if (p["percent"] or 0) >= 100),
            "close": sum(1 for p in everyone if CLOSE <= (p["percent"] or 0) < 100),
        },
        "refused_7d": {"people": refused[0], "calls": refused[1]},
        "spending": await _spending(db, await usage.spent_by_person(db, now - timedelta(days=DAYS))),
    }


async def money(db: AsyncSession) -> dict[str, Any]:
    """This month for everyone: used, quota, and what they use most."""
    now = spending.utcnow()
    quotas = await budget_gate.month_quotas(db)
    month = await usage.spent_by_person(db, spending.local_month_start(now))
    recent = await usage.spent_by_person(db, now - timedelta(days=DAYS))
    names = {m.slug: m.display_name for m in await model_catalog.every(db)}
    out: dict[str, Any] = {}
    for member_id in quotas.by_member.keys() | {m for m in (*month, *recent) if m}:
        s, r = month.get(member_id, Spent()), recent.get(member_id, Spent())
        size = quotas.by_member.get(member_id)
        favourite = max(r.models, key=lambda m: r.models[m], default=None)
        out[member_id] = {
            "month_usd": float(s.total), "personal_usd": float(s.personal),
            "group_usd": float(s.group), "service_usd": float(s.service),
            "recent_usd": float(r.total),
            "quota_usd": float(size) if size else None,
            "percent": int(s.personal * 100 / size) if size else None,
            "top_model": names.get(favourite, favourite) if favourite else None,
            "last_used_at": pricing._aware(r.last_used_at).isoformat() if r.last_used_at else None,
        }
    return {
        "enforced": quotas.enforced,
        "starts_on": quotas.starts_on.isoformat() if quotas.starts_on else None,
        "base_usd": float(quotas.base) if quotas.base else None,
        "members": out,
    }


async def person(db: AsyncSession, member_id: str) -> dict[str, Any]:
    """One member: where this month went, and what is set apart from everybody else."""
    month = await usage.spent_by_person(db, spending.local_month_start(spending.utcnow()))
    models = {m.slug: m.display_name for m in await model_catalog.every(db)}
    spent = month.get(member_id, Spent())
    return {
        "models": [
            {"slug": slug, "name": models.get(slug, slug), "cost_usd": float(c),
             "percent": _share(c, spent.total)}
            for slug, c in sorted(spent.models.items(), key=lambda x: -x[1])
        ],
        "sources": (await budget_gate.quota(db, member_id))["sources"],
        "extras": [t for t in await budget_gate.month_topups(db) if t["member_id"] == member_id],
        "exceptions": [
            {"id": a.id, "model": models.get(a.resource_model, a.resource_model),
             "status": a.status.value, "service": a.is_service_allocation}
            for a in await allocations.exceptions(db)
            if a.member_id == member_id
        ],
    }
