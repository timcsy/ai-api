"""Model roles: which models are for everyday work, and which one new installs use (spec 058).

The single place that interprets `ModelCatalog.role` / `is_install_default`.
Conditions are checked when read, so every other way of changing a model
(deprecating it, switching Codex support off) is respected automatically.
"""
from __future__ import annotations

from collections.abc import Iterable
from typing import Literal

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ai_api.models import ModelCatalog
from ai_api.services import responses_support

Role = Literal["everyday", "advanced"]


class RoleConflictError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def effective_role(m: ModelCatalog) -> Role:
    return "everyday" if m.role == "everyday" else "advanced"


def _usable_everyday(m: ModelCatalog) -> bool:
    return (
        effective_role(m) == "everyday"
        and m.status == "active"
        and responses_support.get_support(m.capabilities or [])["state"] != "unavailable"
    )


def install_default(models: Iterable[ModelCatalog]) -> ModelCatalog | None:
    return next((m for m in models if m.is_install_default and _usable_everyday(m)), None)


def pick_for_install(scope: Iterable[ModelCatalog]) -> ModelCatalog | None:
    """Model a new Codex install starts with; None → keep the caller's own rule."""
    models = sorted(scope, key=lambda m: m.slug)
    return install_default(models) or next((m for m in models if _usable_everyday(m)), None)


async def default_model(db: AsyncSession) -> ModelCatalog | None:
    """What the platform itself uses when it needs a model."""
    return pick_for_install(await db.scalars(select(ModelCatalog)))


def is_configured(models: Iterable[ModelCatalog]) -> bool:
    return any(effective_role(m) == "everyday" and m.status == "active" for m in models)


async def set_role(
    db: AsyncSession, m: ModelCatalog, role: Role | None, *, as_default: bool
) -> None:
    if as_default:
        if role != "everyday":
            raise RoleConflictError("default_requires_everyday", "新安裝的預設必須是主力模型")
        if m.status != "active":
            raise RoleConflictError("default_requires_active", "已停用的模型不能設為預設")
        if responses_support.get_support(m.capabilities or [])["state"] == "unavailable":
            raise RoleConflictError("default_not_codex_compatible", "這個模型無法用於 Codex")
        await db.execute(
            update(ModelCatalog)
            .where(ModelCatalog.slug != m.slug, ModelCatalog.is_install_default.is_(True))
            .values(is_install_default=False)
        )
    m.role = role
    m.is_install_default = as_default
    await db.flush()
