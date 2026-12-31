"""Opening a model to every member the access rules allow."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from ai_api.api.deps import get_db_session, require_admin_token
from ai_api.auth.audit import record as audit_record
from ai_api.models import (
    ActorType,
    AuditEventType,
    ModelCatalog,
)

router = APIRouter(dependencies=[Depends(require_admin_token)])


def _err(code: str, message: str) -> dict[str, Any]:
    return {"error": {"code": code, "message": message}}


class SelfServiceUpdate(BaseModel):
    enabled: bool


def _config(m: ModelCatalog) -> dict[str, Any]:
    return {
        "slug": m.slug,
        "self_service_enabled": m.self_service_enabled,
    }


@router.patch("/catalog/models/{slug:path}/self-service")
async def patch_self_service(
    slug: str,
    payload: SelfServiceUpdate = Body(...),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    m = await session.get(ModelCatalog, slug)
    if m is None:
        raise HTTPException(status_code=404, detail=_err("not_found", "model not found"))
    m.self_service_enabled = payload.enabled
    await session.flush()
    await audit_record(
        session,
        event_type=AuditEventType.model_access_policy_updated,
        actor_type=ActorType.admin,
        actor_id=None,
        target_type="model",
        target_id=slug,
        details={"self_service": _config(m)},
    )
    return _config(m)
