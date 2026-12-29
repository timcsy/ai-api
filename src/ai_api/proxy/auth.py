"""Proxy authentication: extract Bearer token → resolve allocation → check status."""
from __future__ import annotations

from dataclasses import dataclass

from fastapi import Header, HTTPException, status

from ai_api.models import Allocation, AllocationStatus
from ai_api.services.allocations import AllocationService


@dataclass(frozen=True)
class AllocationLookup:
    allocation: Allocation


def _unauthorized(message: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"error": {"code": "unauthorized", "message": message}},
    )


KEY_EXPIRED = (
    "這把金鑰已失效（公用電腦的登入只有 12 小時，或太久沒有使用）。"
    "請重新登入：在這台電腦重新執行安裝指令，或到網站的「開始使用」建立新的。"
)


async def explain_unusable(token: str, service: AllocationService) -> tuple[str, str]:
    """(code, message) for a token that no longer works."""
    if await service.account_ended(token):
        return "account_ended", "這個暫時帳號已到期，金鑰也一起停用。需要繼續使用請找主辦人。"
    if await service.token_ran_out(token):
        return "key_expired", KEY_EXPIRED
    return "unauthorized", "invalid credential"


def _forbidden_revoked() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={
            "error": {
                "code": "allocation_revoked",
                "message": "allocation has been revoked",
            }
        },
    )


def parse_bearer_token(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise _unauthorized("missing bearer token")
    token = authorization.split(" ", 1)[1].strip()
    if not token:
        raise _unauthorized("empty bearer token")
    return token


async def resolve_allocation(
    token: str, service: AllocationService
) -> Allocation:
    allocation = await service.lookup_by_token(token)
    if allocation is None:
        raise _unauthorized("invalid credential")
    if allocation.status == AllocationStatus.revoked:
        raise _forbidden_revoked()
    return allocation


async def require_allocation_header(
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> str:
    """Return the plaintext token; lookup happens later (needs DB session)."""
    return parse_bearer_token(authorization)
