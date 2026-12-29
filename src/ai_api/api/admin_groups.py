"""Admin endpoints for groups and join rules. Contract: specs/063-groups/contracts/api.md"""
from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import AwareDatetime, BaseModel, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from ai_api.api.deps import admin_id, get_db_session, org_admins_too, require_admin_token
from ai_api.models import DEFAULT_ORG_ID
from ai_api.org_scope import current_org
from ai_api.proxy.ask import AskError, ask
from ai_api.services import (
    budget,
    budget_gate,
    group_allowance,
    model_roles,
    org_budget,
    people,
    rule_writer,
    spending,
)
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
    return (t if t.tzinfo else t.replace(tzinfo=UTC)).isoformat() if t else None


def _num(v: Decimal | None) -> float | None:
    return float(v) if v is not None else None


def _group(g: Any) -> dict[str, Any]:
    return {
        "id": g.id,
        "org_id": g.org_id,
        "name": g.name,
        "note": g.note,
        "starts_at": _iso(g.starts_at),
        "ends_at": _iso(g.ends_at),
        "active": in_force(g),
        "total_usd": _num(g.total_usd),
        "share_usd": _num(g.share_usd),
        "open_max_usd": _num(g.open_max_usd),
        "open_max_count": g.open_max_count,
        "created_at": g.created_at.isoformat(),
    }


class GroupIn(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    note: str | None = Field(default=None, max_length=500)
    starts_at: AwareDatetime | None = None
    ends_at: AwareDatetime | None = None
    total_usd: Decimal | None = Field(default=None, gt=0, le=1_000_000, decimal_places=4)
    share_usd: Decimal | None = Field(default=None, gt=0, le=1_000_000, decimal_places=4)
    open_max_usd: Decimal | None = Field(default=None, gt=0, le=1_000_000, decimal_places=4)
    open_max_count: int | None = Field(default=None, ge=1, le=100)


class PeopleIn(BaseModel):
    member_ids: list[str] = Field(min_length=1, max_length=2000)
    is_manager: bool | None = None


def _here() -> str:
    """The organisation being worked on; the default one unless said otherwise."""
    return current_org() or DEFAULT_ORG_ID


@router.get("/groups")
@org_admins_too
async def list_groups(session: AsyncSession = Depends(get_db_session)) -> list[dict[str, Any]]:
    rows = await GroupService(session).overview()
    used = await group_allowance.used_by_group(session, [g.id for g, _, _ in rows])
    return [
        {**_group(g), "member_count": n, "manager_count": managers,
         "used_usd": float(used.get(g.id, 0))}
        for g, n, managers in rows
    ]


@router.get("/group-budget")
@org_admins_too
async def group_budget(session: AsyncSession = Depends(get_db_session)) -> dict[str, Any]:
    """What is already promised to groups, next to the annual budget it comes from."""
    if (here := current_org()) is not None:  # the platform's budget is not theirs to see
        mine = await org_budget.of_org(session, here)
        return {
            "budget_usd": float(mine.limit) if mine else None,
            "spent_usd": float(mine.spent) if mine else None,
            "promised_usd": float(await group_allowance.promised(session, spending.utcnow())),
            "twd_per_usd": None,
        }
    cfg = await budget.get_config(session)
    seen = await budget.overview(session, cfg) if cfg else None
    return {
        "budget_usd": seen["total_usd"] if seen else None,
        "spent_usd": seen["spent_usd"] if seen else None,
        "promised_usd": float(await group_allowance.promised(session, spending.utcnow())),
        "twd_per_usd": await budget_gate.twd_per_usd(session),
    }


@router.post("/groups", status_code=status.HTTP_201_CREATED)
@org_admins_too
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
@org_admins_too
async def get_group(
    group_id: str, session: AsyncSession = Depends(get_db_session)
) -> dict[str, Any]:
    svc = GroupService(session)
    try:
        g = await svc.get(group_id)
    except LookupError as exc:
        raise _http(exc) from exc
    used = await group_allowance.used_by_group(session, [group_id])
    return {
        **_group(g),
        "used_usd": float(used.get(group_id, 0)),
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
@org_admins_too
async def update_group(
    group_id: str,
    payload: GroupIn,
    by: str | None = Depends(admin_id),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    values = payload.model_dump(exclude_unset=True)
    try:
        if "total_usd" in values:
            await group_allowance.check_total(session, group_id, values["total_usd"])
        g = await GroupService(session).update(group_id, values, by=by)
    except (GroupError, LookupError) as exc:
        raise _http(exc) from exc
    return _group(g)


@router.get("/groups/{group_id}/impact")
@org_admins_too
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
@org_admins_too
async def delete_group(
    group_id: str,
    confirm: bool = Query(default=False),
    by: str | None = Depends(admin_id),
    session: AsyncSession = Depends(get_db_session),
) -> None:
    svc, access = GroupService(session), ModelAccessService(session)
    try:
        await svc.get(group_id)
        affected = await access.effect_of_leaving(group_id)
        if affected and not confirm:
            raise HTTPException(
                status_code=409,
                detail={**_err("affects_models", "deleting changes who can use some models"),
                        "people": affected},
            )
        await access.forget_group(group_id)
        await JoinRuleService(session).forget_group(group_id)
        await svc.delete(group_id, by=by)
    except LookupError as exc:
        raise _http(exc) from exc


@router.post("/groups/{group_id}/members")
@org_admins_too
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
@org_admins_too
async def remove_person(
    group_id: str,
    member_id: str,
    by: str | None = Depends(admin_id),
    session: AsyncSession = Depends(get_db_session),
) -> None:
    if not await GroupService(session).remove(group_id, [member_id], by=by):
        raise HTTPException(status_code=404, detail=_err("not_found", "not in this group"))


# --- help from a model: drafts only, nothing is saved ---------------------

# Codes that are about this admin or the settings; the rest is the model's doing.
_NOT_THE_MODEL = {"sign_in_first", "no_model"}


def _ask_failed(exc: AskError) -> HTTPException:
    return HTTPException(
        status_code=409 if exc.code in _NOT_THE_MODEL else 502, detail=_err(exc.code, str(exc))
    )


class DescriptionIn(BaseModel):
    description: str = Field(min_length=2, max_length=1000)


class RosterIn(BaseModel):
    roster: str = Field(min_length=1, max_length=40_000)
    consent: Literal[True]  # the admin was told which model gets the roster


@router.get("/join-rules/writer")
@org_admins_too
async def rule_writer_model(session: AsyncSession = Depends(get_db_session)) -> dict[str, Any]:
    """Which model would read a description or a roster."""
    m = await model_roles.default_model(session)
    return {"model": m.display_name if m else None}


@router.post("/join-rules/draft")
@org_admins_too
async def draft_rules(
    payload: DescriptionIn,
    by: str | None = Depends(admin_id),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    groups = {name: gid for gid, name in (await GroupService(session).names(_here())).items()}
    try:
        return await ask(
            session,
            by,
            rule_writer.rule_messages(payload.description, groups),
            lambda text: rule_writer.read_rules(text, groups),
        )
    except AskError as exc:
        raise _ask_failed(exc) from exc


@router.post("/groups/suggest")
@org_admins_too
async def suggest_groups(
    payload: RosterIn,
    by: str | None = Depends(admin_id),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    groups = {name: gid for gid, name in (await GroupService(session).names(_here())).items()}
    lines, unknown = rule_writer.match_roster(payload.roster, await people.active(session, _here()))
    if not lines or not groups:
        return {"groups": [], "unplaced": [text for _, text in lines], "unknown": unknown, "questions": []}
    try:
        found = await ask(
            session,
            by,
            rule_writer.roster_messages(lines, groups),
            lambda text: rule_writer.read_roster(text, lines, groups),
        )
    except AskError as exc:
        raise _ask_failed(exc) from exc
    return {**found, "unknown": unknown}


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
@org_admins_too
async def list_rules(session: AsyncSession = Depends(get_db_session)) -> list[dict[str, Any]]:
    svc = JoinRuleService(session)
    return [_rule(r, await svc.joined_count(r.id)) for r in await svc.every()]


@router.post("/join-rules", status_code=status.HTTP_201_CREATED)
@org_admins_too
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
@org_admins_too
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
@org_admins_too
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
@org_admins_too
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
@org_admins_too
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
@org_admins_too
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
