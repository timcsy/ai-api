"""Admin endpoints for groups and join rules. Contract: specs/063-groups/contracts/api.md"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import AwareDatetime, BaseModel, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from ai_api.api.deps import admin_id, get_db_session, require_admin_token
from ai_api.services.groups import GroupError, GroupService, in_force
from ai_api.services.join_rules import Conditions, JoinRuleService
from ai_api.services.model_access import ModelAccessService

router = APIRouter(dependencies=[Depends(require_admin_token)])


def _err(code: str, message: str) -> dict[str, Any]:
    return {"error": {"code": code, "message": message}}


def _http(exc: Exception) -> HTTPException:
    if isinstance(exc, GroupError):
        return HTTPException(
            status_code=409 if exc.code == "name_taken" else 422, detail=_err(exc.code, str(exc))
        )
    return HTTPException(status_code=404, detail=_err("not_found", str(exc)))


def _iso(t: datetime | None) -> str | None:
    return t.isoformat() if t else None


def _num(v: Decimal | None) -> float | None:
    return float(v) if v is not None else None


def _group(g: Any) -> dict[str, Any]:
    return {
        "id": g.id,
        "name": g.name,
        "note": g.note,
        "starts_at": _iso(g.starts_at),
        "ends_at": _iso(g.ends_at),
        "active": in_force(g),
        "created_at": g.created_at.isoformat(),
    }


class GroupIn(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    note: str | None = Field(default=None, max_length=500)
    starts_at: AwareDatetime | None = None
    ends_at: AwareDatetime | None = None


class PeopleIn(BaseModel):
    member_ids: list[str] = Field(min_length=1, max_length=2000)
    is_manager: bool | None = None


@router.get("/groups")
async def list_groups(session: AsyncSession = Depends(get_db_session)) -> list[dict[str, Any]]:
    return [
        {**_group(g), "member_count": n, "manager_count": managers}
        for g, n, managers in await GroupService(session).overview()
    ]


@router.post("/groups", status_code=status.HTTP_201_CREATED)
async def create_group(
    payload: GroupIn,
    by: str | None = Depends(admin_id),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    try:
        g = await GroupService(session).create(payload.model_dump(exclude_unset=True), by=by)
    except GroupError as exc:
        raise _http(exc) from exc
    return _group(g)


@router.get("/groups/{group_id}")
async def get_group(
    group_id: str, session: AsyncSession = Depends(get_db_session)
) -> dict[str, Any]:
    svc = GroupService(session)
    try:
        g = await svc.get(group_id)
    except LookupError as exc:
        raise _http(exc) from exc
    return {
        **_group(g),
        "models": [
            {
                "slug": m.slug,
                "display_name": m.display_name,
                "effect": "denied" if group_id in m.denied_groups else "allowed",
            }
            for m in await ModelAccessService(session).models_using(group_id)
        ],
        "members": [
            {
                "id": m.id,
                "email": m.email,
                "display_name": m.display_name,
                "is_manager": gm.is_manager,
                "source": gm.source,
                "source_id": gm.source_id,
                "added_at": gm.added_at.isoformat(),
            }
            for m, gm in await svc.members(group_id)
        ],
    }


@router.patch("/groups/{group_id}")
async def update_group(
    group_id: str,
    payload: GroupIn,
    by: str | None = Depends(admin_id),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    try:
        g = await GroupService(session).update(
            group_id, payload.model_dump(exclude_unset=True), by=by
        )
    except (GroupError, LookupError) as exc:
        raise _http(exc) from exc
    return _group(g)


@router.get("/groups/{group_id}/impact")
async def group_impact(
    group_id: str, session: AsyncSession = Depends(get_db_session)
) -> dict[str, Any]:
    """Who gains or loses which models when they are no longer in this group."""
    try:
        await GroupService(session).get(group_id)
    except LookupError as exc:
        raise _http(exc) from exc
    return {"people": await ModelAccessService(session).effect_of_leaving(group_id)}


@router.delete("/groups/{group_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_group(
    group_id: str,
    confirm: bool = Query(default=False),
    by: str | None = Depends(admin_id),
    session: AsyncSession = Depends(get_db_session),
) -> None:
    svc, access = GroupService(session), ModelAccessService(session)
    try:
        await svc.get(group_id)
        people = await access.effect_of_leaving(group_id)
        if people and not confirm:
            raise HTTPException(
                status_code=409,
                detail={**_err("affects_models", "deleting changes who can use some models"),
                        "people": people},
            )
        await access.forget_group(group_id)
        await JoinRuleService(session).forget_group(group_id)
        await svc.delete(group_id, by=by)
    except LookupError as exc:
        raise _http(exc) from exc


@router.post("/groups/{group_id}/members")
async def add_people(
    group_id: str,
    payload: PeopleIn,
    by: str | None = Depends(admin_id),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    try:
        added = await GroupService(session).add(
            group_id, payload.member_ids, by=by, manager=payload.is_manager
        )
    except LookupError as exc:
        raise _http(exc) from exc
    return {"added": len(added), "already_in": len(set(payload.member_ids)) - len(added)}


@router.delete("/groups/{group_id}/members/{member_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_person(
    group_id: str,
    member_id: str,
    by: str | None = Depends(admin_id),
    session: AsyncSession = Depends(get_db_session),
) -> None:
    if not await GroupService(session).remove(group_id, [member_id], by=by):
        raise HTTPException(status_code=404, detail=_err("not_found", "not in this group"))


# --- join rules ----------------------------------------------------------


class RuleIn(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    conditions: Conditions
    group_ids: list[str] = Field(min_length=1, max_length=10)
    description: str | None = Field(default=None, max_length=1000)
    enabled: bool = True


class RulePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    conditions: Conditions | None = None
    group_ids: list[str] | None = Field(default=None, min_length=1, max_length=10)
    description: str | None = Field(default=None, max_length=1000)
    enabled: bool | None = None

    @model_validator(mode="after")
    def _not_null(self) -> RulePatch:
        for f in self.model_fields_set - {"description"}:
            if getattr(self, f) is None:
                raise ValueError(f"{f} cannot be empty")
        return self


class PreviewIn(BaseModel):
    conditions: Conditions
    group_ids: list[str] = Field(min_length=1, max_length=10)


def _values(payload: BaseModel) -> dict[str, Any]:
    out = payload.model_dump(exclude_unset=True)
    if "conditions" in out:
        out["conditions"] = {k: v for k, v in out["conditions"].items() if v is not None}
    return out


def _rule(r: Any, joined: int) -> dict[str, Any]:
    return {
        "id": r.id,
        "name": r.name,
        "conditions": r.conditions,
        "group_ids": r.group_ids,
        "description": r.description,
        "enabled": r.enabled,
        "joined": joined,
        "created_at": r.created_at.isoformat(),
    }


@router.get("/join-rules")
async def list_rules(session: AsyncSession = Depends(get_db_session)) -> list[dict[str, Any]]:
    svc = JoinRuleService(session)
    return [_rule(r, await svc.joined_count(r.id)) for r in await svc.every()]


@router.post("/join-rules", status_code=status.HTTP_201_CREATED)
async def create_rule(
    payload: RuleIn,
    by: str | None = Depends(admin_id),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    try:
        rule = await JoinRuleService(session).save(None, _values(payload), by=by)
    except GroupError as exc:
        raise _http(exc) from exc
    return _rule(rule, 0)


@router.post("/join-rules/preview")
async def preview_rule(
    payload: PreviewIn, session: AsyncSession = Depends(get_db_session)
) -> dict[str, Any]:
    try:
        return await JoinRuleService(session).preview(
            _values(payload)["conditions"], payload.group_ids
        )
    except GroupError as exc:
        raise _http(exc) from exc


@router.patch("/join-rules/{rule_id}")
async def update_rule(
    rule_id: str,
    payload: RulePatch,
    by: str | None = Depends(admin_id),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = JoinRuleService(session)
    try:
        rule = await svc.save(rule_id, _values(payload), by=by)
    except (GroupError, LookupError) as exc:
        raise _http(exc) from exc
    return _rule(rule, await svc.joined_count(rule_id))


@router.delete("/join-rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_rule(
    rule_id: str,
    by: str | None = Depends(admin_id),
    session: AsyncSession = Depends(get_db_session),
) -> None:
    try:
        await JoinRuleService(session).delete(rule_id, by=by)
    except LookupError as exc:
        raise _http(exc) from exc


@router.post("/join-rules/{rule_id}/apply")
async def apply_rule(
    rule_id: str,
    by: str | None = Depends(admin_id),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    try:
        return {"joined": await JoinRuleService(session).apply(rule_id, by=by)}
    except (GroupError, LookupError) as exc:
        raise _http(exc) from exc


@router.delete("/join-rules/{rule_id}/members")
async def take_out_people(
    rule_id: str,
    by: str | None = Depends(admin_id),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = JoinRuleService(session)
    try:
        await svc.get(rule_id)
    except LookupError as exc:
        raise _http(exc) from exc
    return {"removed": await svc.take_out(rule_id, by=by)}
