"""Opening a model to every member the access rules allow."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException
from pydantic import BaseModel, Field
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
    # Stored in a BIGINT column; cap well below BIGINT max so a pathological value
    # 422s cleanly instead of erroring at the DB. 1e15 tokens is effectively unlimited.
    default_quota: int | None = Field(default=None, le=1_000_000_000_000_000)


def _config(m: ModelCatalog) -> dict[str, Any]:
    return {
        "slug": m.slug,
        "self_service_enabled": m.self_service_enabled,
        "self_service_default_quota": m.self_service_default_quota,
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
    if payload.enabled:
        if payload.default_quota is None or payload.default_quota <= 0:
            raise HTTPException(
                status_code=422,
                detail=_err("quota_required", "default_quota (>0) required when enabling self-service"),
            )
        m.self_service_enabled = True
        m.self_service_default_quota = payload.default_quota
    else:
        m.self_service_enabled = False
        # keep the stored quota so re-enabling pre-fills; not required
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
