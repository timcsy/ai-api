"""Daily key and call-ownership housekeeping (spec 061) — runs as a K8s CronJob."""
from __future__ import annotations

import asyncio
import os
import sys
from collections import Counter

from ai_api.db import dispose_engine, get_sessionmaker
from ai_api.observability.logging import setup_logging
from ai_api.services import key_upkeep


async def _main() -> int:
    setup_logging()
    try:
        async with get_sessionmaker()() as session:
            if "--dry-run" in sys.argv:
                kinds = Counter(k.kind or "older" for k in await key_upkeep.idle_keys(session))
                print(f"key_upkeep: would disable {sum(kinds.values())} {dict(kinds)}")
                return 0
            owners = await key_upkeep.fill_call_owners(session)
            # Off until the first list has been looked at (spec 061 FR-018).
            disabled = (
                await key_upkeep.disable_idle_keys(session)
                if os.environ.get("DISABLE_IDLE_KEYS") == "true"
                else "off"
            )
            print(f"key_upkeep: owners_filled={owners} disabled={disabled}")
        return 0
    except Exception as exc:
        print(f"key_upkeep failed: {exc}", file=sys.stderr)
        return 1
    finally:
        await dispose_engine()


if __name__ == "__main__":
    sys.exit(asyncio.run(_main()))
