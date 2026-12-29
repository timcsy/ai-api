"""Organisations for platform admins, and one's own for its admins (spec 064)."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ai_api.api.deps import admin_id, get_db_session, org_admins_too, require_admin_token
from ai_api.models import DEFAULT_ORG_ID
from ai_api.org_scope import current_org, whole_platform
from ai_api.services import budget, budget_gate, org_budget, people
from ai_api.services.organizations import OrganizationService, OrgError
from ai_api.services.usage import spent_by_org

router = APIRouter(dependencies=[Depends(require_admin_token)])


class NewOrg(BaseModel):
    name: str = Field(max_length=200)


class OrgPatch(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    disabled: bool | None = None
    limit_usd: Decimal | None = Field(default=None, gt=0, lt=10_000_000)
    when_used_up: Literal["everyday", "stop"] | None = None


class OwnPatch(BaseModel):
    member_quota_usd: Decimal | None = Field(default=None, gt=0, lt=1_000_000)


class AdminIn(BaseModel):
    member_id: str


def _http(exc: Exception) -> HTTPException:
    if isinstance(exc, LookupError):
        return HTTPException(404, detail={"error": {"code": "not_found", "message": str(exc)}})
    assert isinstance(exc, OrgError)
    taken = exc.code in ("name_taken", "default_org", "temporary_account", "no_limit")
    return HTTPException(409 if taken else 400, detail={"error": {"code": exc.code, "message": str(exc)}})


def _number(v: Decimal | None) -> float | None:
    return None if v is None else float(v)


async def _show(session: AsyncSession, orgs: list[Any]) -> list[dict[str, Any]]:
    counts = await people.count_by_org(session)
    admins = await people.org_admins(session)
    spent = await spent_by_org(session, *await org_budget.period(session))
    return [
        {
            "id": o.id,
            "name": o.name,
            "is_default": o.id == DEFAULT_ORG_ID,
            "disabled": o.disabled_at is not None,
            "created_at": o.created_at.isoformat(),
            "member_count": counts.get(o.id, 0),
            "admins": [
                {"id": m.id, "email": m.email, "display_name": m.display_name}
                for m in admins
                if m.org_id == o.id
            ],
            "limit_usd": _number(o.limit_usd),
            "when_used_up": o.when_used_up,
            "member_quota_usd": _number(o.member_quota_usd),
            "spent_usd": float(spent.get(o.id, 0)),
        }
        for o in orgs
    ]


async def _one(session: AsyncSession, org_id: str) -> dict[str, Any]:
    out = (await _show(session, [await OrganizationService(session).get(org_id)]))[0]
    mine = await org_budget.of_org(session, org_id)
    ends: date | None = await org_budget.runs_out_on(session, mine) if mine else None
    return {**out, "runs_out_on": ends.isoformat() if ends else None}


async def _with_platform(session: AsyncSession, org_id: str) -> dict[str, Any]:
    """Next to the money it is taken from. Never for the organisation's own admins."""
    cfg = await budget.get_config(session)
    seen = await budget.overview(session, cfg) if cfg else None
    platform = seen and {
        "total_usd": float(round(budget.total_usd(cfg), 2)) if cfg else 0,
        "organizations_usd": seen["organizations_usd"],
        "others_spent_usd": seen["spent_usd"],
    }
    return {**await _one(session, org_id), "platform": platform}


@router.get("/organizations")
async def list_organizations(session: AsyncSession = Depends(get_db_session)) -> list[dict[str, Any]]:
    return await _show(session, await OrganizationService(session).every())


@router.post("/organizations", status_code=status.HTTP_201_CREATED)
async def create_organization(
    payload: NewOrg, by: str | None = Depends(admin_id), session: AsyncSession = Depends(get_db_session)
) -> dict[str, Any]:
    try:
        org = await OrganizationService(session).create(payload.name, by=by)
    except OrgError as exc:
        raise _http(exc) from exc
    return await _one(session, org.id)


@router.get("/organizations/{organization_id}")
async def get_organization(organization_id: str, session: AsyncSession = Depends(get_db_session)) -> dict[str, Any]:
    try:
        return await _with_platform(session, organization_id)
    except LookupError as exc:
        raise _http(exc) from exc


@router.patch("/organizations/{organization_id}")
async def update_organization(
    organization_id: str,
    payload: OrgPatch,
    by: str | None = Depends(admin_id),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    try:
        limits = payload.model_dump(include={"limit_usd", "when_used_up"}, exclude_unset=True)
        if limits.get("when_used_up", "") is None:
            del limits["when_used_up"]
        await OrganizationService(session).update(
            organization_id, name=payload.name, disabled=payload.disabled, limits=limits, by=by
        )
        if limits:
            # The rest of the platform now has more or less; do not wait for the hourly check.
            if cfg := await budget.get_config(session):
                await budget.record_day(session, cfg)
            budget_gate.reset_cache()
        return await _with_platform(session, organization_id)
    except (OrgError, LookupError) as exc:
        raise _http(exc) from exc


async def _set_admin(
    session: AsyncSession, org_id: str, member_id: str, by: str | None, *, on: bool
) -> dict[str, Any]:
    svc = OrganizationService(session)
    try:
        await (svc.add_admin if on else svc.remove_admin)(org_id, member_id, by=by)
        return await _one(session, org_id)
    except (OrgError, LookupError) as exc:
        raise _http(exc) from exc


@router.post("/organizations/{organization_id}/admins")
async def add_admin(
    organization_id: str,
    payload: AdminIn,
    by: str | None = Depends(admin_id),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    return await _set_admin(session, organization_id, payload.member_id, by, on=True)


@router.delete("/organizations/{organization_id}/admins/{member_id}")
async def remove_admin(
    organization_id: str,
    member_id: str,
    by: str | None = Depends(admin_id),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    return await _set_admin(session, organization_id, member_id, by, on=False)


# One's own organisation. A platform admin without `?org_id=` means the default one.


@router.get("/organization")
@org_admins_too
async def my_organization(session: AsyncSession = Depends(get_db_session)) -> dict[str, Any]:
    return await _one(session, current_org() or DEFAULT_ORG_ID)


@router.patch("/organization")
@org_admins_too
async def update_my_organization(
    payload: OwnPatch, by: str | None = Depends(admin_id), session: AsyncSession = Depends(get_db_session)
) -> dict[str, Any]:
    org_id = current_org() or DEFAULT_ORG_ID
    try:
        # The one thing about itself an organisation may change; its limit is not in `OwnPatch`.
        with whole_platform():
            await OrganizationService(session).update(
                org_id, limits=payload.model_dump(exclude_unset=True), by=by
            )
        return await _one(session, org_id)
    except (OrgError, LookupError) as exc:
        raise _http(exc) from exc


@router.post("/organization/admins")
@org_admins_too
async def add_colleague(
    payload: AdminIn, by: str | None = Depends(admin_id), session: AsyncSession = Depends(get_db_session)
) -> dict[str, Any]:
    return await _set_admin(session, current_org() or DEFAULT_ORG_ID, payload.member_id, by, on=True)


@router.delete("/organization/admins/{member_id}")
@org_admins_too
async def remove_colleague(
    member_id: str, by: str | None = Depends(admin_id), session: AsyncSession = Depends(get_db_session)
) -> dict[str, Any]:
    return await _set_admin(session, current_org() or DEFAULT_ORG_ID, member_id, by, on=False)
