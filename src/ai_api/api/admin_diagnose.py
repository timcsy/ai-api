"""Phase 5.1: admin diagnostic endpoints — visibility evaluation.

Pure read; no audit. Backs the "為何 X 看不到 Y" UX.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai_api.api.deps import get_db_session, require_admin_token
from ai_api.models import (
    Member,
    MemberStatus,
    ModelCatalog,
)
from ai_api.services.model_access import ModelAccessService

router = APIRouter(dependencies=[Depends(require_admin_token)])


def _err(code: str, message: str) -> dict[str, Any]:
    return {"error": {"code": code, "message": message}}


@router.get("/diagnose/visibility")
async def diagnose_visibility(
    member_id: str = Query(...),
    model_slug: str = Query(...),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    member = await session.get(Member, member_id)
    if member is None:
        raise HTTPException(status_code=404, detail=_err("not_found", "member not found"))
    model = await session.get(ModelCatalog, model_slug)
    if model is None:
        raise HTTPException(status_code=404, detail=_err("not_found", "model not found"))

    return (await ModelAccessService(session).explain(member, [model]))[0]


@router.get("/members/{member_id}/visible-models")
async def list_visible_models(
    member_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    member = await session.get(Member, member_id)
    if member is None:
        raise HTTPException(status_code=404, detail=_err("not_found", "member not found"))
    if member.status != MemberStatus.active:
        # disabled members see nothing
        return []

    models = list(await session.scalars(select(ModelCatalog).order_by(ModelCatalog.slug)))
    visible = await ModelAccessService(session).visible_to_member(member, models)
    return [{"slug": m.slug, "display_name": m.display_name, "provider": m.provider} for m in visible]
