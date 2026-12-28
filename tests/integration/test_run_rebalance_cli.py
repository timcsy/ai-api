"""The monthly CronJob must not report a failure when the pool is simply switched off."""
from __future__ import annotations

from typing import Any

import pytest

from ai_api.cli import run_rebalance
from ai_api.config import get_settings
from ai_api.db import reset_engine_for_testing
from ai_api.services.quota_pool import PoolDisabledError, PoolIdleError


async def _run(monkeypatch: pytest.MonkeyPatch, url: str, exc: Exception) -> int:
    monkeypatch.setenv("DATABASE_URL", url)
    get_settings.cache_clear()
    reset_engine_for_testing(url)

    async def boom(*_: Any, **__: Any) -> None:
        raise exc

    async def noop() -> None:
        return None

    monkeypatch.setattr(run_rebalance, "apply_rebalance", boom)
    monkeypatch.setattr(run_rebalance, "dispose_engine", noop)
    return await run_rebalance._main()


async def test_disabled_pool_is_a_skip(postgres_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    assert await _run(monkeypatch, postgres_url, PoolDisabledError("off")) == 0


async def test_other_business_failures_still_fail(postgres_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    assert await _run(monkeypatch, postgres_url, PoolIdleError("idle")) == 1
