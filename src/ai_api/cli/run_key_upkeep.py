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
            if "--disable-and-tell" in sys.argv:  # by hand, after the maintainer agreed
                off, told, failed = await key_upkeep.disable_and_tell(session)
                print(f"key_upkeep: disabled={off} owners_told={told} not_reached={failed}")
                return 0
            owners = await key_upkeep.fill_call_owners(session)
            reminded = (
                await key_upkeep.remind(session)
                if os.environ.get("REMIND_IDLE_KEYS") == "true"
                else "off"
            )
            print(f"key_upkeep: owners_filled={owners} reminded={reminded}")
        return 0
    except Exception as exc:
        print(f"key_upkeep failed: {exc}", file=sys.stderr)
        return 1
    finally:
        await dispose_engine()


if __name__ == "__main__":
    sys.exit(asyncio.run(_main()))
