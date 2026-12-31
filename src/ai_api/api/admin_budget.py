"""Admin endpoints for the annual budget (spec 059, shadow mode)."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from ai_api.api.deps import get_db_session, require_admin_token
from ai_api.auth import audit
from ai_api.models import ActorType, AuditEventType, BudgetConfig
from ai_api.services import budget, budget_gate, spending, suppliers

router = APIRouter(dependencies=[Depends(require_admin_token)])

Weight = Annotated[int, Field(ge=0, le=1000)]


class BudgetIn(BaseModel):
    total_amount: float = Field(gt=0, lt=1e12)
    currency: Literal["TWD", "USD"]
    twd_per_usd: float = Field(gt=0, lt=10_000)
    start_date: date
    end_date: date
    month_weights: list[Weight] = Field(min_length=12, max_length=12)
    reserve_percent: int = Field(ge=0, le=50)
    borrow_percent: int = Field(ge=0, le=100)
    member_daily_alert_usd: float | None = Field(default=None, gt=0, lt=1e6)
    member_alerts_enabled: bool
    enforce: bool = False
    advanced_allowance_usd: float | None = Field(default=None, gt=0, lt=1e6)
    topup_max_usd: float | None = Field(default=None, gt=0, lt=1e6)
    topup_max_count: int = Field(default=2, ge=0, le=20)
    topup_pool_percent: int = Field(default=15, ge=0, le=100)
    member_daily_cap_usd: float | None = Field(default=None, gt=0, lt=1e6)
    fallback_quota_usd: float | None = Field(default=None, gt=0, lt=1e6)

    @model_validator(mode="after")
    def _check(self) -> BudgetIn:
        if not budget.usable_period(self.start_date, self.end_date):
            raise ValueError("期間須為一個月到兩年")
        if not any(self.month_weights):
            raise ValueError("至少要有一個月的比重大於 0")
        return self


def _apply(cfg: BudgetConfig, body: BudgetIn) -> BudgetConfig:
    for name, value in body.model_dump().items():
        setattr(cfg, name, Decimal(str(value)) if isinstance(value, float) else value)
    return cfg


async def _from_suppliers(db: AsyncSession, cfg: BudgetConfig) -> BudgetConfig:
    budget.follow(cfg, await suppliers.total(db, cfg.currency, cfg.twd_per_usd), await suppliers.period(db))
    return cfg


def _config_out(cfg: BudgetConfig) -> dict[str, Any]:
    return {
        name: float(v) if isinstance(v := getattr(cfg, name), Decimal) else v
        for name in BudgetIn.model_fields
    }


async def _full(db: AsyncSession) -> dict[str, Any]:
    cfg = await budget.get_config(db)
    year = spending.local_day_start(spending.utcnow()).year
    suggested = {**budget.SUGGESTED, "total_amount": None, "start_date": date(year, 1, 1), "end_date": date(year, 12, 31)}
    bought = await suppliers.total(
        db, cfg.currency if cfg else suggested["currency"],
        Decimal(str(cfg.twd_per_usd if cfg else suggested["twd_per_usd"])),
    )
    days = await suppliers.period(db)
    if bought:
        suggested["total_amount"] = float(bought)
    if days:
        suggested["start_date"], suggested["end_date"] = days
    return {
        "config": _config_out(cfg) if cfg else None,
        "total_from_suppliers": bought is not None,
        "period_from_suppliers": days is not None,
        "suggested": suggested,
        "overview": await budget.overview(db, cfg) if cfg else None,
        "days": await budget.recent_days(db),
        "topups": await budget_gate.month_topups(db),
        "fallback_quota_usd": float(budget_gate.FALLBACK_QUOTA),
        "unpriced_models": await budget_gate.unpriced_models(db),
    }


async def _audit(db: AsyncSession, details: dict[str, Any]) -> None:
    await audit.record(
        db,
        event_type=AuditEventType.budget_config_updated,
        actor_type=ActorType.admin,
        target_type="budget",
        target_id="1",
        details=details,
    )


@router.get("/budget")
async def get_budget(db: AsyncSession = Depends(get_db_session)) -> dict[str, Any]:
    return await _full(db)


@router.post("/budget/preview")
async def preview_budget(
    body: BudgetIn, db: AsyncSession = Depends(get_db_session)
) -> dict[str, Any]:
    """The overview these settings would give. Nothing is saved."""
    return await budget.overview(db, await _from_suppliers(db, _apply(BudgetConfig(), body)))


@router.put("/budget")
async def put_budget(body: BudgetIn, db: AsyncSession = Depends(get_db_session)) -> dict[str, Any]:
    cfg = await budget.get_config(db)
    if cfg is None:
        cfg = BudgetConfig(id=1)
    await _from_suppliers(db, _apply(cfg, body))
    cfg.updated_at = spending.utcnow()
    cfg.updated_by = "admin"
    db.add(cfg)
    await _audit(db, body.model_dump(mode="json"))
    await db.commit()
    # Enforcement reads the recorded day, so refresh it now instead of at the next hour.
    await budget.record_day(db, cfg)
    budget_gate.reset_cache()
    return await _full(db)


@router.delete("/budget", status_code=204)
async def delete_budget(db: AsyncSession = Depends(get_db_session)) -> Response:
    """Back to "not set": no more state, notices or alerts. Daily records are kept."""
    cfg = await budget.get_config(db)
    if cfg is not None:
        await db.delete(cfg)
        await _audit(db, {"removed": True})
        await db.commit()
        budget_gate.reset_cache()
    return Response(status_code=204)
