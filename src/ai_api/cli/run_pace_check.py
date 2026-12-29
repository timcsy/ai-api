"""Mention very fast use (spec 066) — runs as a K8s CronJob."""
from __future__ import annotations

import asyncio
import sys

from ai_api.db import dispose_engine, get_sessionmaker
from ai_api.observability.logging import setup_logging
from ai_api.services import pace
from ai_api.services.notifier_hook import drain_notifier_tasks


async def _main() -> int:
    setup_logging()
    try:
        async with get_sessionmaker()() as session:
            reminded, slowed = await pace.check(session)
        # The admin mail is sent in the background; wait before the process ends.
        await drain_notifier_tasks()
        print(f"pace_check: reminded={reminded} newly_slowed={slowed}")
        return 0
    except Exception as exc:
        print(f"pace_check failed: {exc}", file=sys.stderr)
        return 1
    finally:
        await dispose_engine()


if __name__ == "__main__":
    sys.exit(asyncio.run(_main()))
