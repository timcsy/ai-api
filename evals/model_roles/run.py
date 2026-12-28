"""Runs INSIDE a backend pod (uses its credentials; keys never leave it).
stdin: {"models": [...], "runs": n, "questions": [...]}; stdout: one JSON object per answer."""
import asyncio
import json
import logging
import sys
import time

from sqlalchemy import select

from ai_api.config import get_settings
from ai_api.db import get_sessionmaker
from ai_api.models import ModelCatalog
from ai_api.proxy.preflight import resolve_credential_for_model
from ai_api.proxy.upstream import aresponses

logging.disable(logging.CRITICAL)


async def main() -> None:
    job = json.load(sys.stdin)
    sem = asyncio.Semaphore(6)
    creds = {}
    async with get_sessionmaker()() as s:
        for slug in job["models"]:
            m = (await s.execute(select(ModelCatalog).where(ModelCatalog.slug == slug))).scalar_one()
            c = await resolve_credential_for_model(s, m, slug.split("/")[0], get_settings())
            creds[slug] = {"api_key": c.api_key, "api_base": c.base_url,
                           "api_version": (c.extra_config or {}).get("api_version")}

    async def one(slug, q, n):
        async with sem:
            t = time.time()
            out = {"model": slug, "id": q["id"], "run": n}
            try:
                r = await asyncio.wait_for(
                    aresponses(model=slug, input=q["prompt"], store=False, max_output_tokens=12000, **creds[slug]), 240)
                r = r.model_dump() if hasattr(r, "model_dump") else r
                u = r.get("usage") or {}
                out["text"] = "".join(p.get("text") or "" for o in r["output"] if o.get("type") == "message"
                                      for p in o["content"])
                out["in"], out["out"] = u.get("input_tokens"), u.get("output_tokens")
            except Exception as e:
                out["error"] = type(e).__name__
            out["sec"] = round(time.time() - t, 1)
            print(json.dumps(out, ensure_ascii=False), flush=True)

    await asyncio.gather(*(one(s, q, n) for s in job["models"] for q in job["questions"] for n in range(job["runs"])))


asyncio.run(main())
