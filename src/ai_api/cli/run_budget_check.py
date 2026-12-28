"""Annual budget check (spec 059) — runs as a K8s CronJob."""
from __future__ import annotations

import asyncio
import sys

from ai_api.db import dispose_engine, get_sessionmaker
from ai_api.observability.logging import setup_logging
from ai_api.services import budget
from ai_api.services.notifier_hook import drain_notifier_tasks


async def _main() -> int:
    setup_logging()
    sm = get_sessionmaker()
    async with sm() as session:
        try:
            print(f"budget_check: {await budget.run_check(session)}")
            # The admin mail is sent in the background; wait before the process ends.
            await drain_notifier_tasks()
            return 0
        except Exception as exc:
            await session.rollback()
            print(f"budget_check failed: {exc}", file=sys.stderr)
            return 1
        finally:
            await dispose_engine()


if __name__ == "__main__":
    sys.exit(asyncio.run(_main()))
