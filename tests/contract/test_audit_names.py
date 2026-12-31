"""The audit log names people, whichever field mentions them."""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from httpx import AsyncClient

from ai_api.db import get_sessionmaker
from ai_api.models import ActorType, AuditEventType, AuthAuditLog


async def test_names_actor_target_and_those_in_the_details(
    app_client: AsyncClient, admin_headers: dict[str, str], make_member: Any
) -> None:
    a, b, c, d = [await make_member(f"{x}@x.com") for x in "abcd"]
    async with get_sessionmaker()() as s:
        for i, (actor, target, details) in enumerate([(a, b, {"member_id": c}), (None, "gone", {"member_ids": [d, 3]})]):
            s.add(AuthAuditLog(
                id=f"n{i}", event_type=AuditEventType.budget_state_changed, actor_type=ActorType.system,
                actor_id=actor, target_type="member", target_id=target, details=details, created_at=datetime.now(UTC)))
        await s.commit()
    r = await app_client.get("/admin/audit?event_type=budget_state_changed", headers=admin_headers)
    assert r.status_code == 200, r.text
    assert {i: p["email"] for i, p in r.json()["people"].items()} == {
        a: "a@x.com", b: "b@x.com", c: "c@x.com", d: "d@x.com"}
