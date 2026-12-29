"""Admin member management endpoints."""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ai_api.api.deps import admin_id, get_db_session, org_admins_too, require_admin_token
from ai_api.auth.identifier import validate_identifier
from ai_api.auth.sessions import revoke_all_for_member
from ai_api.models import (
    Allocation,
    AllocationStatus,
    Member,
    MemberProvider,
    MemberStatus,
    Session,
)
from ai_api.services.allocations import AllocationService
from ai_api.services.groups import GroupService, in_force
from ai_api.services.members import (
    CannotDeleteSelfError,
    LastAdminCannotDeleteError,
    LastAdminCannotDemoteError,
    MemberAlreadyExists,
    MemberService,
    PlatformAdminError,
)

router = APIRouter(dependencies=[Depends(require_admin_token)])


class CreateMemberRequest(BaseModel):
    # spec 055: login identifier — a username or an email (validated in-handler).
    email: str
    provider: MemberProvider
    display_name: str | None = None
    external_id: str | None = None
    initial_password: str | None = None
    send_invitation: bool = True


class UpdateMemberRequest(BaseModel):
    display_name: str | None = None
    status: MemberStatus | None = None
    is_admin: bool | None = None


class BulkDeleteRequest(BaseModel):
    member_ids: list[str]


class BulkCreateRequest(BaseModel):
    emails: str  # newline-separated email list


class BulkStatusRequest(BaseModel):
    member_ids: list[str]
    status: MemberStatus  # active | disabled


class BulkGroupsRequest(BaseModel):
    member_ids: list[str]
    add: list[str] = []
    remove: list[str] = []


class BulkAllocateRequest(BaseModel):
    member_ids: list[str]
    resource_model: str
    quota_tokens_per_month: int | None = None
    quota_cost_usd_per_month: Decimal | None = None


def _member_admin(m: Member) -> dict[str, Any]:
    return {
        "id": m.id,
        "email": m.email,
        "provider": m.provider,
        "external_id": m.external_id,
        "display_name": m.display_name,
        "status": m.status,
        "created_at": m.created_at.isoformat(),
        "disabled_at": m.disabled_at.isoformat() if m.disabled_at else None,
        "created_by": m.created_by,
        "has_password": m.password_hash is not None,
        "is_admin": m.is_admin,
        "is_temporary": m.is_temporary,
        "expires_at": m.expires_at.isoformat() if m.expires_at else None,
        "org_id": m.org_id,
        "is_org_admin": m.is_org_admin,
    }


@router.post("/members", status_code=status.HTTP_201_CREATED)
@org_admins_too
async def create_member(
    request: Request,
    payload: CreateMemberRequest,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    service = MemberService(session)
    try:
        created = await service.create(
            email=validate_identifier(payload.email),
            provider=payload.provider,
            display_name=payload.display_name,
            external_id=payload.external_id,
            initial_password=payload.initial_password,
            send_invitation=payload.send_invitation,
        )
    except MemberAlreadyExists as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": {"code": "member_exists", "message": str(exc)}},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": {"code": "bad_request", "message": str(exc)}},
        ) from exc

    body = _member_admin(created.member)
    if created.invitation_plaintext is not None:
        base_url = str(request.base_url).rstrip("/")
        body["invitation_url"] = f"{base_url}/auth/invitation/{created.invitation_plaintext}"
    return body


@router.get("/members")
@org_admins_too
async def list_members(
    provider: MemberProvider | None = Query(default=None),
    status_q: MemberStatus | None = Query(default=None, alias="status"),
    q: str | None = Query(default=None),
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    members = await MemberService(session).list(provider=provider, status=status_q, q=q)
    groups = await GroupService(session).labels_by_member([m.id for m in members])
    out = []
    for m in members:
        row = _member_admin(m)
        row["groups"] = groups.get(m.id, [])
        out.append(row)
    return out


@router.get("/members/{member_id}")
@org_admins_too
async def get_member(
    member_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    member = await MemberService(session).get(member_id)
    if member is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "not_found", "message": "member not found"}},
        )
    return _member_admin(member)


@router.patch("/members/{member_id}")
@org_admins_too
async def update_member(
    member_id: str,
    payload: UpdateMemberRequest,
    acting: Member | None = Depends(require_admin_token),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    if payload.is_admin is not None and acting is not None and not acting.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": {"code": "not_admin", "message": "only a platform admin can do this"}},
        )
    service = MemberService(session)
    member = await service.update(
        member_id, display_name=payload.display_name, status=payload.status
    )
    if member is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "not_found", "message": "member not found"}},
        )
    if payload.is_admin is not None:
        try:
            member = await service.set_is_admin(member_id, payload.is_admin)
        except LastAdminCannotDemoteError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "error": {
                        "code": "last_admin_cannot_demote",
                        "message": "at least one active admin must remain",
                    }
                },
            ) from exc
        if member is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error": {"code": "not_found", "message": "member not found"}},
            )
    return _member_admin(member)


@router.delete("/members/{member_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_member(
    member_id: str,
    session: AsyncSession = Depends(get_db_session),
    current_admin: Member | None = Depends(require_admin_token),
) -> None:
    try:
        ok = await MemberService(session).delete(
            member_id, acting_admin_id=current_admin.id if current_admin else None
        )
    except CannotDeleteSelfError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "error": {"code": "cannot_delete_self", "message": "cannot delete your own account"}
            },
        ) from exc
    except LastAdminCannotDeleteError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": {"code": "last_admin", "message": "at least one active admin must remain"}
            },
        ) from exc
    if not ok:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "not_found", "message": "member not found"}},
        )


@router.post("/members/bulk-delete")
async def bulk_delete_members(
    payload: BulkDeleteRequest,
    current_admin: Member | None = Depends(require_admin_token),
) -> dict[str, Any]:
    """Batch safe-delete. Each id is processed in its own transaction; one
    failure never rolls back or blocks the others (per-item independent)."""
    if not payload.member_ids:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": {"code": "bad_request", "message": "member_ids must not be empty"}},
        )
    from ai_api.db import get_sessionmaker

    acting_id = current_admin.id if current_admin else None
    sm = get_sessionmaker()
    results: list[dict[str, Any]] = []
    deleted = failed = 0
    for mid in payload.member_ids:
        reason: str | None = None
        try:
            async with sm() as s:
                ok = await MemberService(s).delete(mid, acting_admin_id=acting_id)
                await s.commit()
            if ok:
                results.append({"member_id": mid, "status": "deleted", "reason": None})
                deleted += 1
                continue
            reason = "not_found"
        except CannotDeleteSelfError:
            reason = "cannot_delete_self"
        except LastAdminCannotDeleteError:
            reason = "last_admin"
        except Exception:
            reason = "internal"
        results.append({"member_id": mid, "status": "failed", "reason": reason})
        failed += 1
    return {"deleted": deleted, "failed": failed, "results": results}


@router.post("/members/bulk-create")
@org_admins_too
async def bulk_create_members(
    request: Request,
    payload: BulkCreateRequest,
) -> dict[str, Any]:
    """Batch pre-create local_password members from a pasted identifier list
    (usernames or emails, spec 055). Each line is processed independently;
    results are classified created / exists / invalid / duplicate."""
    from ai_api.db import get_sessionmaker

    lines = [ln.strip().lower() for ln in payload.emails.splitlines()]
    lines = [ln for ln in lines if ln]
    if not lines:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": {"code": "bad_request", "message": "no emails provided"}},
        )

    base_url = str(request.base_url).rstrip("/")
    sm = get_sessionmaker()
    seen: set[str] = set()
    results: list[dict[str, Any]] = []
    counts = {"created": 0, "exists": 0, "invalid": 0, "duplicate": 0}

    for email in lines:
        if email in seen:
            results.append({"email": email, "status": "duplicate", "invitation_url": None})
            counts["duplicate"] += 1
            continue
        seen.add(email)
        try:
            validate_identifier(email)
        except Exception:
            results.append({"email": email, "status": "invalid", "invitation_url": None})
            counts["invalid"] += 1
            continue
        try:
            async with sm() as s:
                created = await MemberService(s).create(
                    email=email,
                    provider=MemberProvider.local_password,
                    send_invitation=True,
                    created_by="bulk-admin",
                )
                from ai_api.auth import audit
                from ai_api.models import ActorType, AuditEventType

                await audit.record(
                    s,
                    event_type=AuditEventType.member_created,
                    actor_type=ActorType.admin,
                    actor_id="bulk-admin",
                    target_type="member",
                    target_id=created.member.id,
                )
                invitation_url = (
                    f"{base_url}/auth/invitation/{created.invitation_plaintext}"
                    if created.invitation_plaintext
                    else None
                )
                await s.commit()
            results.append({"email": email, "status": "created", "invitation_url": invitation_url})
            counts["created"] += 1
        except MemberAlreadyExists:
            results.append({"email": email, "status": "exists", "invitation_url": None})
            counts["exists"] += 1
    return {**counts, "results": results}


@router.post("/members/bulk-status")
@org_admins_too
async def bulk_set_status(
    payload: BulkStatusRequest,
    current_admin: Member | None = Depends(require_admin_token),
) -> dict[str, Any]:
    """Batch enable/disable. Per-item independent transaction. Refuses to disable
    the last active admin (per item, recomputed as the batch proceeds)."""
    if not payload.member_ids:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": {"code": "bad_request", "message": "member_ids must not be empty"}},
        )
    from ai_api.db import get_sessionmaker

    sm = get_sessionmaker()
    acting = current_admin.id if current_admin else "admin"
    # Snapshot the active-admin pool once; shrink it as we disable so we never
    # zero it out (mirrors the single-delete last-admin guard).
    active_admin_ids: set[str] = set()
    if payload.status == MemberStatus.disabled:
        async with sm() as s:
            active_admin_ids = set(
                (
                    await s.execute(
                        select(Member.id).where(
                            Member.is_admin.is_(True), Member.status == MemberStatus.active
                        )
                    )
                ).scalars().all()
            )

    results: list[dict[str, Any]] = []
    changed = failed = 0
    for mid in payload.member_ids:
        try:
            if (
                payload.status == MemberStatus.disabled
                and mid in active_admin_ids
                and len(active_admin_ids) <= 1
            ):
                results.append({"member_id": mid, "status": "failed", "reason": "last_admin"})
                failed += 1
                continue
            async with sm() as s:
                member = await MemberService(s).update(mid, status=payload.status)
                if member is None:
                    await s.rollback()
                    results.append({"member_id": mid, "status": "failed", "reason": "not_found"})
                    failed += 1
                    continue
                from ai_api.auth import audit
                from ai_api.models import ActorType, AuditEventType

                await audit.record(
                    s,
                    event_type=(
                        AuditEventType.member_disabled
                        if payload.status == MemberStatus.disabled
                        else AuditEventType.member_enabled
                    ),
                    actor_type=ActorType.admin,
                    actor_id=acting,
                    target_type="member",
                    target_id=mid,
                )
                await s.commit()
            if payload.status == MemberStatus.disabled:
                active_admin_ids.discard(mid)
            results.append({"member_id": mid, "status": "changed", "reason": None})
            changed += 1
        except PlatformAdminError:
            results.append({"member_id": mid, "status": "failed", "reason": "platform_admin"})
            failed += 1
        except Exception:
            results.append({"member_id": mid, "status": "failed", "reason": "internal"})
            failed += 1
    return {"changed": changed, "failed": failed, "results": results}


@router.post("/members/bulk-groups")
@org_admins_too
async def bulk_groups(
    payload: BulkGroupsRequest,
    current_admin: Member | None = Depends(require_admin_token),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Put several people into, or take them out of, several groups (group ids)."""
    if not payload.member_ids or not (payload.add or payload.remove):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": {"code": "bad_request", "message": "choose people and groups"}},
        )
    svc = GroupService(session)
    by = current_admin.id if current_admin else None
    changed: set[str] = set()
    try:
        for group_id in payload.add:
            changed.update(await svc.add(group_id, payload.member_ids, by=by))
    except LookupError as exc:
        raise HTTPException(
            status_code=404, detail={"error": {"code": "not_found", "message": str(exc)}}
        ) from exc
    for group_id in payload.remove:
        changed.update(await svc.remove(group_id, payload.member_ids, by=by))
    results = [
        {"member_id": m, "status": "changed" if m in changed else "skipped", "reason": None}
        for m in payload.member_ids
    ]
    return {"changed": len(changed), "failed": 0, "results": results}


@router.get("/members/{member_id}/groups")
@org_admins_too
async def member_groups(
    member_id: str, session: AsyncSession = Depends(get_db_session)
) -> list[dict[str, Any]]:
    return [
        {
            "id": g.id,
            "name": g.name,
            "is_manager": gm.is_manager,
            "source": gm.source,
            "added_at": gm.added_at.isoformat(),
            "active": in_force(g),
        }
        for g, gm in await GroupService(session).details_of(member_id)
    ]


@router.post("/members/bulk-allocate")
async def bulk_allocate(
    payload: BulkAllocateRequest,
    current_admin: Member | None = Depends(require_admin_token),
) -> dict[str, Any]:
    """Batch grant a model to members (creates an allocation + default key each).
    Members that already have an active allocation for the model are skipped."""
    if not payload.member_ids:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": {"code": "bad_request", "message": "member_ids must not be empty"}},
        )
    if not payload.resource_model.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": {"code": "bad_request", "message": "resource_model is required"}},
        )
    from ai_api.db import get_sessionmaker

    sm = get_sessionmaker()
    acting = current_admin.id if current_admin else "admin"
    results: list[dict[str, Any]] = []
    granted = skipped = failed = 0
    for mid in payload.member_ids:
        try:
            async with sm() as s:
                existing = (
                    await s.execute(
                        select(func.count())
                        .select_from(Allocation)
                        .where(
                            Allocation.member_id == mid,
                            Allocation.resource_model == payload.resource_model,
                            Allocation.status == AllocationStatus.active,
                        )
                    )
                ).scalar_one()
                if existing:
                    results.append({"member_id": mid, "status": "skipped", "reason": "already_has"})
                    skipped += 1
                    continue
                member = await s.get(Member, mid)
                if member is None:
                    results.append({"member_id": mid, "status": "failed", "reason": "not_found"})
                    failed += 1
                    continue
                await AllocationService(s).create(
                    member_id=mid,
                    resource_model=payload.resource_model,
                    quota_tokens_per_month=payload.quota_tokens_per_month,
                    quota_cost_usd_per_month=payload.quota_cost_usd_per_month,
                    created_by=acting,
                )
                await s.commit()
            results.append({"member_id": mid, "status": "granted", "reason": None})
            granted += 1
        except Exception:
            results.append({"member_id": mid, "status": "failed", "reason": "internal"})
            failed += 1
    return {"granted": granted, "skipped": skipped, "failed": failed, "results": results}


@router.get("/members/{member_id}/sessions")
@org_admins_too
async def list_member_sessions(
    member_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    member = await MemberService(session).get(member_id)
    if member is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "not_found", "message": "member not found"}},
        )
    rows = (
        await session.execute(
            select(Session)
            .where(Session.member_id == member_id)
            .order_by(Session.last_seen_at.desc())
        )
    ).scalars().all()
    return [
        {
            "id": s.id,
            "member_id": s.member_id,
            "created_at": s.created_at.isoformat(),
            "last_seen_at": s.last_seen_at.isoformat(),
            "expires_at": s.expires_at.isoformat(),
            "source_ip": s.source_ip,
            "user_agent": s.user_agent,
            "status": s.status,
        }
        for s in rows
    ]


@router.delete("/members/{member_id}/sessions", status_code=status.HTTP_204_NO_CONTENT)
@org_admins_too
async def revoke_member_sessions(
    member_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> None:
    await revoke_all_for_member(session, member_id, reason="manual")


@router.post("/members/{member_id}/make-permanent")
@org_admins_too
async def make_permanent(
    member_id: str,
    by: str | None = Depends(admin_id),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """A temporary account becomes an ordinary one: no end, and the usual monthly quota."""
    member = await MemberService(session).make_permanent(member_id, by=by)
    if member is None:
        raise HTTPException(
            status_code=404, detail={"error": {"code": "not_found", "message": "member not found"}}
        )
    return _member_admin(member)
