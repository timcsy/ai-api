"""Shared FastAPI dependencies."""
from __future__ import annotations

from collections.abc import AsyncIterator

from fastapi import Cookie, Depends, Header, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from ai_api.auth.sessions import SESSION_COOKIE_NAME, validate_session
from ai_api.config import Settings, get_settings
from ai_api.db import get_sessionmaker
from ai_api.models import Member, MemberStatus

ADMIN_TOKEN_HEADER = "X-Admin-Token"
CSRF_COOKIE = "aiapi_csrf"
CSRF_HEADER = "X-CSRF-Token"


async def require_admin(
    x_admin_token: str | None = Header(default=None, alias=ADMIN_TOKEN_HEADER),
    session_cookie: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
) -> Member | None:
    """Pass if either X-Admin-Token is valid OR session belongs to is_admin Member.

    Returns:
        ``Member`` for the session path (so endpoints can attribute audit);
        ``None`` for the token path (no Member context).

    Raises:
        401 if neither auth path succeeds.
        403 if member is logged in but not admin / not active.
    """
    settings = get_settings()
    # Path 1: X-Admin-Token (existing behaviour — keeps 274 tests passing)
    if x_admin_token and x_admin_token == settings.admin_bootstrap_token:
        return None

    # Path 2: session-with-admin
    if session_cookie:
        sm = get_sessionmaker()
        async with sm() as s:
            member = await validate_session(s, session_cookie)
            await s.commit()
        if member is not None:
            if member.status != MemberStatus.active:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={
                        "error": {
                            "code": "member_disabled",
                            "message": f"member status is {member.status.value}, not active",
                        }
                    },
                )
            if not member.is_admin:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={
                        "error": {"code": "not_admin", "message": "admin role required"}
                    },
                )
            return member

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={
            "error": {
                "code": "unauthorized",
                "message": "admin auth required (X-Admin-Token or admin session)",
            }
        },
    )


# Alias for backwards compatibility: 30 existing admin endpoints use
# ``Depends(require_admin_token)``; they now accept either token or
# admin session. 274 existing admin_headers tests pass unchanged.
require_admin_token = require_admin


async def get_db_session() -> AsyncIterator[AsyncSession]:
    sm = get_sessionmaker()
    async with sm() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


def get_settings_dep() -> Settings:
    return get_settings()


async def current_member(
    request: Request,
    session_cookie: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
) -> Member:
    """Resolve current Member from session cookie. 401 if not authenticated."""
    sm = get_sessionmaker()
    async with sm() as s:
        member = await validate_session(s, session_cookie or "")
        await s.commit()
    if member is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": {"code": "unauthorized", "message": "session required"}},
        )
    return member


async def require_csrf(
    request: Request,
    csrf_cookie: str | None = Cookie(default=None, alias=CSRF_COOKIE),
    x_csrf_token: str | None = Header(default=None, alias=CSRF_HEADER),
) -> None:
    """Double-submit cookie CSRF protection for mutating member endpoints."""
    if not csrf_cookie or not x_csrf_token or csrf_cookie != x_csrf_token:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": {"code": "csrf_failed", "message": "CSRF check failed"}},
        )


async def require_active_member(
    member: Member = Depends(current_member),
) -> Member:
    """current_member + enforce status=active. Returns Member or raises 403."""
    if member.status != MemberStatus.active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "error": {
                    "code": "member_disabled",
                    "message": f"member status is {member.status.value}, not active",
                }
            },
        )
    return member


async def admin_id(admin: Member | None = Depends(require_admin_token)) -> str | None:
    """The signed-in admin's id; None for the bootstrap token."""
    return admin.id if admin else None
