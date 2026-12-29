"""Rules for new accounts, and moving existing ones. Platform admins only (spec 064)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from ai_api.api.deps import admin_id, get_db_session, require_admin_token
from ai_api.services.join_rules import Conditions
from ai_api.services.org_rules import MoveService, OrgRuleService
from ai_api.services.organizations import OrgError

router = APIRouter(dependencies=[Depends(require_admin_token)])


class RuleIn(BaseModel):
    org_id: str
    conditions: Conditions


class OrderIn(BaseModel):
    ids: list[str]


class MoveIn(BaseModel):
    org_id: str


def _http(exc: Exception) -> HTTPException:
    if isinstance(exc, OrgError):
        code = 422 if exc.code in ("email_needed", "open_ending", "not_all_rules") else 409
        return HTTPException(code, detail={"error": {"code": exc.code, "message": str(exc)}})
    return HTTPException(404, detail={"error": {"code": "not_found", "message": str(exc)}})


async def _every(session: AsyncSession) -> list[dict[str, Any]]:
    return [
        {"id": r.id, "org_id": r.org_id, "conditions": r.conditions}
        for r in await OrgRuleService(session).every()
    ]


@router.get("/org-rules")
async def list_rules(session: AsyncSession = Depends(get_db_session)) -> list[dict[str, Any]]:
    """In the order they are tried; the first that fits decides."""
    return await _every(session)


@router.post("/org-rules", status_code=status.HTTP_201_CREATED)
async def add_rule(
    payload: RuleIn, by: str | None = Depends(admin_id), session: AsyncSession = Depends(get_db_session)
) -> list[dict[str, Any]]:
    try:
        await OrgRuleService(session).add(
            payload.org_id, payload.conditions.model_dump(exclude_none=True), by=by
        )
    except (OrgError, LookupError) as exc:
        raise _http(exc) from exc
    return await _every(session)


@router.get("/org-rules/suggestions")
async def suggestions(session: AsyncSession = Depends(get_db_session)) -> list[dict[str, Any]]:
    return await OrgRuleService(session).suggestions()


@router.post("/org-rules/order")
async def reorder(
    payload: OrderIn, by: str | None = Depends(admin_id), session: AsyncSession = Depends(get_db_session)
) -> list[dict[str, Any]]:
    try:
        await OrgRuleService(session).reorder(payload.ids, by=by)
    except OrgError as exc:
        raise _http(exc) from exc
    return await _every(session)


@router.delete("/org-rules/{rule_id}")
async def delete_rule(
    rule_id: str, by: str | None = Depends(admin_id), session: AsyncSession = Depends(get_db_session)
) -> list[dict[str, Any]]:
    try:
        await OrgRuleService(session).delete(rule_id, by=by)
    except LookupError as exc:
        raise _http(exc) from exc
    return await _every(session)


@router.get("/members/{member_id}/move")
async def preview_move(
    member_id: str, to: str, session: AsyncSession = Depends(get_db_session)
) -> dict[str, Any]:
    """What would change. Nothing does."""
    try:
        return await MoveService(session).preview(member_id, to)
    except (OrgError, LookupError) as exc:
        raise _http(exc) from exc


@router.post("/members/{member_id}/move", status_code=status.HTTP_204_NO_CONTENT)
async def move(
    member_id: str,
    payload: MoveIn,
    by: str | None = Depends(admin_id),
    session: AsyncSession = Depends(get_db_session),
) -> None:
    try:
        await MoveService(session).move(member_id, payload.org_id, by=by)
    except (OrgError, LookupError) as exc:
        raise _http(exc) from exc
