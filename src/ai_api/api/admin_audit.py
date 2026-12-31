"""Phase 5+: admin audit log viewer endpoint."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from ai_api.api.deps import get_db_session, org_admins_too, require_admin_token
from ai_api.models import ActorType, AuditEventType, AuthAuditLog
from ai_api.services import people

router = APIRouter(dependencies=[Depends(require_admin_token)])

# High-frequency routine system events that flood the log (the anomaly detector
# runs every 5 min). Hidden by default; the UI has a "show routine events" toggle.
ROUTINE_EVENT_TYPES = frozenset({AuditEventType.anomaly_detector_run})


def _member_ids(r: AuthAuditLog) -> set[str]:
    """Everyone a row is about, wherever it names them."""
    details = r.details or {}
    several = details.get("member_ids")
    found = [r.actor_id, r.target_id, details.get("member_id"), *(several if isinstance(several, list) else [])]
    return {i for i in found if isinstance(i, str)}


@router.get("/audit")
@org_admins_too
async def list_audit(
    actor_type: ActorType | None = Query(default=None),
    actor_id: str | None = Query(default=None),
    event_type: AuditEventType | None = Query(default=None),
    target_type: str | None = Query(default=None),
    target_id: str | None = Query(default=None),
    since: datetime | None = Query(default=None, description="ISO 8601 inclusive lower bound"),
    until: datetime | None = Query(default=None, description="ISO 8601 exclusive upper bound"),
    include_routine: bool = Query(
        default=False, description="include high-frequency routine system events"
    ),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    stmt = select(AuthAuditLog).order_by(desc(AuthAuditLog.created_at))
    # Hide routine noise by default — unless the caller explicitly filters for one
    # of those event types (then they clearly want it).
    if not include_routine and event_type is None:
        stmt = stmt.where(AuthAuditLog.event_type.not_in(ROUTINE_EVENT_TYPES))
    if actor_type is not None:
        stmt = stmt.where(AuthAuditLog.actor_type == actor_type)
    if actor_id is not None:
        stmt = stmt.where(AuthAuditLog.actor_id == actor_id)
    if event_type is not None:
        stmt = stmt.where(AuthAuditLog.event_type == event_type)
    if target_type is not None:
        stmt = stmt.where(AuthAuditLog.target_type == target_type)
    if target_id is not None:
        stmt = stmt.where(AuthAuditLog.target_id == target_id)
    if since is not None:
        stmt = stmt.where(AuthAuditLog.created_at >= since)
    if until is not None:
        stmt = stmt.where(AuthAuditLog.created_at < until)
    rows = list((await session.execute(stmt.limit(limit).offset(offset))).scalars().all())
    who = await people.labels(session, set().union(*map(_member_ids, rows)))
    return {
        "limit": limit,
        "people": who,
        "offset": offset,
        "rows": [
            {
                "id": r.id,
                "event_type": r.event_type.value,
                "actor_type": r.actor_type.value,
                "actor_id": r.actor_id,
                "target_type": r.target_type,
                "target_id": r.target_id,
                "source_ip": r.source_ip,
                "request_id": r.request_id,
                "created_at": r.created_at.isoformat(),
                "details": r.details,
                "redacted_message": r.redacted_message,
            }
            for r in rows
        ],
    }


@router.get("/audit/event-types")
@org_admins_too
async def list_event_types() -> list[str]:
    """Vocabulary endpoint for the audit filter UI."""
    return sorted(e.value for e in AuditEventType)
