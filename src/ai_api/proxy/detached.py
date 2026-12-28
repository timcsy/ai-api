"""Run billing writes where a client disconnect cannot cancel them.

When a streaming client goes away, Starlette cancels the whole request scope, and
every ``await`` in it raises CancelledError — including a CallRecord insert already
under way. A plain asyncio task is outside that scope, so the write finishes.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Coroutine
from typing import Any

logger = logging.getLogger(__name__)

# Strong refs: the event loop only keeps weak ones, so an unreferenced task may vanish.
_pending: set[asyncio.Task[None]] = set()


async def run_detached(coro: Coroutine[Any, Any, None]) -> None:
    """Run ``coro`` to completion even if the caller is cancelled while waiting.

    ``coro`` must handle its own errors. Cancellation of the caller still propagates.
    """
    task = asyncio.get_running_loop().create_task(coro)
    _pending.add(task)
    task.add_done_callback(_pending.discard)
    await asyncio.shield(task)


async def drain_detached(timeout: float = 10.0) -> None:
    """Let outstanding writes finish (call on shutdown, before the DB engine closes)."""
    if not _pending:
        return
    _, unfinished = await asyncio.wait(set(_pending), timeout=timeout)
    if unfinished:
        logger.error("%d billing write(s) unfinished at shutdown", len(unfinished))
