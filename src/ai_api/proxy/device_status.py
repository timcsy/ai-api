"""What the Codex helper asks with its computer's key: GET /v1/device/status, the
view of its own member (spec 068), GET /v1/device/plugins and /neon, and DELETE /v1/device (spec 069)."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from ai_api.api.deps import get_db_session
from ai_api.proxy.auth import explain_unusable, parse_bearer_token
from ai_api.services import codex_plugins
from ai_api.services.allocations import AllocationService
from ai_api.services.device_status import device_status
from ai_api.services.members import MemberService

router = APIRouter()

DEVICE_KINDS = ("own_device", "public_device")


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


async def _look_up(
    authorization: str | None, session: AsyncSession
) -> tuple[str, str | None, datetime | None] | JSONResponse:
    """Whose key it is, its kind and its end; or why it is no good."""
    try:
        token = parse_bearer_token(authorization)
    except HTTPException as exc:
        d: Any = exc.detail
        return _error(exc.status_code, d["error"]["code"], d["error"]["message"])
    service = AllocationService(session)
    key = await service.lookup_credential_by_token(token)
    if key is None:
        code, message = await explain_unusable(token, service)
        return _error(401, code, message)
    member_id, kind, expires_at = key.member_id, key.kind, key.expires_at
    # Looking is not using: undo "last used", or a forgotten computer never looks idle.
    await session.rollback()
    return member_id, kind, expires_at


@router.get("/device/neon", response_class=FileResponse)
@router.get("/device/plugins", response_class=FileResponse)
async def read_plugins(
    request: Request,
    have: str = "",
    authorization: str | None = Header(default=None, alias="Authorization"),
    session: AsyncSession = Depends(get_db_session),
) -> Any:
    """The plugin list for a Codex that could not get it; 204 if `have` is the newest."""
    found = await _look_up(authorization, session)
    if isinstance(found, JSONResponse):
        return found
    copy = codex_plugins.current("neon" if request.url.path.endswith("/neon") else "plugins")
    if copy is None:
        return _error(404, "not_found", "not available here")
    if copy[1] == have:
        return Response(status_code=204)
    return FileResponse(copy[0], media_type="application/zip")


@router.get("/device/status")
async def read_device_status(
    authorization: str | None = Header(default=None, alias="Authorization"),
    session: AsyncSession = Depends(get_db_session),
) -> Any:
    found = await _look_up(authorization, session)
    if isinstance(found, JSONResponse):
        return found
    member_id, kind, expires_at = found
    if kind not in DEVICE_KINDS:  # a key inside a program may be in other hands
        return _error(403, "not_a_device", "這把金鑰不是在電腦上登入取得的，不能查詢用量。")
    member = await MemberService(session).get(member_id)
    if member is None:
        return _error(401, "invalid_token", "找不到這個帳號。")
    return await device_status(
        session, member_id=member_id, name=member.display_name or member.email, kind=kind, expires_at=expires_at
    )


@router.delete("/device", status_code=204, response_model=None, response_class=Response)
async def sign_out_device(
    authorization: str | None = Header(default=None, alias="Authorization"),
    session: AsyncSession = Depends(get_db_session),
) -> Any:
    """The computer signs out: the key it is asked with stops working, no other."""
    found = await _look_up(authorization, session)
    if isinstance(found, JSONResponse):
        return found
    if found[1] not in DEVICE_KINDS:
        return _error(403, "not_a_device", "這把金鑰不是在電腦上登入取得的，請到平台停用。")
    service = AllocationService(session)
    key = await service.lookup_credential_by_token(parse_bearer_token(authorization))
    if key is not None:
        await service.revoke_credential(key.id)
    return Response(status_code=204)
