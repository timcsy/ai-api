"""Runs INSIDE a backend pod: one JSON request per stdin line → one JSON reply per line. Keys stay here."""
import asyncio
import json
import logging
import sys

from sqlalchemy import select

from ai_api.config import get_settings
from ai_api.db import get_sessionmaker
from ai_api.models import ModelCatalog
from ai_api.proxy.preflight import resolve_credential_for_model
from ai_api.proxy.upstream import aresponses

logging.disable(logging.CRITICAL)
creds: dict = {}


async def answer(q: dict) -> None:
    try:
        slug = q["model"]
        if slug not in creds:
            async with get_sessionmaker()() as s:
                m = (await s.execute(select(ModelCatalog).where(ModelCatalog.slug == slug))).scalar_one()
                c = await resolve_credential_for_model(s, m, slug.split("/")[0], get_settings())
                creds[slug] = {"api_key": c.api_key, "api_base": c.base_url, "api_version": (c.extra_config or {}).get("api_version")}
        r = await asyncio.wait_for(aresponses(model=slug, store=False, include=["reasoning.encrypted_content"], **q["body"], **creds[slug]), 280)
        r = r.model_dump() if hasattr(r, "model_dump") else r
        out = {"id": q["id"], "output": r["output"], "usage": r.get("usage"), "status": r.get("status")}
    except Exception as e:
        out = {"id": q["id"], "error": type(e).__name__, "detail": str(e)[:200]}
    print(json.dumps(out, default=str), flush=True)


async def main() -> None:
    reader = asyncio.StreamReader(limit=2**26)
    await asyncio.get_running_loop().connect_read_pipe(lambda: asyncio.StreamReaderProtocol(reader), sys.stdin)
    tasks = set()
    while line := await reader.readline():
        t = asyncio.create_task(answer(json.loads(line)))
        tasks.add(t)
        t.add_done_callback(tasks.discard)
    await asyncio.gather(*tasks)


asyncio.run(main())
