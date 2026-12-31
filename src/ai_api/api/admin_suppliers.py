"""Admin endpoints for suppliers, their models, and switching between them (spec 070)."""
from __future__ import annotations

from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ai_api.api.deps import get_db_session, require_admin_token
from ai_api.services import suppliers

router = APIRouter(dependencies=[Depends(require_admin_token)])


def _err(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status, detail={"error": {"code": code, "message": message}})


async def _find(db: AsyncSession, kind: str, key: str) -> Any:
    row = await suppliers.find(db, kind, key)
    if row is None:
        raise _err(404, "not_found", "找不到這一筆，可能已經被移除")
    return row


def _refused(exc: suppliers.RefusedError) -> HTTPException:
    return _err(409, "refused", str(exc))


class SupplierIn(BaseModel):
    name: str = Field(min_length=1, max_length=64)


class SupplierPatch(BaseModel):
    name: str = Field(default="", min_length=1, max_length=64)
    amount: float | None = Field(default=None, gt=0, lt=1e12)
    currency: Literal["TWD", "USD"] = "TWD"
    start_date: date | None = None
    end_date: date | None = None
    enabled: bool = True
    points_per_usd: float | None = Field(default=None, gt=0, lt=1e7)
    twd_per_point: float | None = Field(default=None, gt=0, lt=1e5)


class ModelIn(BaseModel):
    credential_id: str
    name: str = Field(min_length=1, max_length=128)


class KeyIn(BaseModel):
    credential_id: str


class SourceIn(BaseModel):
    slug: str
    supplier_model_id: str
    acknowledge_billable: bool = False


class PublishIn(BaseModel):
    supplier_model_id: str
    display_name: str = Field(min_length=1, max_length=128)
    acknowledge_billable: bool = False


@router.get("/suppliers")
async def list_suppliers(db: AsyncSession = Depends(get_db_session)) -> list[dict[str, Any]]:
    return await suppliers.overview(db)


@router.post("/suppliers", status_code=201)
async def create_supplier(body: SupplierIn, db: AsyncSession = Depends(get_db_session)) -> dict[str, Any]:
    try:
        s = await suppliers.create(db, body.name)
    except suppliers.RefusedError as exc:
        await db.rollback()
        raise _refused(exc) from exc
    return {"id": s.id, "name": s.name}


@router.patch("/suppliers/{supplier_id}")
async def update_supplier(
    supplier_id: str, body: SupplierPatch, db: AsyncSession = Depends(get_db_session)
) -> dict[str, Any]:
    s = await _find(db, "supplier", supplier_id)
    values = body.model_dump(exclude_unset=True)
    start = values.get("start_date", s.start_date)
    end = values.get("end_date", s.end_date)
    if start and end and end < start:
        raise _err(422, "bad_period", "結束日不能早於開始日")
    try:
        await suppliers.update(db, s, values)
    except suppliers.RefusedError as exc:
        await db.rollback()
        raise _refused(exc) from exc
    return {"id": supplier_id}


@router.delete("/suppliers/{supplier_id}", status_code=204)
async def delete_supplier(supplier_id: str, db: AsyncSession = Depends(get_db_session)) -> Response:
    try:
        await suppliers.remove(db, await _find(db, "supplier", supplier_id))
    except suppliers.RefusedError as exc:
        raise _refused(exc) from exc
    return Response(status_code=204)


@router.post("/suppliers/{supplier_id}/keys")
async def move_key(
    supplier_id: str, body: KeyIn, db: AsyncSession = Depends(get_db_session)
) -> dict[str, Any]:
    to = await _find(db, "supplier", supplier_id)
    try:
        await suppliers.move_key(db, await _find(db, "key", body.credential_id), to)
    except suppliers.RefusedError as exc:
        raise _refused(exc) from exc
    return {"id": supplier_id}


@router.get("/supplier-models/available")
async def available_models(
    credential_id: str, db: AsyncSession = Depends(get_db_session)
) -> dict[str, Any]:
    key = await _find(db, "key", credential_id)
    try:
        return {"names": await suppliers.available(key)}
    except suppliers.RefusedError as exc:
        raise _err(502, "no_list", str(exc)) from exc


@router.post("/supplier-models", status_code=201)
async def add_model(body: ModelIn, db: AsyncSession = Depends(get_db_session)) -> dict[str, Any]:
    m = await suppliers.add_model(db, await _find(db, "key", body.credential_id), body.name)
    return {"id": m.id, "upstream_model": m.upstream_model}


@router.delete("/supplier-models/{model_id}", status_code=204)
async def delete_model(model_id: str, db: AsyncSession = Depends(get_db_session)) -> Response:
    try:
        await suppliers.remove_model(db, await _find(db, "model", model_id))
    except suppliers.RefusedError as exc:
        raise _refused(exc) from exc
    return Response(status_code=204)


@router.get("/model-sources")
async def model_sources(db: AsyncSession = Depends(get_db_session)) -> dict[str, Any]:
    return await suppliers.sources(db)


@router.post("/model-sources")
async def publish_model(body: PublishIn, db: AsyncSession = Depends(get_db_session)) -> dict[str, Any]:
    source = await _find(db, "model", body.supplier_model_id)
    return await suppliers.publish(db, source, body.display_name.strip(), paid_ok=body.acknowledge_billable)


@router.put("/model-sources")
async def switch_source(body: SourceIn, db: AsyncSession = Depends(get_db_session)) -> dict[str, Any]:
    model = await _find(db, "catalog", body.slug)
    source = await _find(db, "model", body.supplier_model_id)
    return await suppliers.switch(db, model, source, paid_ok=body.acknowledge_billable)
