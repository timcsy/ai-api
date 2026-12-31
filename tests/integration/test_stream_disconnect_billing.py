"""A client that disconnects while its call is being recorded must still be billed — once.

Drives the ASGI app directly so `receive()` can report the disconnect at the exact
moment the price lookup is in flight; Starlette then cancels the request's scope,
which is what lost rows in production.
"""
from __future__ import annotations

import asyncio
import json
from unittest.mock import patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from ai_api.db import get_sessionmaker
from ai_api.models import CallRecord
from tests.contract.test_responses_stream import RESP_MODEL, _completed_event, _Ev, _seed


def _responses_stream():
    async def gen():
        yield _Ev("response.created", {"type": "response.created"})
        yield _completed_event()
        await asyncio.sleep(5)
    return gen()


def _chat_stream():
    async def gen():
        yield {"choices": [{"index": 0, "delta": {"content": "hi"}}]}
        yield {"choices": [], "usage": {"prompt_tokens": 8, "completion_tokens": 12,
                                        "total_tokens": 20}}
        await asyncio.sleep(5)
    return gen()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("path", "upstream_fn", "module", "stream", "extra"),
    [
        ("/v1/responses", "aresponses", "responses", _responses_stream, {"input": "hi"}),
        ("/v1/chat/completions", "acompletion", "router", _chat_stream,
         {"messages": [{"role": "user", "content": "hi"}]}),
    ],
)
async def test_disconnect_while_recording_bills_exactly_once(
    app_client: AsyncClient, admin_headers: dict[str, str],
    path: str, upstream_fn: str, module: str, stream, extra: dict,
) -> None:
    alloc = await _seed(app_client, admin_headers)
    recording = asyncio.Event()
    body = json.dumps({"model": RESP_MODEL, "stream": True, **extra}).encode()
    sent_body = False

    async def slow_price(*a, **k):
        recording.set()
        await asyncio.sleep(0.2)
        return None

    async def fake_upstream(*a, **k):
        return stream()

    async def receive():
        nonlocal sent_body
        if not sent_body:
            sent_body = True
            return {"type": "http.request", "body": body, "more_body": False}
        await recording.wait()
        return {"type": "http.disconnect"}

    async def send(_message):
        return None

    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": "POST", "scheme": "http", "path": path, "raw_path": path.encode(),
        "query_string": b"", "root_path": "", "server": ("test", 80), "client": ("t", 1),
        "headers": [(b"content-type", b"application/json"),
                    (b"authorization", f"Bearer {alloc['token']}".encode())],
    }
    app = app_client._transport.app  # type: ignore[attr-defined]
    with (
        patch(f"ai_api.proxy.upstream.{upstream_fn}", new=fake_upstream),
        patch("ai_api.services.pricing.lookup_price_for_call", new=slow_price),
    ):
        await asyncio.wait_for(app(scope, receive, send), 3)
        await asyncio.sleep(0.6)  # let any detached write finish

    async with get_sessionmaker()() as s:
        rows = (await s.execute(select(CallRecord))).scalars().all()
    assert [r.total_tokens for r in rows] == [20]
