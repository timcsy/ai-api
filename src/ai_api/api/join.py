"""Joining a group with a code (spec 063 US2). Contract: specs/063-groups/contracts/api.md

Refusals are returned, not raised: raising would undo the record of the attempt.
"""
from __future__ import annotations

from datetime import UTC
from typing import Any

from fastapi import APIRouter, Cookie, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ai_api.api.auth import client_ip, error_response, set_session_cookie
from ai_api.api.deps import current_member, get_db_session, require_csrf
from ai_api.auth import audit, local, policy, sessions
from ai_api.auth.ratelimit import record_bad_code, too_many_bad_codes
from ai_api.models import ActorType, AuditEventType
from ai_api.services.join_codes import CodeError, JoinCodeService, new_accounts_allowed
from ai_api.services.members import MemberService

router = APIRouter(prefix="/auth/join")


class CodeIn(BaseModel):
    code: str = Field(min_length=1, max_length=64)


class AccountIn(CodeIn):
    display_name: str = Field(min_length=1, max_length=64)
    password: str = Field(max_length=256)


async def _refused(session: AsyncSession, request: Request) -> Response | None:
    ip = client_ip(request)
    if not await policy.is_source_allowed(session, ip):
        return error_response("source_not_allowed", "這個網路不能使用本平台。", 401)
    if await too_many_bad_codes(session, ip):
        return error_response("rate_limited", "輸入錯誤的次數太多，請一分鐘後再試。", 429)
    return None


async def _bad(session: AsyncSession, request: Request, exc: CodeError) -> Response:
    if exc.status == 404:
        await record_bad_code(session, client_ip(request))
    return error_response(exc.code, str(exc), exc.status)


def _iso(t: Any) -> str | None:
    return (t if t.tzinfo else t.replace(tzinfo=UTC)).isoformat() if t else None


@router.post("/check", response_model=None)
async def check_code(
    payload: CodeIn, request: Request, session: AsyncSession = Depends(get_db_session)
) -> Response | dict[str, Any]:
    if refused := await _refused(session, request):
        return refused
    try:
        _, g = await JoinCodeService(session).look_up(payload.code)
    except CodeError as exc:
        return await _bad(session, request, exc)
    return {
        "group": g.name,
        "note": g.note,
        "starts_at": _iso(g.starts_at),
        "ends_at": _iso(g.ends_at),
        "new_accounts": new_accounts_allowed(g),
    }


@router.post("", response_model=None, dependencies=[Depends(require_csrf)])
async def join(
    payload: CodeIn,
    request: Request,
    member: Any = Depends(current_member),
    session: AsyncSession = Depends(get_db_session),
) -> Response | dict[str, Any]:
    if refused := await _refused(session, request):
        return refused
    svc = JoinCodeService(session)
    try:
        row, g = await svc.look_up(payload.code, member_id=member.id)
    except CodeError as exc:
        return await _bad(session, request, exc)
    try:
        await svc.join(row, g, member.id)
    except CodeError as exc:
        return await _bad(session, request, exc)
    return {"group": g.name}


@router.post("/account", response_model=None)
async def join_with_new_account(
    payload: AccountIn,
    request: Request,
    session_cookie: str | None = Cookie(default=None, alias=sessions.SESSION_COOKIE_NAME),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    if refused := await _refused(session, request):
        return refused
    if session_cookie and await sessions.validate_session(session, session_cookie):
        return error_response("signed_in", "你已經登入，直接用目前的帳號加入即可。", 409)
    name = " ".join(payload.display_name.split())
    if not name:
        return error_response("invalid_name", "請填寫名稱。", 422)
    try:
        local.enforce_policy(payload.password)
    except ValueError:
        return error_response(
            "weak_password", f"密碼至少 {local.MIN_LENGTH} 個字，而且不能是常見的密碼。", 400
        )
    svc = JoinCodeService(session)
    try:
        row, g = await svc.look_up(payload.code)
    except CodeError as exc:
        return await _bad(session, request, exc)
    if not new_accounts_allowed(g):
        return error_response("members_only", "這個加入碼只給已有帳號的人使用，請先登入。", 409)
    member = await MemberService(session).create_temporary(
        display_name=name, password=payload.password, expires_at=g.ends_at, created_by=f"code:{row.id}",
        org_id=g.org_id,
    )
    await svc.join(row, g, member.id)
    issued = await sessions.create_session(
        session,
        member.id,
        source_ip=client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    await audit.record(
        session,
        event_type=AuditEventType.member_created,
        actor_type=ActorType.member,
        actor_id=member.id,
        target_type="member",
        target_id=member.id,
        source_ip=client_ip(request),
        details={"temporary": True, "group_id": g.id, "code_id": row.id},
    )
    response = JSONResponse(status_code=201, content={"login_name": member.email})
    set_session_cookie(response, issued.plaintext)
    return response
