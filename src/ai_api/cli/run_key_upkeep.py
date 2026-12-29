"""Daily key and call-ownership housekeeping (spec 061) — runs as a K8s CronJob."""
from __future__ import annotations

import asyncio
import sys

from ai_api.db import dispose_engine, get_sessionmaker
from ai_api.observability.logging import setup_logging
from ai_api.services import key_upkeep


async def _main() -> int:
    setup_logging()
    try:
        async with get_sessionmaker()() as session:
            print(f"key_upkeep: owners_filled={await key_upkeep.fill_call_owners(session)}")
        return 0
    except Exception as exc:
        print(f"key_upkeep failed: {exc}", file=sys.stderr)
        return 1
    finally:
        await dispose_engine()


if __name__ == "__main__":
    sys.exit(asyncio.run(_main()))
