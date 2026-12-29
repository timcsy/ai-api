"""While a model is answering, the request must hold no database connection.

Held transactions keep a lock on `members` and friends: a schema change then waits
for the slowest call, and everybody else waits behind the schema change.
"""
from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import AsyncClient

from ai_api.db import get_engine
from tests.integration.test_budget_check import _setup, mails  # noqa: F401
from tests.integration.test_budget_gate import A

USAGE = {"prompt_tokens": 5, "completion_tokens": 5, "total_tokens": 10}


class Upstream:
    def __init__(self) -> None:
        self.held: list[int] = []

    async def __call__(self, **kw: Any) -> Any:
        self.held.append(get_engine().pool.checkedout())  # type: ignore[attr-defined]
        if kw.get("stream"):
            return self._events()
        return {"id": "r1", "choices": [], "output": [], "data": [], "results": [], "usage": USAGE}

    async def _events(self) -> AsyncIterator[dict[str, Any]]:
        self.held.append(get_engine().pool.checkedout())  # type: ignore[attr-defined]
        yield {"type": "response.completed", "response": {"id": "r1", "usage": USAGE}, "choices": [], "usage": USAGE}


@pytest.fixture
async def token(app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any) -> str:
    ids = await _setup(app_client, admin_headers, make_member, total=0)
    r = await app_client.post("/admin/allocations", headers=admin_headers, json={
        "member_id": ids[A], "resource_model": "azure/day", "is_service_allocation": True})
    assert r.status_code == 201, r.text
    return str(r.json()["token"])


CASES = [
    ("acompletion", "/v1/chat/completions", {"messages": [{"role": "user", "content": "x"}]}),
    ("acompletion", "/v1/chat/completions", {"messages": [{"role": "user", "content": "x"}], "stream": True}),
    ("aresponses", "/v1/responses", {"input": "x"}),
    ("aresponses", "/v1/responses", {"input": "x", "stream": True}),
    ("aembedding", "/v1/embeddings", {"input": "x"}),  # stands for every endpoint of the shared engine
]


@pytest.mark.parametrize(("fn", "path", "body"), CASES)
async def test_no_connection_is_held(
    app_client: AsyncClient, token: str, monkeypatch: pytest.MonkeyPatch, fn: str, path: str, body: dict[str, Any]
) -> None:
    up = Upstream()
    monkeypatch.setattr(f"ai_api.proxy.upstream.{fn}", up)
    r = await app_client.post(path, headers={"Authorization": f"Bearer {token}"}, json={"model": "azure/day", **body})
    assert r.status_code == 200, r.text
    assert up.held and set(up.held) == {0}
