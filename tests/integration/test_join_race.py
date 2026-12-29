"""063: two people cannot take the last place of a join code (needs row locks)."""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from httpx import ASGITransport, AsyncClient

from ai_api.db import get_sessionmaker
from ai_api.models import Member
from ai_api.services.groups import GroupService
from ai_api.services.join_codes import JoinCodeService
from ai_api.services.members import MemberService


async def test_the_last_place_goes_to_one_person(app_client: AsyncClient) -> None:
    end = datetime.now(UTC) + timedelta(days=1)
    async with get_sessionmaker()() as s:
        g = await GroupService(s).create({"name": "g", "total_usd": 9, "ends_at": end}, by=None)
        code = await JoinCodeService(s).create(g.id, max_uses=3, expires_at=end, by="t")
        await s.commit()
        gid = g.id
    assert isinstance(app_client._transport, ASGITransport)

    async def one(i: int) -> int:
        async with AsyncClient(transport=app_client._transport, base_url="http://test") as b:
            r = await b.post("/auth/join/account", json={"code": code["code"], "display_name": f"p{i}", "password": "long-enough-1"})
            return r.status_code

    codes = await asyncio.gather(*(one(i) for i in range(8)))
    assert sorted(codes) == [201] * 3 + [410] * 5
    async with get_sessionmaker()() as s:
        people = [m for m, _ in await GroupService(s).members(gid)]
        assert len(people) == 3 and all(isinstance(m, Member) and m.is_temporary for m in people)
        assert (await JoinCodeService(s).of_group(gid))[0]["uses"] == 3
        kept = await MemberService(s).make_permanent(people[0].id, by=None)
        assert kept is not None and kept.expires_at is None
        await GroupService(s).delete(gid, by=None)
        await s.commit()
        states = [(await s.get_one(Member, p.id)).usable for p in people]
    assert states == [True, False, False]
