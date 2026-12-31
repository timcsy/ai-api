"""Pricing service: point-in-time lookup + cost calculation + admin maintenance."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from ulid import ULID

from ai_api.auth.audit import record as audit_record
from ai_api.models import (
    ActorType,
    AuditEventType,
    ModelCatalog,
    PriceList,
    ProviderCredential,
    ProviderCredentialStatus,
    Supplier,
    SupplierModel,
)
from ai_api.org_scope import whole_platform
from ai_api.services import litellm_registry


@dataclass(frozen=True)
class Price:
    input_per_1k: Decimal
    output_per_1k: Decimal
    provider: str
    model: str
    effective_from: datetime
    cached_input_per_1k: Decimal | None = None
    # Phase 29 ②: non-token unit price. price_unit NULL ⇒ token billing.
    price_unit: str | None = None
    price_per_unit: Decimal | None = None
    surcharge: dict[str, Any] | None = None  # see PriceList


async def lookup_price_for_call(
    db: AsyncSession, *, provider: str, model: str, call_time: datetime
) -> Price | None:
    """Return the PriceList row in effect at `call_time`, else None."""
    stmt = (
        select(PriceList)
        .where(
            PriceList.provider == provider,
            PriceList.model == model,
            PriceList.effective_from <= call_time,
        )
        .order_by(PriceList.effective_from.desc())
        .limit(1)
    )
    row = (await db.execute(stmt)).scalar_one_or_none()
    if row is None:
        return None
    return Price(
        input_per_1k=row.input_per_1k_tokens_usd,
        output_per_1k=row.output_per_1k_tokens_usd,
        provider=row.provider,
        model=row.model,
        effective_from=row.effective_from,
        cached_input_per_1k=row.cached_input_per_1k_tokens_usd,
        price_unit=row.price_unit,
        price_per_unit=row.price_per_unit_usd,
        surcharge=row.surcharge,
    )


DEFAULT_TWD_PER_USD = Decimal(32)  # until an admin sets the rate


async def twd_per_usd(db: AsyncSession) -> Decimal:
    from ai_api.services import budget_gate  # which needs prices itself

    rate = await budget_gate.twd_per_usd(db)
    return DEFAULT_TWD_PER_USD if rate is None else Decimal(str(rate))


def supplier_factor(supplier: Supplier | None, rate: Decimal) -> Decimal | None:
    """What a supplier charges for a public dollar; None → its price is not complete."""
    if supplier is None or supplier.points_per_usd is None:
        return Decimal(1)
    if supplier.twd_per_point is None:
        return None
    return Decimal(supplier.points_per_usd) * Decimal(supplier.twd_per_point) / rate


def _times(price: Decimal, factor: Decimal) -> Decimal:
    return price if factor == 1 else price * factor


@dataclass(frozen=True)
class Billing:
    """Whose price a call has and who is paid: that of the model it really went to."""

    provider: str
    model: str
    factor: Decimal | None = Decimal(1)
    supplier_id: str | None = None

    async def price(self, db: AsyncSession, call_time: datetime) -> Price | None:
        listed = await lookup_price_for_call(
            db, provider=self.provider, model=self.model, call_time=call_time
        )
        if listed is None or self.factor is None:
            return None
        cached, unit = listed.cached_input_per_1k, listed.price_per_unit
        return replace(
            listed,
            input_per_1k=_times(listed.input_per_1k, self.factor),
            output_per_1k=_times(listed.output_per_1k, self.factor),
            cached_input_per_1k=None if cached is None else _times(cached, self.factor),
            price_per_unit=None if unit is None else _times(unit, self.factor),
        )


async def billing_for(db: AsyncSession, supplier_id: str | None, upstream_model: str) -> Billing:
    supplier = await db.get(Supplier, supplier_id) if supplier_id else None
    points = supplier is not None and supplier.points_per_usd is not None
    rate = await twd_per_usd(db) if points else DEFAULT_TWD_PER_USD
    provider, _, model = upstream_model.partition("/")
    return Billing(provider, model, supplier_factor(supplier, rate), supplier_id)


def billable(usage: dict[str, Any]) -> dict[str, int | None]:
    """The token counts that decide the price, from either kind of usage report."""
    details = usage.get("input_tokens_details") or usage.get("prompt_tokens_details") or {}

    def first(of: dict[str, Any], *names: str) -> int | None:
        return next((of[n] for n in names if of.get(n) is not None), None)

    return {
        "prompt_tokens": first(usage, "prompt_tokens", "input_tokens"),
        "completion_tokens": first(usage, "completion_tokens", "output_tokens"),
        "cached_tokens": first(details, "cached_tokens"),
        "cache_write_tokens": first(details, "cache_write_tokens", "cache_creation_tokens"),
    }


def calculate_cost(
    *,
    price: Price | None,
    prompt_tokens: int | None,
    completion_tokens: int | None,
    cached_tokens: int | None = None,
    cache_write_tokens: int | None = None,
) -> Decimal | None:
    """Compute USD cost. Returns None when no price is available.

    `prompt_tokens` includes `cached_tokens` and `cache_write_tokens`; cached input
    is billed at the discounted `cached_input_per_1k` when defined, else at the full
    input price. `completion_tokens` already includes any reasoning tokens (not added
    again). `price.surcharge` says when the provider charges more than listed.
    """
    if price is None:
        return None
    pt = Decimal(prompt_tokens or 0)
    cached = min(Decimal(cached_tokens or 0), pt)  # defensive: never more than sent
    written = min(Decimal(cache_write_tokens or 0), pt - cached)
    more = price.surcharge or {}
    long = more.get("long") or {}
    if not long or pt <= long["over"]:
        long = {}
    fresh = pt - cached - written + written * Decimal(more.get("cache_write", 1))
    cached_rate = price.cached_input_per_1k if price.cached_input_per_1k is not None else price.input_per_1k
    return (
        fresh * price.input_per_1k * Decimal(long.get("input", 1))
        + cached * cached_rate * Decimal(long.get("cached", 1))
        + Decimal(completion_tokens or 0) * price.output_per_1k * Decimal(long.get("output", 1))
    ) / Decimal(1000)


def calculate_unit_cost(quantity: int | None, price_per_unit: Decimal | None) -> Decimal:
    """Phase 29 ②: cost for a non-token metered call = quantity x per-unit price.

    Returns Decimal(0) when quantity or price is missing/zero (sustains the
    existing 'unpriced → cost 0' convention for non-token units).
    """
    if not quantity or price_per_unit is None:
        return Decimal(0)
    return Decimal(quantity) * price_per_unit


# ---------------------------------------------------------------------------
# Phase 7: price list admin (view / history / add). Reuses the same
# point-in-time selection as lookup_price_for_call; no schema change.
# ---------------------------------------------------------------------------


class DuplicateVersionError(Exception):
    """(provider, model, effective_from) already exists."""


class InvalidPriceError(ValueError):
    """Unit price negative / non-numeric, or effective_from missing tz."""


def _model_key(slug: str) -> str:
    """Billing key = catalog slug with the '<provider>/' prefix stripped,
    matching proxy/router.py's `requested_model.split('/', 1)[-1]`."""
    return slug.split("/", 1)[-1]


def _aware(dt: datetime) -> datetime:
    """Coerce naive datetimes to UTC. SQLite drops tzinfo on round-trip even for
    DateTime(timezone=True); SQL-side comparisons avoid this, but our Python-side
    selection must not crash on naive-vs-aware. (experience: datetime tz-aware)"""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def select_current_version(versions: Sequence[Any], now: datetime) -> Any | None:
    """The version in effect at `now`: latest effective_from <= now, else None.
    Pure (works on ORM rows or SimpleNamespace)."""
    now = _aware(now)
    eligible = [v for v in versions if _aware(v.effective_from) <= now]
    if not eligible:
        return None
    return max(eligible, key=lambda v: _aware(v.effective_from))


def _price_str(d: Decimal) -> str:
    return str(d)


async def list_catalog_prices(db: AsyncSession, now: datetime) -> list[dict[str, Any]]:
    """One row per catalog model with its current effective price or unpriced."""
    models = (await db.execute(select(ModelCatalog))).scalars().all()
    all_prices = (await db.execute(select(PriceList))).scalars().all()
    by_key: dict[tuple[str, str], list[PriceList]] = {}
    for p in all_prices:
        by_key.setdefault((p.provider, p.model), []).append(p)

    def _current_dict(current: Any) -> dict[str, Any] | None:
        if current is None:
            return None
        return {
            "input_per_1k": _price_str(current.input_per_1k_tokens_usd),
            "output_per_1k": _price_str(current.output_per_1k_tokens_usd),
            "cached_input_per_1k": (
                _price_str(current.cached_input_per_1k_tokens_usd)
                if current.cached_input_per_1k_tokens_usd is not None
                else None
            ),
            "price_unit": current.price_unit,
            "price_per_unit": (
                _price_str(current.price_per_unit_usd)
                if current.price_per_unit_usd is not None
                else None
            ),
            "surcharge": current.surcharge,
            "effective_from": current.effective_from.isoformat(),
        }

    rows: list[dict[str, Any]] = []
    catalog_keys: set[tuple[str, str]] = set()
    for m in models:
        key = _model_key(m.slug)
        catalog_keys.add((m.provider, key))
        current = select_current_version(by_key.get((m.provider, key), []), now)
        rows.append({
            "provider": m.provider,
            "model": key,
            "slug": m.slug,
            "display_name": m.display_name,
            "priced": current is not None,
            "current": _current_dict(current),
            "in_catalog": True,
        })
    # Orphan prices: priced (provider, model) keys with no matching catalog model
    # (e.g. freely-added or a model later removed). Surface so they aren't a dead end.
    for (provider, model), versions in by_key.items():
        if (provider, model) in catalog_keys:
            continue
        current = select_current_version(versions, now)
        rows.append({
            "provider": provider,
            "model": model,
            "slug": f"{provider}/{model}",
            "display_name": "",  # frontend shows a "不在 catalog" badge instead
            "priced": current is not None,
            "current": _current_dict(current),
            "in_catalog": False,
        })
    rows.sort(key=lambda r: (not r["in_catalog"], r["slug"]))
    return rows


PriceMap = dict[tuple[str, str], dict[str, str]]
_PRICES = ("input_per_1k", "output_per_1k", "cached_input_per_1k", "price_per_unit")


def scaled(price: dict[str, str] | None, factor: Decimal | None) -> dict[str, str] | None:
    """A public price as a supplier charges it."""
    if price is None or factor is None:
        return None
    if factor == 1:
        return price
    return {
        k: f"{(Decimal(v) * factor).normalize():f}" if k in _PRICES else v for k, v in price.items()
    }


async def current_price_map(db: AsyncSession, now: datetime) -> PriceMap:
    """(provider, model_key) of each catalogue model → what it costs us now: the price
    of the supplier's model behind it. model_key is the prefix-stripped billing key."""
    prices = await listed_price_map(db, now)
    with whole_platform():  # shows prices, never whose they are
        rows = (
            await db.execute(
                select(ModelCatalog.slug, ModelCatalog.provider, SupplierModel.upstream_model, Supplier)
                .join(SupplierModel, SupplierModel.id == ModelCatalog.supplier_model_id)
                .join(ProviderCredential, ProviderCredential.id == SupplierModel.provider_credential_id)
                .outerjoin(Supplier, Supplier.id == ProviderCredential.supplier_id)
            )
        ).all()
        # A model that names none takes any working key of its own kind.
        any_key = (
            await db.execute(
                select(ProviderCredential.provider, Supplier)
                .join(Supplier, Supplier.id == ProviderCredential.supplier_id)
                .where(ProviderCredential.status == ProviderCredentialStatus.active)
                .order_by(ProviderCredential.created_at.desc())
            )
        ).tuples().all()
        rate = await twd_per_usd(db)
    first = {provider: supplier_factor(s, rate) for provider, s in any_key}
    out = {
        key: p for key, listed in prices.items() if (p := scaled(listed, first.get(key[0], Decimal(1))))
    }
    for slug, provider, upstream_model, supplier in rows:
        at, _, name = upstream_model.partition("/")
        price = scaled(prices.get((at, name)), supplier_factor(supplier, rate))
        if price is None:
            out.pop((provider, _model_key(slug)), None)
        else:
            out[(provider, _model_key(slug))] = price
    return out


async def listed_price_map(db: AsyncSession, now: datetime) -> PriceMap:
    """The public prices in force, by kind of provider and model."""
    all_prices = (await db.execute(select(PriceList))).scalars().all()
    by_key: dict[tuple[str, str], list[PriceList]] = {}
    for p in all_prices:
        by_key.setdefault((p.provider, p.model), []).append(p)
    out: dict[tuple[str, str], dict[str, str]] = {}
    for key, versions in by_key.items():
        cur = select_current_version(versions, now)
        if cur is not None:
            entry = {
                "input_per_1k": _price_str(cur.input_per_1k_tokens_usd),
                "output_per_1k": _price_str(cur.output_per_1k_tokens_usd),
            }
            if cur.cached_input_per_1k_tokens_usd is not None:
                entry["cached_input_per_1k"] = _price_str(cur.cached_input_per_1k_tokens_usd)
            # Phase 29 ②/③: surface the non-token unit price too (page/query/…) so
            # the catalog display can show the right unit, not a fake "per-1M".
            if cur.price_unit is not None and cur.price_per_unit_usd is not None:
                entry["price_unit"] = cur.price_unit
                entry["price_per_unit"] = _price_str(cur.price_per_unit_usd)
            out[key] = entry
    return out


def price_for_slug(
    price_map: dict[tuple[str, str], dict[str, str]], provider: str, slug: str
) -> dict[str, str] | None:
    """Look up a catalog model's current price by (provider, prefix-stripped slug)."""
    return price_map.get((provider, _model_key(slug)))


async def list_history(db: AsyncSession, provider: str, model: str) -> list[dict[str, Any]]:
    """All versions for a (provider, model) key, newest first, with is_current."""
    stmt = (
        select(PriceList)
        .where(PriceList.provider == provider, PriceList.model == model)
        .order_by(PriceList.effective_from.desc())
    )
    versions = list((await db.execute(stmt)).scalars().all())
    current = select_current_version(versions, datetime.now(UTC))
    current_id = current.id if current is not None else None
    return [
        {
            "id": v.id,
            "input_per_1k": _price_str(v.input_per_1k_tokens_usd),
            "output_per_1k": _price_str(v.output_per_1k_tokens_usd),
            "cached_input_per_1k": (
                _price_str(v.cached_input_per_1k_tokens_usd)
                if v.cached_input_per_1k_tokens_usd is not None
                else None
            ),
            "price_unit": v.price_unit,
            "price_per_unit": (
                _price_str(v.price_per_unit_usd) if v.price_per_unit_usd is not None else None
            ),
            "surcharge": v.surcharge,
            "effective_from": v.effective_from.isoformat(),
            "source_note": v.source_note,
            "created_at": v.created_at.isoformat(),
            "created_by": v.created_by,
            "is_current": v.id == current_id,
        }
        for v in versions
    ]


async def create_version(
    db: AsyncSession,
    *,
    provider: str,
    model: str,
    input_per_1k: str | Decimal,
    output_per_1k: str | Decimal,
    effective_from: datetime,
    cached_input_per_1k: str | Decimal | None = None,
    price_unit: str | None = None,
    price_per_unit: str | Decimal | None = None,
    surcharge: dict[str, Any] | None = None,
    source_note: str | None = None,
    created_by: str = "admin",
) -> dict[str, Any]:
    """Append-only price version. Raises InvalidPriceError / DuplicateVersionError.

    Without a `surcharge` it takes the public one, else that of the version before:
    nobody who edits a price would notice that it is gone.
    """
    try:
        inp = Decimal(str(input_per_1k))
        outp = Decimal(str(output_per_1k))
        cached = (
            Decimal(str(cached_input_per_1k))
            if cached_input_per_1k is not None and str(cached_input_per_1k) != ""
            else None
        )
        per_unit = (
            Decimal(str(price_per_unit))
            if price_per_unit is not None and str(price_per_unit) != ""
            else None
        )
    except (InvalidOperation, ValueError) as exc:
        raise InvalidPriceError("unit price is not a valid number") from exc
    if inp < 0 or outp < 0 or (cached is not None and cached < 0) or (per_unit is not None and per_unit < 0):
        raise InvalidPriceError("unit price must be non-negative")
    if effective_from.tzinfo is None:
        effective_from = effective_from.replace(tzinfo=UTC)

    if surcharge is None and not price_unit:
        before = await lookup_price_for_call(
            db, provider=provider, model=model, call_time=effective_from
        )
        surcharge = litellm_registry.surcharge_for(f"{provider}/{model}") or (
            before.surcharge if before else None
        )

    row = PriceList(
        id=str(ULID()),
        provider=provider,
        model=model,
        input_per_1k_tokens_usd=inp,
        output_per_1k_tokens_usd=outp,
        cached_input_per_1k_tokens_usd=cached,
        price_unit=price_unit or None,
        price_per_unit_usd=per_unit,
        surcharge=surcharge,
        effective_from=effective_from,
        created_at=datetime.now(UTC),
        created_by=created_by,
        source_note=source_note,
    )
    db.add(row)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise DuplicateVersionError(
            f"price for ({provider}, {model}, {effective_from.isoformat()}) already exists"
        ) from exc

    await audit_record(
        db,
        event_type=AuditEventType.price_version_added,
        actor_type=ActorType.admin,
        actor_id=created_by,
        target_type="model",
        target_id=f"{provider}/{model}",
        details={"provider": provider, "model": model, "effective_from": effective_from.isoformat()},
    )
    current = select_current_version([row], datetime.now(UTC))
    return {
        "id": row.id,
        "input_per_1k": _price_str(row.input_per_1k_tokens_usd),
        "output_per_1k": _price_str(row.output_per_1k_tokens_usd),
        "cached_input_per_1k": (
            _price_str(row.cached_input_per_1k_tokens_usd)
            if row.cached_input_per_1k_tokens_usd is not None
            else None
        ),
        "price_unit": row.price_unit,
        "price_per_unit": (
            _price_str(row.price_per_unit_usd) if row.price_per_unit_usd is not None else None
        ),
        "surcharge": row.surcharge,
        "effective_from": row.effective_from.isoformat(),
        "source_note": row.source_note,
        "created_at": row.created_at.isoformat(),
        "created_by": row.created_by,
        "is_current": current is not None,
    }
