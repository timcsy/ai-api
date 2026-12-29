"""Member self-service endpoints (/me*)."""
from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from ai_api.api.deps import current_member, get_db_session, require_csrf
from ai_api.api.schemas import (
    AddCredentialRequest,
    AllocationRef,
    AppCredentialCreatedOut,
    AppCredentialOut,
    CreateAppCredentialRequest,
    CredentialCreatedOut,
    CredentialOut,
    ScopePatchRequest,
)
from ai_api.auth import local
from ai_api.config import get_settings
from ai_api.models import Member, MemberProvider
from ai_api.services import budget_gate, organizations
from ai_api.services.allocations import AllocationService
from ai_api.services.credentials import is_idle, key_status
from ai_api.services.groups import GroupService
from ai_api.services.records import RecordsService

router = APIRouter()


def _member_public(m: Member) -> dict[str, Any]:
    return {
        "id": m.id,
        "email": m.email,
        "provider": m.provider,
        "display_name": m.display_name,
        "status": m.status,
        "is_admin": m.is_admin,
        "is_org_admin": m.is_org_admin,
        "is_temporary": m.is_temporary,
        "expires_at": m.expires_at.isoformat() if m.expires_at else None,
        # Phase 5+: surface the canonical gateway base URL so the dashboard
        # can show the correct endpoint instead of guessing window.location.origin
        # (which on dev resolves to the Vite port, not the backend).
        "gateway_base_url": get_settings().base_url.rstrip("/"),
    }


@router.get("/me")
async def get_me(
    member: Member = Depends(current_member), db: AsyncSession = Depends(get_db_session)
) -> dict[str, Any]:
    groups = GroupService(db)
    runs = bool(await groups.managed_by(member.id)) or await groups.may_open(member) is not None
    return {
        **_member_public(member),
        "manages_groups": runs,
        "org_name": await organizations.name_if_several(db, member.org_id),
    }


@router.get("/me/exchange-rate")
async def get_exchange_rate(
    _: Member = Depends(current_member), db: AsyncSession = Depends(get_db_session)
) -> dict[str, float | None]:
    """TWD per USD from the budget settings; null until an admin sets it."""
    return {"twd_per_usd": await budget_gate.twd_per_usd(db)}


def _repr_token_prefix(a: Any) -> str | None:
    """Phase 18: an allocation has many per-device credentials. For the legacy
    single-prefix display, pick the first active one, else the first credential."""
    creds = list(a.credentials)
    if not creds:
        return None
    active = next((c for c in creds if c.revoked_at is None), None)
    prefix: str = (active or creds[0]).token_prefix
    return prefix


def _alloc_public(
    a: Any,
    price: dict[str, str] | None = None,
    display_name: str | None = None,
    agent_compatible: bool = False,
    cost_used_this_month: str | None = None,
) -> dict[str, Any]:
    return {
        "id": a.id,
        "member_id": a.member_id,
        "subject_snapshot": a.subject_snapshot,
        "resource_model": a.resource_model,
        "display_name": display_name,  # catalog display name, or null if orphan
        "status": a.status,
        "origin": a.origin,
        "quota_tokens_per_month": a.quota_tokens_per_month,
        # Phase 33 (046): monthly USD spend cap + this-month spend (Decimal as str).
        "quota_cost_usd_per_month": (
            str(a.quota_cost_usd_per_month) if a.quota_cost_usd_per_month is not None else None
        ),
        "cost_used_this_month": cost_used_this_month,
        "created_at": a.created_at.isoformat(),
        "revoked_at": a.revoked_at.isoformat() if a.revoked_at else None,
        "token_prefix": _repr_token_prefix(a),
        "price": price,  # current per-1K price of the resource_model, or null
        # Phase 27: can this model be driven via Responses (Codex/Agent)?
        "agent_compatible": agent_compatible,
    }


def _provider_of(slug: str) -> str:
    return slug.split("/", 1)[0] if "/" in slug else ""


@router.get("/me/allocations")
async def list_my_allocations(
    member: Member = Depends(current_member),
    db: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    from datetime import UTC, datetime

    from sqlalchemy import select

    from ai_api.models import ModelCatalog
    from ai_api.services import pricing, responses_support
    from ai_api.services.quota import current_month_cost

    allocations = await AllocationService(db).list(member_id=member.id)
    # Phase 33: this-month spend per allocation (cross-unit USD), for the cost cap line.
    cost_used = {a.id: str(await current_month_cost(db, a.id)) for a in allocations}
    price_map = await pricing.current_price_map(db, datetime.now(UTC))
    # slug → (display_name, capabilities) from the catalog (orphan slugs absent).
    rows = await db.execute(
        select(ModelCatalog.slug, ModelCatalog.display_name, ModelCatalog.capabilities)
    )
    name_map: dict[str, str] = {}
    agent_map: dict[str, bool] = {}
    for slug, display_name, caps in rows.all():
        name_map[slug] = display_name
        # Phase 27: agent-compatible = the model can be driven via Responses (Codex).
        agent_map[slug] = responses_support.get_support(caps or [])["state"] == "available"
    return [
        _alloc_public(
            a,
            pricing.price_for_slug(price_map, _provider_of(a.resource_model), a.resource_model),
            name_map.get(a.resource_model),
            agent_map.get(a.resource_model, False),
            cost_used_this_month=cost_used.get(a.id),
        )
        for a in allocations
    ]


def _summary_dict(row: Any, has_unpriced: bool) -> dict[str, Any]:
    if row is None:
        return {
            "total_tokens": 0, "prompt_tokens": 0, "completion_tokens": 0,
            "reasoning_tokens": 0, "cached_tokens": 0,
            "total_cost_usd": 0.0, "call_count": 0, "has_unpriced": False,
        }
    return {
        "total_tokens": row.total_tokens,
        "prompt_tokens": row.prompt_tokens,
        "completion_tokens": row.completion_tokens,
        "reasoning_tokens": row.reasoning_tokens,
        "cached_tokens": row.cached_tokens,
        "total_cost_usd": float(row.total_cost_usd),
        "call_count": row.call_count,
        "has_unpriced": has_unpriced,
    }


@router.get("/me/usage")
async def get_my_usage(
    from_: datetime | None = Query(default=None, alias="from"),
    to: datetime | None = Query(default=None),
    group_by: Literal["model", "allocation"] | None = Query(default=None),
    member: Member = Depends(current_member),
    db: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """This member's own usage, strictly scoped to them (Phase 018).

    Default range = current month (UTC). `group_by` adds a per-model / per-
    allocation breakdown. Range/scope come from the session — there is no
    parameter to view another member's usage.
    """
    from ai_api.api.usage import _validate_range
    from ai_api.services.usage import aggregate_usage, count_unpriced_calls

    now = datetime.now(UTC)
    to = to or now
    from_ = from_ or now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    _validate_range(from_, to)

    summary_rows = await aggregate_usage(
        db, group_by="member", from_=from_, to=to, member_id=member.id
    )
    unpriced = await count_unpriced_calls(db, member_id=member.id, from_=from_, to=to)
    result: dict[str, Any] = {
        "from": from_.isoformat(),
        "to": to.isoformat(),
        "summary": _summary_dict(summary_rows[0] if summary_rows else None, unpriced > 0),
    }
    if group_by is not None:
        items = await aggregate_usage(
            db, group_by=group_by, from_=from_, to=to, member_id=member.id
        )
        result["breakdown"] = [
            {
                "group_key": it.group_key,
                "display_name": it.display_name,
                "total_tokens": it.total_tokens,
                "prompt_tokens": it.prompt_tokens,
                "completion_tokens": it.completion_tokens,
                "reasoning_tokens": it.reasoning_tokens,
                "cached_tokens": it.cached_tokens,
                "total_cost_usd": float(it.total_cost_usd),
                "call_count": it.call_count,
            }
            for it in items
        ]
    return result


@router.get("/me/spending")
async def get_my_spending(
    member: Member = Depends(current_member),
    db: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Spec 058: this member's cost today / this month (Taiwan time), by model."""
    from ai_api.services.spending import member_spending

    return await member_spending(db, member.id)


class TopupIn(BaseModel):
    percent: int | None = Field(default=None, gt=0, le=10_000)
    amount_usd: float | None = Field(default=None, gt=0, lt=1e6)  # pages opened before spec 062
    purpose: str = Field(min_length=5, max_length=200)

    @model_validator(mode="after")
    def _one_of(self) -> TopupIn:
        if (self.percent is None) == (self.amount_usd is None):
            raise ValueError("percent 與 amount_usd 擇一")
        return self


@router.post("/me/budget/topups", status_code=201, dependencies=[Depends(require_csrf)])
async def add_my_topup(
    body: TopupIn,
    member: Member = Depends(current_member),
    db: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """More quota for this month, no approval needed."""
    try:
        return await budget_gate.add_topup(
            db,
            member.id,
            body.purpose.strip(),
            percent=body.percent,
            amount=None if body.amount_usd is None else Decimal(str(body.amount_usd)),
        )
    except budget_gate.TopupUnavailableError as exc:
        raise HTTPException(
            409, detail={"error": {"code": "topup_unavailable", "message": str(exc)}}
        ) from exc


@router.get("/me/usage/timeseries")
async def get_my_usage_timeseries(
    from_: datetime | None = Query(default=None, alias="from"),
    to: datetime | None = Query(default=None),
    member: Member = Depends(current_member),
    db: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Phase 17: this member's own daily usage timeseries (all their allocations
    summed per day), for the member dashboard charts.

    Scope comes ENTIRELY from the session (`member`). There is no member /
    allocation parameter — a member cannot view anyone else's data (FR-002).
    """
    from ai_api.api.usage import _validate_range
    from ai_api.services.usage import usage_timeseries

    now = datetime.now(UTC)
    to = to or now
    from_ = from_ or now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    _validate_range(from_, to)

    points = await usage_timeseries(
        db, member_id=member.id, bucket="day", from_=from_, to=to
    )
    return {
        "from": from_.isoformat(),
        "to": to.isoformat(),
        "bucket": "day",
        "points": [
            {
                "ts": p.ts.isoformat() if hasattr(p.ts, "isoformat") else str(p.ts),
                "tokens": p.tokens,
                "cost_usd": float(p.cost_usd),
                "call_count": p.call_count,
            }
            for p in points
        ],
    }


@router.get("/me/models")
async def list_my_models(
    member: Member = Depends(current_member),
    db: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    """Every model I can use right now, with any of my keys (spec 061)."""
    from sqlalchemy import select

    from ai_api.models import ModelCatalog
    from ai_api.services import model_kind, responses_support
    from ai_api.services.access import AccessService

    entries = await AccessService(db).models_for(member.id)
    rows = await db.execute(select(ModelCatalog).where(ModelCatalog.slug.in_(entries)))
    catalog = {m.slug: m for m in rows.scalars()}
    out = []
    for slug, entry in entries.items():
        m = catalog.get(slug)
        support = responses_support.get_support(m.capabilities or [])["state"] if m else "unknown"
        out.append(
            {
                "slug": slug,
                "display_name": m.display_name if m else slug,
                "kind": model_kind.model_kind(m) if m else "unknown",
                "supports_responses": support == "available",
                "allocation_id": entry.id if entry else None,
            }
        )
    return out


@router.get("/me/estimates")
async def my_estimates(
    member: Member = Depends(current_member),
    db: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """An ordinary day of my own work on each model I can use (spec 062)."""
    from ai_api.services import budget_gate, catalog_estimates

    return await catalog_estimates.for_member(
        db, member.id, position=await budget_gate.position(db, member.id),
        twd_per_usd=await budget_gate.twd_per_usd(db),
    )


@router.get("/me/claimable-models")
async def list_claimable_models(
    member: Member = Depends(current_member),
    db: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    """Self-service-opened models visible to this member, with claim state."""
    from ai_api.services.self_service import SelfServiceService

    return await SelfServiceService(db).list_claimable(member)


class ClaimRequest(BaseModel):
    model: str


_CLAIM_STATUS = {
    "not_found": status.HTTP_404_NOT_FOUND,
    "model_forbidden": status.HTTP_403_FORBIDDEN,
    "model_not_self_service": status.HTTP_403_FORBIDDEN,
    "member_inactive": status.HTTP_403_FORBIDDEN,
    "reclaim_locked": status.HTTP_403_FORBIDDEN,
}


@router.post("/me/allocations", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_csrf)])
async def claim_allocation(
    payload: ClaimRequest,
    member: Member = Depends(current_member),
    db: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    from ai_api.services.self_service import ClaimError, SelfServiceService

    svc = SelfServiceService(db)
    try:
        created = await svc.claim(member, payload.model)
    except ClaimError as exc:
        if exc.reason == "already_claimed":
            existing = await svc.existing_active(member.id, payload.model)
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "error": {"code": "already_claimed", "message": "you already hold an active self-service allocation for this model"},
                    "allocation": _alloc_public(existing) if existing else None,
                },
            ) from exc
        raise HTTPException(
            status_code=_CLAIM_STATUS.get(exc.reason, status.HTTP_403_FORBIDDEN),
            detail={"error": {"code": exc.reason, "message": f"cannot claim: {exc.reason}"}},
        ) from exc
    return {"token": created.token.plaintext, "allocation": _alloc_public(created.allocation)}


@router.get("/me/allocations/{allocation_id}/calls")
async def list_my_allocation_calls(
    allocation_id: str,
    limit: int = Query(default=20, ge=1, le=100),
    before_id: str | None = Query(default=None),
    member: Member = Depends(current_member),
    db: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Cursor-paginated CallRecord history for the member's own allocation."""
    allocation = await AllocationService(db).get(allocation_id)
    if allocation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "not_found", "message": "allocation not found"}},
        )
    if allocation.member_id != member.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": {"code": "forbidden", "message": "not your allocation"}},
        )
    # Fetch limit+1 to detect whether there's a next page.
    records = await RecordsService(db).list_for_allocation(
        allocation_id, limit=limit + 1, before=before_id
    )
    has_more = len(records) > limit
    items = records[:limit]
    next_before_id = items[-1].id if has_more and items else None
    return {
        "items": [
            {
                "id": r.id,
                "request_id": r.request_id,
                "started_at": r.started_at.isoformat(),
                "finished_at": r.finished_at.isoformat(),
                "status_code": r.status_code,
                "outcome": r.outcome,
                "prompt_tokens": r.prompt_tokens,
                "completion_tokens": r.completion_tokens,
                "total_tokens": r.total_tokens,
                # spec 056: per-record cost + non-token unit (None ⇒ unpriced / token).
                "cost_usd": str(r.cost_usd) if r.cost_usd is not None else None,
                "quantity": r.quantity,
                "unit": r.unit,
            }
            for r in items
        ],
        "next_before_id": next_before_id,
    }


@router.get("/me/allocations/{allocation_id}/usage/timeseries")
async def get_my_allocation_timeseries(
    allocation_id: str,
    from_: datetime | None = Query(default=None, alias="from"),
    to: datetime | None = Query(default=None),
    member: Member = Depends(current_member),
    db: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Daily usage timeseries for ONE of the member's own allocations. Owner-checked;
    scope is the path allocation (verified to belong to the session member)."""
    from ai_api.api.usage import _validate_range
    from ai_api.services.usage import usage_timeseries

    service = AllocationService(db)
    await _own_allocation_or_error(service, allocation_id, member)
    now = datetime.now(UTC)
    to = to or now
    from_ = from_ or now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    _validate_range(from_, to)
    points = await usage_timeseries(
        db, allocation_id=allocation_id, bucket="day", from_=from_, to=to
    )
    return {
        "from": from_.isoformat(),
        "to": to.isoformat(),
        "bucket": "day",
        "points": [
            {
                "ts": p.ts.isoformat() if hasattr(p.ts, "isoformat") else str(p.ts),
                "tokens": p.tokens,
                "cost_usd": float(p.cost_usd),
                "call_count": p.call_count,
            }
            for p in points
        ],
    }


@router.get("/me/allocations/{allocation_id}/usage/heatmap")
async def get_my_allocation_heatmap(
    allocation_id: str,
    from_: datetime | None = Query(default=None, alias="from"),
    to: datetime | None = Query(default=None),
    member: Member = Depends(current_member),
    db: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Weekday x hour (UTC+8) usage heatmap for ONE of the member's own allocations."""
    from ai_api.api.usage import _validate_range
    from ai_api.services.usage import usage_heatmap

    service = AllocationService(db)
    await _own_allocation_or_error(service, allocation_id, member)
    now = datetime.now(UTC)
    to = to or now
    from_ = from_ or now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    _validate_range(from_, to)
    cells = await usage_heatmap(db, from_=from_, to=to, allocation_id=allocation_id)
    return {
        "from": from_.isoformat(),
        "to": to.isoformat(),
        "timezone": "UTC+8",
        "cells": [
            {
                "weekday": c.weekday,
                "hour": c.hour,
                "tokens": c.tokens,
                "call_count": c.call_count,
            }
            for c in cells
        ],
    }


@router.post(
    "/me/allocations/{allocation_id}/rotate-token",
    dependencies=[Depends(require_csrf)],
)
async def rotate_my_allocation_token(
    allocation_id: str,
    member: Member = Depends(current_member),
    db: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Issue a new token for this member's own allocation. Old token immediately
    invalid. Returns the new plaintext token ONCE — UI must store it client-side
    if needed; we hash it in DB."""
    from ai_api.auth import audit
    from ai_api.models import ActorType, AuditEventType

    service = AllocationService(db)
    allocation = await service.get(allocation_id)
    if allocation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "not_found", "message": "allocation not found"}},
        )
    if allocation.member_id != member.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": {"code": "forbidden", "message": "not your allocation"}},
        )
    try:
        result = await service.rotate_token(allocation_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": {"code": "cannot_rotate", "message": str(exc)}},
        ) from exc
    assert result is not None
    _, token = result
    await audit.record(
        db,
        event_type=AuditEventType.allocation_token_rotated,
        actor_type=ActorType.member,
        actor_id=member.id,
        target_type="allocation",
        target_id=allocation_id,
    )
    return {"token": token.plaintext, "token_prefix": token.prefix}


async def _own_allocation_or_error(
    service: AllocationService, allocation_id: str, member: Member
) -> Any:
    allocation = await service.get(allocation_id)
    if allocation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "not_found", "message": "allocation not found"}},
        )
    if allocation.member_id != member.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": {"code": "forbidden", "message": "not your allocation"}},
        )
    return allocation


@router.post("/me/allocations/{allocation_id}/pause", dependencies=[Depends(require_csrf)])
async def pause_my_allocation(
    allocation_id: str,
    member: Member = Depends(current_member),
    db: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Reversibly pause one's own allocation (keeps the same token)."""
    from ai_api.services.allocations import InvalidAllocationState

    service = AllocationService(db)
    await _own_allocation_or_error(service, allocation_id, member)
    try:
        allocation = await service.pause(allocation_id, paused_by=member.id)
    except InvalidAllocationState as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": {"code": "invalid_state", "message": str(exc)}},
        ) from exc
    assert allocation is not None
    return _alloc_public(allocation)


@router.post("/me/allocations/{allocation_id}/resume", dependencies=[Depends(require_csrf)])
async def resume_my_allocation(
    allocation_id: str,
    member: Member = Depends(current_member),
    db: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Resume one's own paused allocation back to active (original token works)."""
    from ai_api.services.allocations import InvalidAllocationState

    service = AllocationService(db)
    await _own_allocation_or_error(service, allocation_id, member)
    try:
        allocation = await service.resume(allocation_id, resumed_by=member.id)
    except InvalidAllocationState as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": {"code": "invalid_state", "message": str(exc)}},
        ) from exc
    assert allocation is not None
    return _alloc_public(allocation)


class ChangePasswordRequest(BaseModel):
    old_password: str
    new_password: str


@router.put("/me/password", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_csrf)])
async def change_password(
    payload: ChangePasswordRequest,
    member: Member = Depends(current_member),
    db: AsyncSession = Depends(get_db_session),
) -> None:
    # Re-fetch in request session — `member` came from a different (closed) session.
    fresh = await db.get(Member, member.id)
    if fresh is None or fresh.provider != MemberProvider.local_password or fresh.password_hash is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": {"code": "no_password", "message": "this account cannot change a password"}},
        )
    if not local.verify_password(fresh.password_hash, payload.old_password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": {"code": "bad_old_password", "message": "old password incorrect"}},
        )
    try:
        local.enforce_policy(payload.new_password)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": {"code": "weak_password", "message": str(exc)}},
        ) from exc
    fresh.password_hash = local.hash_password(payload.new_password)
    await db.flush()


# ---- Phase 18: per-device credentials ----


def _cred_out(c: Any) -> CredentialOut:
    return CredentialOut(
        id=c.id,
        name=c.name,
        token_prefix=c.token_prefix,
        created_at=c.created_at,
        last_used_at=c.last_used_at,
        status="revoked" if c.revoked_at else "active",
    )


@router.get("/me/allocations/{allocation_id}/credentials")
async def list_my_credentials(
    allocation_id: str,
    member: Member = Depends(current_member),
    db: AsyncSession = Depends(get_db_session),
) -> list[CredentialOut]:
    """List the per-device credentials of one's own allocation (no plaintext)."""
    service = AllocationService(db)
    await _own_allocation_or_error(service, allocation_id, member)
    creds = await service.list_credentials(allocation_id)
    return [_cred_out(c) for c in creds]


@router.post(
    "/me/allocations/{allocation_id}/credentials",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf)],
)
async def add_my_credential(
    allocation_id: str,
    payload: AddCredentialRequest,
    member: Member = Depends(current_member),
    db: AsyncSession = Depends(get_db_session),
) -> CredentialCreatedOut:
    """Issue a new named per-device credential. Returns the plaintext token ONCE."""
    service = AllocationService(db)
    allocation = await _own_allocation_or_error(service, allocation_id, member)
    credential, token = await service.add_credential(allocation, payload.name)
    return CredentialCreatedOut(
        id=credential.id,
        name=credential.name,
        token=token.plaintext,
        token_prefix=token.prefix,
    )


@router.delete(
    "/me/allocations/{allocation_id}/credentials/{credential_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf)],
)
async def revoke_my_credential(
    allocation_id: str,
    credential_id: str,
    member: Member = Depends(current_member),
    db: AsyncSession = Depends(get_db_session),
) -> None:
    """Soft-revoke one of one's own credentials. Other credentials are untouched."""
    service = AllocationService(db)
    await _own_allocation_or_error(service, allocation_id, member)
    credential = await service.get_credential(credential_id)
    if credential is None or credential.member_id != member.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "not_found", "message": "credential not found"}},
        )
    await service.revoke_credential(credential_id)


@router.post(
    "/me/allocations/{allocation_id}/credentials/{credential_id}/rotate",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf)],
)
async def rotate_my_credential(
    allocation_id: str,
    credential_id: str,
    member: Member = Depends(current_member),
    db: AsyncSession = Depends(get_db_session),
) -> CredentialCreatedOut:
    """Re-issue this device's token in place (keeps name; old token invalid).
    Returns the new plaintext token ONCE."""
    service = AllocationService(db)
    await _own_allocation_or_error(service, allocation_id, member)
    credential = await service.get_credential(credential_id)
    if credential is None or credential.member_id != member.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "not_found", "message": "credential not found"}},
        )
    try:
        result = await service.rotate_credential(credential_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": {"code": "cannot_rotate", "message": str(exc)}},
        ) from exc
    assert result is not None
    cred, token = result
    return CredentialCreatedOut(
        id=cred.id,
        name=cred.name,
        token=token.plaintext,
        token_prefix=token.prefix,
    )


# ---- Phase 19: Codex device-flow (member-side approval) ----


class ApproveDeviceRequest(BaseModel):
    # Spec 061: whose computer it is decides how long the sign-in lasts.
    computer: Literal["public", "own"] = "own"
    # Not needed since spec 061; still accepted from a page loaded before it.
    allocation_ids: list[str] = Field(default_factory=list)


@router.get("/me/device/{user_code}")
async def get_my_device_request(
    user_code: str,
    member: Member = Depends(current_member),
    db: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Summary of a pending device-flow request, for the authorization page."""
    from ai_api.services.device_flow import DeviceFlowService

    service = DeviceFlowService(db)
    row = await service.get_pending(user_code)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "not_found", "message": "device request not found or expired"}},
        )
    return {
        "user_code": row.user_code,
        "device_label": row.device_label,
        "status": row.status,
        "created_at": row.created_at.isoformat(),
        "expires_at": row.expires_at.isoformat(),
        "suggested_computer": "public" if await service.looks_shared(row) else "own",
    }


@router.post(
    "/me/device/{user_code}/approve",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf)],
)
async def approve_my_device_request(
    user_code: str,
    payload: ApproveDeviceRequest,
    member: Member = Depends(current_member),
    db: AsyncSession = Depends(get_db_session),
) -> None:
    """Approve a device-flow request, binding one of the member's own allocations;
    mints a per-device credential whose plaintext the CLI fetches once."""
    from ai_api.services.device_flow import DeviceAuthError, DeviceFlowService

    try:
        await DeviceFlowService(db).approve(
            user_code, member, payload.allocation_ids, shared_computer=payload.computer == "public"
        )
    except PermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": {"code": "forbidden", "message": "not your allocation"}},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": {"code": "invalid_scope", "message": str(exc)}},
        ) from exc
    except DeviceAuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "not_found", "message": str(exc)}},
        ) from exc


@router.post(
    "/me/device/{user_code}/deny",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf)],
)
async def deny_my_device_request(
    user_code: str,
    member: Member = Depends(current_member),
    db: AsyncSession = Depends(get_db_session),
) -> None:
    """Deny a pending device-flow request."""
    from ai_api.services.device_flow import DeviceFlowService

    ok = await DeviceFlowService(db).deny(user_code, member)
    if not ok:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "not_found", "message": "device request not found or expired"}},
        )


# ---- Phase 20: scoped application credentials (member-level) ----


def _alloc_refs(c: Any) -> list[AllocationRef]:
    return [
        AllocationRef(
            allocation_id=a.id,
            resource_model=a.resource_model,
            display_name=None,
            status=str(a.status),
        )
        for a in c.allocations
    ]


def _app_cred_out(c: Any) -> AppCredentialOut:
    return AppCredentialOut(
        id=c.id,
        name=c.name,
        token_prefix=c.token_prefix,
        created_at=c.created_at,
        last_used_at=c.last_used_at,
        status=key_status(c),
        kind=c.kind,
        expires_at=c.expires_at,
        idle=is_idle(c),
        fixed=bool(c.allocations) and all(a.is_service_allocation for a in c.allocations),
        allocations=_alloc_refs(c),
    )


@router.get("/me/credentials")
async def list_my_app_credentials(
    member: Member = Depends(current_member),
    db: AsyncSession = Depends(get_db_session),
) -> list[AppCredentialOut]:
    """List my application keys (member-level, no plaintext)."""
    creds = await AllocationService(db).list_member_credentials(member.id)
    return [_app_cred_out(c) for c in creds]


@router.post(
    "/me/credentials",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf)],
)
async def create_my_app_credential(
    payload: CreateAppCredentialRequest,
    member: Member = Depends(current_member),
    db: AsyncSession = Depends(get_db_session),
) -> AppCredentialCreatedOut:
    """Create a named application key scoped to a set of my allocations. Returns
    the plaintext token ONCE."""
    service = AllocationService(db)
    try:
        cred, token = await service.create_member_credential(
            member.id, payload.name, payload.allocation_ids
        )
    except PermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": {"code": "forbidden", "message": "allocation is not yours"}},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": {"code": "invalid_scope", "message": str(exc)}},
        ) from exc
    full = await service.get_credential_with_scope(cred.id)
    assert full is not None
    return AppCredentialCreatedOut(
        id=full.id,
        name=full.name,
        token=token.plaintext,
        token_prefix=token.prefix,
        allocations=_alloc_refs(full),
    )


async def _own_credential_or_error(service: AllocationService, credential_id: str, member: Member) -> Any:
    credential = await service.get_credential(credential_id)
    if credential is None or credential.member_id != member.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "not_found", "message": "credential not found"}},
        )
    return credential


@router.patch("/me/credentials/{credential_id}", dependencies=[Depends(require_csrf)])
async def patch_my_app_credential_scope(
    credential_id: str,
    payload: ScopePatchRequest,
    member: Member = Depends(current_member),
    db: AsyncSession = Depends(get_db_session),
) -> AppCredentialOut:
    """Edit a key: rename (label only) and/or add/remove scope allocations
    (≥1 must remain; models distinct)."""
    from ai_api.auth import audit
    from ai_api.models import ActorType, AuditEventType

    service = AllocationService(db)
    await _own_credential_or_error(service, credential_id, member)
    if payload.name is not None:
        await service.rename_credential(credential_id, payload.name)
        await audit.record(
            db,
            event_type=AuditEventType.credential_renamed,
            actor_type=ActorType.member,
            actor_id=member.id,
            target_type="credential",
            target_id=credential_id,
        )
    try:
        await service.patch_credential_scope(credential_id, payload.add, payload.remove)
    except PermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": {"code": "forbidden", "message": "allocation is not yours"}},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": {"code": "invalid_scope", "message": str(exc)}},
        ) from exc
    full = await service.get_credential_with_scope(credential_id)
    assert full is not None
    return _app_cred_out(full)


@router.delete(
    "/me/credentials/{credential_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf)],
)
async def revoke_my_app_credential(
    credential_id: str,
    member: Member = Depends(current_member),
    db: AsyncSession = Depends(get_db_session),
) -> None:
    """Revoke a whole application key (all its models stop; other keys untouched)."""
    service = AllocationService(db)
    await _own_credential_or_error(service, credential_id, member)
    await service.revoke_credential(credential_id)


@router.post(
    "/me/credentials/{credential_id}/rotate",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf)],
)
async def rotate_my_app_credential(
    credential_id: str,
    member: Member = Depends(current_member),
    db: AsyncSession = Depends(get_db_session),
) -> AppCredentialCreatedOut:
    """Re-issue this key's token in place (scope unchanged; old token invalid)."""
    service = AllocationService(db)
    await _own_credential_or_error(service, credential_id, member)
    try:
        result = await service.rotate_credential(credential_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": {"code": "cannot_rotate", "message": str(exc)}},
        ) from exc
    assert result is not None
    _cred, token = result
    full = await service.get_credential_with_scope(credential_id)
    assert full is not None
    return AppCredentialCreatedOut(
        id=full.id,
        name=full.name,
        token=token.plaintext,
        token_prefix=token.prefix,
        allocations=_alloc_refs(full),
    )
