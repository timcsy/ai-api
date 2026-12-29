"""What a group's manager can do, without any platform admin rights (spec 063 US2).

Kept apart from /admin on purpose: every endpoint here starts from `_mine`, and
nothing here returns keys, content, or use outside the group.
"""
from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ai_api.api.deps import current_member, get_db_session, require_csrf
from ai_api.models import ActorType
from ai_api.services.group_allowance import Allowance, combined_percent
from ai_api.services.groups import GroupError, GroupService, in_force
from ai_api.services.join_codes import JoinCodeService, new_accounts_allowed
from ai_api.services.members import MemberService
from ai_api.services.usage import spent_from_group_by_member

router = APIRouter(prefix="/me/groups")
_CSRF = [Depends(require_csrf)]


def _error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code, detail={"error": {"code": code, "message": message}})


def _rejected(exc: GroupError) -> HTTPException:
    return _error(409 if exc.code == "name_taken" else 422, exc.code, str(exc))


async def _service(session: AsyncSession = Depends(get_db_session)) -> GroupService:
    return GroupService(session, actor=ActorType.member)


async def _mine(
    group_id: str,
    member: Any = Depends(current_member),
    svc: GroupService = Depends(_service),
) -> Any:
    """The group, if this person manages it (or runs the platform). Otherwise it
    does not exist as far as they can tell."""
    seat = await svc.membership(group_id, member.id)
    if not member.is_admin and (seat is None or not seat.is_manager):
        raise _error(404, "not_found", "group not found")
    try:
        return await svc.get(group_id)
    except LookupError as exc:
        raise _error(404, "not_found", "group not found") from exc


def _iso(t: datetime | None) -> str | None:
    return (t if t.tzinfo else t.replace(tzinfo=UTC)).isoformat() if t else None


def _group(g: Any, member: Any) -> dict[str, Any]:
    return {
        "id": g.id,
        "name": g.name,
        "note": g.note,
        "starts_at": _iso(g.starts_at),
        "ends_at": _iso(g.ends_at),
        "active": in_force(g),
        "total_usd": float(g.total_usd) if g.total_usd is not None else None,
        "new_accounts": new_accounts_allowed(g),
        "can_shorten": g.opened_by == member.id,
    }


class OpenIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(max_length=200)
    note: str | None = Field(default=None, max_length=500)
    starts_at: AwareDatetime | None = None
    ends_at: AwareDatetime
    total_usd: Decimal = Field(gt=0, decimal_places=4)


class EditIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=200)
    note: str | None = Field(default=None, max_length=500)
    ends_at: AwareDatetime | None = None


class NewCodeIn(BaseModel):
    max_uses: int = Field(ge=1, le=1000)
    expires_at: AwareDatetime


def _offer(offer: tuple[Decimal, int] | None) -> dict[str, Any] | None:
    return None if offer is None else {"max_usd": float(offer[0]), "left": max(offer[1], 0)}


@router.get("")
async def my_groups(
    member: Any = Depends(current_member), svc: GroupService = Depends(_service)
) -> dict[str, Any]:
    return {
        "groups": [_group(g, member) for g in await svc.managed_by(member.id)],
        "can_open": _offer(await svc.may_open(member)),
    }


@router.post("", status_code=status.HTTP_201_CREATED, dependencies=_CSRF)
async def open_group(
    payload: OpenIn,
    member: Any = Depends(current_member),
    svc: GroupService = Depends(_service),
) -> dict[str, Any]:
    offer = await svc.may_open(member, lock=True)
    if offer is None:
        raise _error(403, "not_allowed", "你目前不能自行開設群組，需要請找管理員。")
    if offer[1] <= 0:
        raise _error(409, "too_many", "你開設的群組已達上限，等其中一個結束再開。")
    if payload.total_usd > offer[0]:
        raise _error(422, "over_limit", "總額度超過你可以開設的上限。")
    if payload.ends_at <= datetime.now(UTC):
        raise _error(422, "invalid_period", "結束時間要在現在之後。")
    try:
        g = await svc.create(payload.model_dump(), by=member.id, opened_by=member.id, org_id=member.org_id)
        await svc.add(g.id, [member.id], by=member.id, manager=True)
    except GroupError as exc:
        raise _rejected(exc) from exc
    return _group(g, member)


@router.get("/{group_id}")
async def group_detail(
    group: Any = Depends(_mine),
    member: Any = Depends(current_member),
    svc: GroupService = Depends(_service),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    people = await svc.members(group.id)
    spent = await spent_from_group_by_member(session, group.id)
    everyone = sum(spent.values(), Decimal(0))
    current = await svc.current_by_member([m.id for m, _ in people])
    managed = {g.id for g in await svc.managed_by(member.id)}
    total = Decimal(group.total_usd) if group.total_usd is not None else None

    def percent(member_id: str, seat: Any) -> int | None:
        if total is None:
            return None
        a = Allowance(
            group_id=group.id, name=group.name, ends_at=None, total=total, everyone=everyone,
            share=Decimal(group.share_usd or seat.share_usd or total),
            mine=spent.get(member_id, Decimal(0)),
        )
        return combined_percent([(a.size, a.mine)])

    return {
        **_group(group, member),
        "used_percent": None if total is None else int(everyone * 100 / total),
        "members": [
            {
                "id": m.id,
                "login_name": m.email,
                "display_name": m.display_name,
                "is_manager": seat.is_manager,
                "is_temporary": m.is_temporary,
                "can_reset": _resettable(m, current.get(m.id, set()), managed, member),
                "percent": percent(m.id, seat),
                "joined_at": _iso(seat.added_at),
            }
            for m, seat in people
        ],
    }


def _resettable(target: Any, current: set[str], managed: set[str], by: Any) -> bool:
    """A temporary account is the manager's to reset only while nobody else's group uses it."""
    return target.is_temporary and (by.is_admin or (bool(current) and current <= managed))


@router.patch("/{group_id}", dependencies=_CSRF)
async def edit_group(
    payload: EditIn,
    group: Any = Depends(_mine),
    member: Any = Depends(current_member),
    svc: GroupService = Depends(_service),
) -> dict[str, Any]:
    values = payload.model_dump(exclude_unset=True)
    if "ends_at" in values:
        end = values["ends_at"]
        old = group.ends_at if group.ends_at is None or group.ends_at.tzinfo else group.ends_at.replace(tzinfo=UTC)
        if group.opened_by != member.id or end is None or (old is not None and end > old):
            raise _error(403, "period_fixed", "你只能把自己開設的群組提早結束；其他請找管理員。")
    try:
        g = await svc.update(group.id, values, by=member.id)
    except GroupError as exc:
        raise _rejected(exc) from exc
    return _group(g, member)


@router.get("/{group_id}/codes")
async def list_codes(
    group: Any = Depends(_mine), session: AsyncSession = Depends(get_db_session)
) -> list[dict[str, Any]]:
    return await JoinCodeService(session).of_group(group.id)


@router.post("/{group_id}/codes", status_code=status.HTTP_201_CREATED, dependencies=_CSRF)
async def create_code(
    payload: NewCodeIn,
    group: Any = Depends(_mine),
    member: Any = Depends(current_member),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    try:
        return await JoinCodeService(session).create(
            group.id, max_uses=payload.max_uses, expires_at=payload.expires_at, by=member.id
        )
    except GroupError as exc:
        raise _rejected(exc) from exc


@router.delete("/{group_id}/codes/{code_id}", dependencies=_CSRF)
async def disable_code(
    code_id: str,
    remove_joined: bool = Query(default=False),
    group: Any = Depends(_mine),
    member: Any = Depends(current_member),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, int]:
    try:
        removed = await JoinCodeService(session).disable(
            group.id, code_id, by=member.id, remove_joined=remove_joined
        )
    except LookupError as exc:
        raise _error(404, "not_found", "code not found") from exc
    return {"removed": removed}


@router.delete(
    "/{group_id}/members/{member_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=_CSRF
)
async def remove_person(
    member_id: str,
    group: Any = Depends(_mine),
    member: Any = Depends(current_member),
    svc: GroupService = Depends(_service),
) -> None:
    seat = await svc.membership(group.id, member_id)
    if seat is None:
        raise _error(404, "not_found", "not in this group")
    if seat.is_manager:
        raise _error(409, "is_manager", "群組管理者只能由平台管理員移出。")
    await svc.remove(group.id, [member_id], by=member.id)


@router.post("/{group_id}/members/{member_id}/password", dependencies=_CSRF)
async def reset_password(
    member_id: str,
    group: Any = Depends(_mine),
    member: Any = Depends(current_member),
    svc: GroupService = Depends(_service),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, str]:
    if await svc.membership(group.id, member_id) is None:
        raise _error(404, "not_found", "not in this group")
    accounts = MemberService(session)
    target = await accounts.get(member_id)
    current = (await svc.current_by_member([member_id])).get(member_id, set())
    managed = {g.id for g in await svc.managed_by(member.id)}
    if target is None or not _resettable(target, current, managed, member):
        raise _error(403, "not_yours", "只能重設完全由你管理的暫時帳號。")
    return {"password": await accounts.new_password(target, by=member.id)}
