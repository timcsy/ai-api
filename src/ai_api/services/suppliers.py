"""Suppliers, their models, and which of them stands behind a catalogue name (spec 070).

The only place that writes `ModelCatalog.supplier_model_id` (and, so that the previous
version of the program can still be rolled back to, the pin next to it).
"""
from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from ulid import ULID

from ai_api.auth import audit
from ai_api.models import (
    ActorType,
    AuditEventType,
    AuthAuditLog,
    DefaultAccess,
    ModelCatalog,
    PriceList,
    ProviderCredential,
    ProviderCredentialStatus,
    Supplier,
    SupplierModel,
)
from ai_api.observability.logging import redact_string
from ai_api.proxy import upstream
from ai_api.proxy.preflight import Route, route_via
from ai_api.services import (
    budget,
    budget_gate,
    litellm_registry,
    model_test,
    pricing,
    responses_support,
    spending,
)
from ai_api.services.model_kind import model_kind
from ai_api.services.provider_credentials import ProviderUnavailableError
from ai_api.services.usage import spent_at_supplier, spent_by_model

logger = logging.getLogger(__name__)

ZERO = Decimal(0)
PACE_DAYS = 7
USED_STEPS = (80, 95, 100)  # percent of the amount
END_STEPS = (0, 7, 30)  # days left


class RefusedError(Exception):
    """Would leave a model without a working supplier or price. The text is for admins."""


async def _record(db: AsyncSession, event: AuditEventType, target: tuple[str, str], **details: Any) -> None:
    await audit.record(
        db, event_type=event, actor_type=ActorType.admin,
        target_type=target[0], target_id=target[1], details=details,
    )


# --- money ------------------------------------------------------------------


def _usd(amount: Decimal, currency: str, rate: Decimal) -> Decimal:
    return amount if currency == "USD" else amount / rate


async def total(db: AsyncSession, currency: str, rate: Decimal) -> Decimal | None:
    """What the enabled suppliers were paid, in the budget's currency; None → nobody
    has an amount, so the budget keeps its own number."""
    rows = list(
        await db.scalars(select(Supplier).where(Supplier.enabled, Supplier.amount.is_not(None)))
    )
    if not rows:
        return None
    usd = sum((_usd(Decimal(s.amount or 0), s.currency, rate) for s in rows), ZERO)
    if all(s.currency == currency for s in rows):  # no detour that rounds
        return sum((Decimal(s.amount or 0) for s in rows), ZERO)
    return (usd if currency == "USD" else usd * rate).quantize(Decimal("0.01"))


async def period(db: AsyncSession) -> tuple[date, date] | None:
    """From the first to the last day of what the total adds up; None → the budget
    keeps its own dates, because none are given or they make no usable period."""
    counted = (Supplier.enabled, Supplier.amount.is_not(None))
    start = await db.scalar(select(func.min(Supplier.start_date)).where(*counted))
    end = await db.scalar(select(func.max(Supplier.end_date)).where(*counted))
    if start is None or end is None or not budget.usable_period(start, end):
        return None
    return start, end


async def _changed(db: AsyncSession) -> None:
    """The annual budget follows, and so do the limits in force."""
    cfg = await budget.get_config(db)
    if cfg is not None and budget.follow(
        cfg, await total(db, cfg.currency, cfg.twd_per_usd), await period(db)
    ):
        await db.commit()
        await budget.record_day(db, cfg)
    await db.commit()
    budget_gate.reset_cache()


async def _spending(db: AsyncSession, s: Supplier) -> dict[str, Any]:
    now = spending.utcnow()
    today = spending.local_day_start(now).date()
    since = spending.local_midnight(s.start_date) if s.start_date else None
    spent, _ = await spent_at_supplier(db, s.id, since, now)
    out: dict[str, Any] = {
        "amount_usd": None, "spent_usd": float(spent), "percent": None, "runs_out_on": None,
    }
    if s.amount is None:
        return out
    amount = _usd(Decimal(s.amount), s.currency, await pricing.twd_per_usd(db))
    out["amount_usd"] = float(round(amount, 2))
    out["percent"] = int(spent * 100 / amount)
    if spent >= amount:
        return {**out, "runs_out_on": today.isoformat()}
    recent, first = await spent_at_supplier(db, s.id, now - timedelta(days=PACE_DAYS), now)
    if recent and first:
        days = max(Decimal((now - pricing._aware(first)).total_seconds()) / 86400, Decimal(1))
        left = (amount - spent) / (recent / days)
        if left < 3650:
            out["runs_out_on"] = (today + timedelta(days=int(left))).isoformat()
    return out


# --- reading ----------------------------------------------------------------


def _num(v: Decimal | None) -> float | None:
    return None if v is None else float(v)


def _day(v: date | None) -> str | None:
    return None if v is None else v.isoformat()


def _name(upstream_model: str) -> str:
    return upstream_model.split("/", 1)[-1]


async def _names_by_source(db: AsyncSession) -> dict[str, list[str]]:
    rows = await db.execute(
        select(ModelCatalog.supplier_model_id, ModelCatalog.display_name)
        .where(ModelCatalog.supplier_model_id.is_not(None))
        .order_by(ModelCatalog.display_name)
    )
    out: dict[str, list[str]] = defaultdict(list)
    for source, name in rows:
        out[source].append(name)
    return out


async def _every(db: AsyncSession) -> list[Supplier]:
    return list(await db.scalars(select(Supplier).order_by(Supplier.created_at, Supplier.id)))


async def money(db: AsyncSession) -> list[dict[str, Any]]:
    """What each was paid and how much of it is used, without its keys and models."""
    return [
        {
            "id": s.id, "name": s.name, "enabled": s.enabled,
            "amount": _num(s.amount), "currency": s.currency,
            "start_date": _day(s.start_date), "end_date": _day(s.end_date),
            "points_per_usd": _num(s.points_per_usd), "twd_per_point": _num(s.twd_per_point),
            **await _spending(db, s),
        }
        for s in await _every(db)
    ]


async def overview(db: AsyncSession) -> list[dict[str, Any]]:
    suppliers = await _every(db)
    keys = list(await db.scalars(select(ProviderCredential).order_by(ProviderCredential.created_at)))
    models = list(await db.scalars(select(SupplierModel).order_by(SupplierModel.upstream_model)))
    names = await _names_by_source(db)
    prices = await pricing.listed_price_map(db, spending.utcnow())
    rate = await pricing.twd_per_usd(db)

    def model(m: SupplierModel, s: Supplier) -> dict[str, Any]:
        provider, _, name = m.upstream_model.partition("/")
        price = pricing.scaled(prices.get((provider, name)), pricing.supplier_factor(s, rate))
        return {"id": m.id, "name": name, "used_by": names.get(m.id, []), "price": price}

    def key(c: ProviderCredential, s: Supplier) -> dict[str, Any]:
        return {
            "id": c.id, "label": c.label, "provider": c.provider, "status": c.status.value,
            "models": [model(m, s) for m in models if m.provider_credential_id == c.id],
        }

    return [
        {
            **m,
            "credentials": [key(c, s) for c in keys if c.supplier_id == s.id],
        }
        for s, m in zip(suppliers, await money(db), strict=True)
    ]


def _problem(s: Supplier | None, key: ProviderCredential, listed: Any, price: Any) -> str | None:
    """Why no model can be switched to it now."""
    if key.status != ProviderCredentialStatus.active:
        return "這把金鑰已停用"
    if s is not None and not s.enabled:
        return f"供應商「{s.name}」還沒啟用"
    if listed is None:
        return "這個模型還沒有公開定價，請先到「定價」補上"
    if price is None:
        return "還沒填每點多少台幣，無法計算價格"
    return None


def _times(price: dict[str, str] | None, now: dict[str, str] | None) -> float | None:
    for k in ("input_per_1k", "price_per_unit", "output_per_1k"):
        if price and now and Decimal(price.get(k) or 0) and Decimal(now.get(k) or 0):
            return round(float(Decimal(price[k]) / Decimal(now[k])), 6)
    return None


async def sources(db: AsyncSession) -> dict[str, Any]:
    """Every catalogue name, where it goes now, and where it could go."""
    now = spending.utcnow()
    prices = await pricing.listed_price_map(db, now)
    ours = await pricing.current_price_map(db, now)
    rate = await pricing.twd_per_usd(db)
    rows = (
        await db.execute(
            select(SupplierModel, ProviderCredential, Supplier)
            .join(ProviderCredential, ProviderCredential.id == SupplierModel.provider_credential_id)
            .outerjoin(Supplier, Supplier.id == ProviderCredential.supplier_id)
            .order_by(Supplier.created_at, Supplier.id, SupplierModel.upstream_model)
        )
    ).all()
    offers = []
    for m, key, s in rows:
        provider, _, name = m.upstream_model.partition("/")
        listed = prices.get((provider, name))
        price = pricing.scaled(listed, pricing.supplier_factor(s, rate))
        offers.append({
            "id": m.id, "name": name, "supplier": s.name if s else key.label, "credential_id": key.id,
            "credential": key.label, "price": price, "problem": _problem(s, key, listed, price),
        })
    spent = await spent_by_model(db, now - timedelta(days=30))
    models = list(await db.scalars(select(ModelCatalog).where(ModelCatalog.status == "active")))
    out = []
    for c in models:
        mine = pricing.price_for_slug(ours, c.provider, c.slug)
        out.append({
            "slug": c.slug, "display_name": c.display_name, "current_id": c.supplier_model_id,
            "price": mine, "spent_30d_usd": spent.get(c.slug, 0.0),
            "options": [
                {**o, "same_name": o["name"] == _name(c.slug), "times": _times(o["price"], mine)}
                for o in offers
            ],
        })
    return {"models": sorted(out, key=lambda m: (-m["spent_30d_usd"], m["slug"]))}


async def find(db: AsyncSession, kind: str, key: str) -> Any:
    """A supplier, key, supplier's model or catalogue model by its id, or None."""
    return await db.get(_KINDS[kind], key)


_KINDS: dict[str, Any] = {
    "supplier": Supplier, "key": ProviderCredential, "model": SupplierModel, "catalog": ModelCatalog,
}


# --- changing ---------------------------------------------------------------


async def _used(db: AsyncSession, supplier_id: str) -> list[ModelCatalog]:
    return list(
        await db.scalars(
            select(ModelCatalog)
            .join(SupplierModel, SupplierModel.id == ModelCatalog.supplier_model_id)
            .join(ProviderCredential, ProviderCredential.id == SupplierModel.provider_credential_id)
            .where(ProviderCredential.supplier_id == supplier_id)
        )
    )


async def create(db: AsyncSession, name: str) -> Supplier:
    now = datetime.now(UTC)
    s = Supplier(id=str(ULID()), name=name, currency="TWD", enabled=True, created_at=now, updated_at=now)
    db.add(s)
    await _flush(db, f"已經有供應商叫「{name}」")
    await update(db, s, {"name": name})
    return s


async def update(db: AsyncSession, s: Supplier, values: dict[str, Any]) -> None:
    rate = await pricing.twd_per_usd(db)
    before = pricing.supplier_factor(s, rate)
    for name, v in values.items():
        setattr(s, name, Decimal(str(v)) if isinstance(v, float) else v)
    after = pricing.supplier_factor(s, rate)
    used = await _used(db, s.id)
    names = "、".join(m.display_name for m in used)
    if used and not s.enabled:
        raise RefusedError(f"這些模型還在用它，請先切換到別家：{names}")
    if used and after is None:
        raise RefusedError(f"這些模型還在用它，價格不能留空：{names}")
    if before != after:
        for m in used:
            m.price_changed_at = datetime.now(UTC)
    s.updated_at = datetime.now(UTC)
    await _flush(db, f"已經有供應商叫「{s.name}」")
    await _record(db, AuditEventType.supplier_changed, ("supplier", s.id), name=s.name, fields=sorted(values))
    await _changed(db)


async def _flush(db: AsyncSession, taken: str) -> None:
    try:
        await db.flush()
    except IntegrityError as exc:
        raise RefusedError(taken) from exc


async def remove(db: AsyncSession, s: Supplier) -> None:
    if await db.scalar(select(ProviderCredential.id).where(ProviderCredential.supplier_id == s.id).limit(1)):
        raise RefusedError("底下還有金鑰，請先把金鑰移到別的供應商")
    await db.delete(s)
    await _record(db, AuditEventType.supplier_changed, ("supplier", s.id), name=s.name, removed=True)
    await db.flush()
    await _changed(db)


async def move_key(db: AsyncSession, key: ProviderCredential, to: Supplier) -> None:
    in_use = await db.scalar(
        select(ModelCatalog.display_name)
        .join(SupplierModel, SupplierModel.id == ModelCatalog.supplier_model_id)
        .where(SupplierModel.provider_credential_id == key.id)
        .limit(1)
    )
    if in_use:
        raise RefusedError(f"「{in_use}」還在用這把金鑰，請先切換到別家")
    key.supplier_id = to.id
    await _record(db, AuditEventType.supplier_changed, ("supplier", to.id), name=to.name, key=key.label)
    await db.flush()


async def available(key: ProviderCredential) -> list[str] | None:
    """What the supplier says this key can use; None → it has no way to ask."""
    if key.provider != "openai":
        return None
    from ai_api.services.crypto import decrypt_str

    url = (key.base_url or "https://api.openai.com/v1").rstrip("/") + "/models"
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.get(url, headers={"Authorization": f"Bearer {decrypt_str(key.enc_key)}"})
            r.raise_for_status()
            return sorted({str(m["id"]) for m in r.json()["data"]})
    except Exception as exc:
        logger.warning("could not list models of %s: %s", key.label, type(exc).__name__)
        raise RefusedError("供應商沒有回傳模型清單，請直接輸入名稱") from exc


async def _ensure_price(db: AsyncSession, provider: str, name: str) -> None:
    """The public price: LiteLLM's list, else what we have for the same model elsewhere."""
    now = datetime.now(UTC)
    if await pricing.lookup_price_for_call(db, provider=provider, model=name, call_time=now):
        return
    latest = await litellm_registry.fetch_latest() or litellm_registry.bundled()
    for key in (f"{provider}/{name}", name):
        entry = latest.get(key)
        found = litellm_registry.price_from_entry(entry) if entry else None
        if entry and found and found.get("input_per_1k") is not None:
            await pricing.create_version(
                db, provider=provider, model=name, effective_from=now,
                input_per_1k=found["input_per_1k"] or "0", output_per_1k=found.get("output_per_1k") or "0",
                cached_input_per_1k=found.get("cached_input_per_1k"),
                price_unit=found.get("price_unit"), price_per_unit=found.get("price_per_unit"),
                surcharge=litellm_registry.surcharge_from_entry(entry), source_note="LiteLLM",
            )
            return
    twin = await db.scalar(
        select(PriceList)
        .where(PriceList.model == name, PriceList.effective_from <= now)
        .order_by(PriceList.effective_from.desc())
        .limit(1)
    )
    if twin is not None:
        await pricing.create_version(
            db, provider=provider, model=name, effective_from=now,
            input_per_1k=twin.input_per_1k_tokens_usd, output_per_1k=twin.output_per_1k_tokens_usd,
            cached_input_per_1k=twin.cached_input_per_1k_tokens_usd, price_unit=twin.price_unit,
            price_per_unit=twin.price_per_unit_usd, surcharge=twin.surcharge,
            source_note=f"同 {twin.provider}/{name}",
        )


async def _model(db: AsyncSession, credential_id: str, upstream_model: str) -> SupplierModel:
    found = await db.scalar(
        select(SupplierModel).where(
            SupplierModel.provider_credential_id == credential_id, SupplierModel.upstream_model == upstream_model
        )
    )
    if found is None:
        found = SupplierModel(
            id=str(ULID()), provider_credential_id=credential_id, upstream_model=upstream_model,
            created_at=datetime.now(UTC),
        )
        db.add(found)
        await db.flush()
    return found


async def add_model(db: AsyncSession, key: ProviderCredential, name: str) -> SupplierModel:
    name = name.strip().removeprefix(f"{key.provider}/")
    await _ensure_price(db, key.provider, name)
    found = await _model(db, key.id, f"{key.provider}/{name}")
    await _record(db, AuditEventType.supplier_changed, ("supplier_model", found.id),
                  key=key.label, added=found.upstream_model)
    return found


async def remove_model(db: AsyncSession, m: SupplierModel) -> None:
    used = (await _names_by_source(db)).get(m.id)
    if used:
        raise RefusedError(f"還在用它，請先切換到別家：{'、'.join(used)}")
    await db.delete(m)
    await _record(db, AuditEventType.supplier_changed, ("supplier_model", m.id), removed=m.upstream_model)


async def set_source(db: AsyncSession, model: ModelCatalog, source: SupplierModel | None) -> None:
    now = datetime.now(UTC)
    before = pricing.price_for_slug(await pricing.current_price_map(db, now), model.provider, model.slug)
    old = model.supplier_model_id
    model.supplier_model_id = source.id if source else None
    model.provider_credential_id = source.provider_credential_id if source else None
    model.updated_at = now
    await db.flush()
    after = pricing.price_for_slug(await pricing.current_price_map(db, now), model.provider, model.slug)
    if before is not None and _comparable(before) != _comparable(after):
        model.price_changed_at = now
    await _record(db, AuditEventType.model_source_changed, ("model_catalog", model.slug),
                  previous=old, source=source.id if source else None,
                  upstream_model=source.upstream_model if source else None)
    budget_gate.reset_cache()


def _comparable(price: dict[str, str] | None) -> dict[str, Any]:
    return {k: Decimal(v) if k in pricing._PRICES else v for k, v in (price or {}).items()}


async def pin(db: AsyncSession, model: ModelCatalog, credential: ProviderCredential | None) -> None:
    """The model's own name at one key of its own kind of provider."""
    if credential is None:
        return await set_source(db, model, None)
    name = model.slug if "/" in model.slug else f"{model.provider}/{model.slug}"
    await set_source(db, model, await _model(db, credential.id, name))


def is_paid_test(model: ModelCatalog) -> bool:
    recipe = model_test.RECIPES.get(model_kind(model))
    return recipe is not None and recipe.billable


async def _try(model: ModelCatalog, route: Route) -> str | None:
    """One small real call as our users would make it; the error, or None."""
    common: dict[str, Any] = {
        "model": route.upstream_model,
        "api_key": route.resolved.api_key,
        "api_base": route.resolved.base_url,
        "api_version": (route.resolved.extra_config or {}).get("api_version"),
    }
    recipe = model_test.RECIPES.get(model_kind(model))
    try:
        if recipe is not None:
            await recipe.call(common)
        if responses_support.get_support(model.capabilities)["state"] == "available":
            await upstream.aresponses(input="ping", max_output_tokens=16, **common)
    except Exception as exc:
        text = str(exc).replace(route.resolved.api_key, "***")
        return redact_string(text)[:500] or type(exc).__name__
    return None


async def switch(db: AsyncSession, model: ModelCatalog, source: SupplierModel, *, paid_ok: bool) -> dict[str, Any]:
    """Only after the new place has answered. Never raises for what is wrong there."""
    refused = await _answers(db, model, source, paid_ok=paid_ok)
    if refused is None:
        await set_source(db, model, source)
    return refused or {"ok": True}


async def publish(db: AsyncSession, source: SupplierModel, name: str, *, paid_ok: bool) -> dict[str, Any]:
    """Offer a supplier's model under a name of ours, once it has answered."""
    provider, _, bare = source.upstream_model.partition("/")
    slug = source.upstream_model.lower()
    for m in await db.scalars(select(ModelCatalog)):
        if _name(m.slug) == _name(slug):
            return {"ok": False, "message": f"已經有「{m.display_name}」用這個名稱；要換供應商請在它那一列切換"}
    meta = litellm_registry.lookup(source.upstream_model) or litellm_registry.lookup(bare) or {}
    now = datetime.now(UTC)
    model = ModelCatalog(
        slug=slug, provider=provider, display_name=name, family="general", description="",
        modality_input=meta.get("modality_input", ["text"]),
        modality_output=meta.get("modality_output", ["text"]),
        capabilities=meta.get("capabilities", ["chat"]),
        context_window=meta.get("context_window", 0), cost_tier="medium",
        recommended_for=[], tags=[], example_request={}, status="active",
        default_access=DefaultAccess.open, allowed_groups=[], denied_groups=[],
        self_service_enabled=True, created_at=now, updated_at=now,
    )
    if refused := await _answers(db, model, source, paid_ok=paid_ok):
        return refused
    db.add(model)
    await db.flush()
    await set_source(db, model, source)
    return {"ok": True, "slug": slug}


async def _answers(
    db: AsyncSession, model: ModelCatalog, source: SupplierModel, *, paid_ok: bool
) -> dict[str, Any] | None:
    """None when calls can go there; otherwise what to tell the admin."""
    key = await db.get(ProviderCredential, source.provider_credential_id)
    if key is None:
        return {"ok": False, "message": "這把金鑰已經不在了"}
    supplier = await db.get(Supplier, key.supplier_id) if key.supplier_id else None
    provider, _, name = source.upstream_model.partition("/")
    listed = (await pricing.listed_price_map(db, spending.utcnow())).get((provider, name))
    price = pricing.scaled(listed, pricing.supplier_factor(supplier, await pricing.twd_per_usd(db)))
    if problem := _problem(supplier, key, listed, price):
        return {"ok": False, "message": problem}
    if is_paid_test(model) and not paid_ok:
        return {"ok": False, "needs_confirmation": True}
    try:
        route = await route_via(db, source.id)
        error = await _try(model, route) if route else "找不到這個模型"
    except ProviderUnavailableError:
        error = "這把金鑰已停用"
    return None if error is None else {"ok": False, "message": error}


# --- reminders --------------------------------------------------------------


async def _told(db: AsyncSession, s: Supplier) -> Sequence[dict[str, Any]]:
    rows = await db.scalars(
        select(AuthAuditLog.details).where(
            AuthAuditLog.event_type == AuditEventType.supplier_alert, AuthAuditLog.target_id == s.id
        )
    )
    return [d for d in rows if d]


async def alert(db: AsyncSession) -> None:
    """Admins hear once per step, and again when the amount or the end date changes."""
    today = spending.local_day_start(spending.utcnow()).date()
    for s in list(await db.scalars(select(Supplier).where(Supplier.enabled))):
        steps: list[tuple[str, int, str]] = []
        percent = (await _spending(db, s))["percent"]
        if percent is not None and (step := max((x for x in USED_STEPS if percent >= x), default=0)):
            steps.append(("used", step, str(s.amount)))
        if s.end_date is not None:
            left = (s.end_date - today).days
            day = next((x for x in END_STEPS if left <= x), None)
            if day is not None:
                steps.append(("ends", day, str(s.end_date)))
        told = await _told(db, s)
        for kind, step, of in steps:
            before = [d["step"] for d in told if (d["kind"], d["of"]) == (kind, of)]
            if any(b >= step if kind == "used" else b <= step for b in before):
                continue
            await audit.record(
                db, event_type=AuditEventType.supplier_alert, actor_type=ActorType.system,
                target_type="supplier", target_id=s.id,
                details={"name": s.name, "kind": kind, "step": step, "of": of},
            )
        await db.commit()


