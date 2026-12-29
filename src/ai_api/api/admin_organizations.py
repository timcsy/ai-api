"""Organisations for platform admins, and one's own for its admins (spec 064)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ai_api.api.deps import admin_id, get_db_session, org_admins_too, require_admin_token
from ai_api.models import DEFAULT_ORG_ID
from ai_api.org_scope import current_org
from ai_api.services import people
from ai_api.services.organizations import OrganizationService, OrgError

router = APIRouter(dependencies=[Depends(require_admin_token)])


class NewOrg(BaseModel):
    name: str = Field(max_length=200)


class OrgPatch(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    disabled: bool | None = None


class AdminIn(BaseModel):
    member_id: str


def _http(exc: Exception) -> HTTPException:
    if isinstance(exc, LookupError):
        return HTTPException(404, detail={"error": {"code": "not_found", "message": str(exc)}})
    assert isinstance(exc, OrgError)
    taken = exc.code in ("name_taken", "default_org", "temporary_account")
    return HTTPException(409 if taken else 400, detail={"error": {"code": exc.code, "message": str(exc)}})


async def _show(session: AsyncSession, orgs: list[Any]) -> list[dict[str, Any]]:
    counts = await people.count_by_org(session)
    admins = await people.org_admins(session)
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
        }
        for o in orgs
    ]


async def _one(session: AsyncSession, org_id: str) -> dict[str, Any]:
    return (await _show(session, [await OrganizationService(session).get(org_id)]))[0]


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
        return await _one(session, organization_id)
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
        await OrganizationService(session).update(
            organization_id, name=payload.name, disabled=payload.disabled, by=by
        )
        return await _one(session, organization_id)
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
    return await get_organization(current_org() or DEFAULT_ORG_ID, session)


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
