"""The admin's first page, and money per member (spec 071)."""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ai_api.api.deps import get_db_session, require_admin_token
from ai_api.services import admin_overview, budget_gate

router = APIRouter(dependencies=[Depends(require_admin_token)])


class ExtraIn(BaseModel):
    amount_usd: float = Field(gt=0, lt=10_000)
    note: str = Field(default="", max_length=200)


@router.get("/overview")
async def get_overview(db: AsyncSession = Depends(get_db_session)) -> dict[str, Any]:
    return await admin_overview.overview(db)


@router.get("/members/money")
async def get_members_money(db: AsyncSession = Depends(get_db_session)) -> dict[str, Any]:
    return await admin_overview.money(db)


@router.get("/members/{member_id}/money")
async def get_member_money(member_id: str, db: AsyncSession = Depends(get_db_session)) -> dict[str, Any]:
    return await admin_overview.person(db, member_id)


@router.post("/members/{member_id}/extra", status_code=201)
async def give_extra(
    member_id: str, body: ExtraIn, db: AsyncSession = Depends(get_db_session)
) -> dict[str, Any]:
    try:
        amount = Decimal(str(body.amount_usd)).quantize(Decimal("0.01"))
        return {"id": await budget_gate.give(db, member_id, amount, body.note.strip())}
    except budget_gate.TopupUnavailableError as exc:
        raise HTTPException(409, detail={"error": {"code": "unavailable", "message": str(exc)}}) from exc


@router.delete("/members/{member_id}/extra/{extra_id}", status_code=204)
async def take_back_extra(
    member_id: str, extra_id: str, db: AsyncSession = Depends(get_db_session)
) -> Response:
    if not await budget_gate.take_back(db, member_id, extra_id):
        raise HTTPException(404, detail={"error": {"code": "not_found", "message": "找不到這筆，可能已經收回"}})
    return Response(status_code=204)
