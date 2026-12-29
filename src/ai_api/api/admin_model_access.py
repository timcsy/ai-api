"""Phase 5 US3: admin endpoint to set a model's access policy.

Contract: specs/012-multi-provider-access/contracts/model-access.yaml
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ai_api.api.deps import get_db_session, require_admin_token
from ai_api.auth.audit import record as audit_record
from ai_api.models import ActorType, AuditEventType, DefaultAccess, ModelCatalog
from ai_api.services.groups import GroupError, GroupService
from ai_api.services.model_roles import Role, RoleConflictError, set_role
from ai_api.services.organizations import OrganizationService

router = APIRouter(dependencies=[Depends(require_admin_token)])


class AccessPolicyUpdate(BaseModel):
    default_access: DefaultAccess | None = None
    allowed_groups: list[str] | None = Field(default=None)
    denied_groups: list[str] | None = Field(default=None)
    org_ids: list[str] | None = Field(default=None)  # [] → every organisation


def _err(code: str, message: str) -> dict[str, Any]:
    return {"error": {"code": code, "message": message}}


def _snapshot(m: ModelCatalog) -> dict[str, Any]:
    return {
        "slug": m.slug,
        "default_access": m.default_access.value,
        "allowed_groups": list(m.allowed_groups or []),
        "denied_groups": list(m.denied_groups or []),
        "org_ids": list(m.org_ids or []),
    }


@router.patch("/catalog/models/{slug:path}/access")
async def patch_model_access(
    slug: str,
    payload: AccessPolicyUpdate = Body(...),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    m = await session.get(ModelCatalog, slug)
    if m is None:
        raise HTTPException(status_code=404, detail=_err("not_found", "model not found"))
    if payload.default_access is not None:
        m.default_access = payload.default_access
    try:
        await GroupService(session).require(
            [*(payload.allowed_groups or []), *(payload.denied_groups or [])]
        )
    except GroupError as exc:
        raise HTTPException(status_code=422, detail=_err(exc.code, str(exc))) from exc
    if payload.allowed_groups is not None:
        m.allowed_groups = payload.allowed_groups
    if payload.denied_groups is not None:
        m.denied_groups = payload.denied_groups
    if payload.org_ids is not None:
        known = {o.id for o in await OrganizationService(session).every()}
        if set(payload.org_ids) - known:
            raise HTTPException(status_code=422, detail=_err("unknown_org", "no such organization"))
        m.org_ids = payload.org_ids or None
    await session.flush()
    await audit_record(
        session,
        event_type=AuditEventType.model_access_policy_updated,
        actor_type=ActorType.admin,
        target_type="model_catalog",
        target_id=slug,
        details=_snapshot(m),
    )
    return _snapshot(m)


class RoleUpdate(BaseModel):
    role: Role | None
    install_default: bool = False


@router.patch("/catalog/models/{slug:path}/role")
async def patch_model_role(
    slug: str,
    payload: RoleUpdate = Body(...),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Spec 058: classify a model and optionally make it the default for new installs."""
    m = await session.get(ModelCatalog, slug)
    if m is None:
        raise HTTPException(status_code=404, detail=_err("not_found", "model not found"))
    try:
        await set_role(session, m, payload.role, as_default=payload.install_default)
    except RoleConflictError as exc:
        raise HTTPException(status_code=409, detail=_err(exc.code, str(exc))) from exc
    snapshot = {"slug": m.slug, "role": m.role, "is_install_default": m.is_install_default}
    await audit_record(
        session,
        event_type=AuditEventType.model_access_policy_updated,
        actor_type=ActorType.admin,
        target_type="model_catalog",
        target_id=slug,
        details={"action": "role", **snapshot},
    )
    return snapshot
