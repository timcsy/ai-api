"""Spec 061 (US1-US5): open models need no claiming; blocks still apply at once."""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from ulid import ULID

from ai_api.db import get_sessionmaker
from ai_api.models import (
    Allocation,
    AllocationStatus,
    CallRecord,
    Credential,
    Member,
    MemberProvider,
    MemberStatus,
    ModelCatalog,
    ProviderCredential,
    ProviderCredentialStatus,
    SelfServiceReclaimLock,
)
from ai_api.services.allocations import AllocationService
from ai_api.services.crypto import encrypt_str

A, B = "azure/model-a", "azure/model-b"


async def _seed(*, open_b: bool = True, quota_b: int | None = 500, groups_b: list[str] | None = None) -> None:
    now = datetime.now(UTC)
    async with get_sessionmaker()() as s:
        s.add(
            ProviderCredential(
                id=str(ULID()), provider="azure", label="az", enc_key=encrypt_str("k"),
                fingerprint="f" * 16, base_url="https://x", extra_config=None,
                status=ProviderCredentialStatus.active, created_at=now, created_by="t",
            )
        )
        for slug, is_open, quota in ((A, True, None), (B, open_b, quota_b)):
            s.add(
                ModelCatalog(
                    slug=slug, provider="azure", display_name=slug, family="f", description="d",
                    modality_input=["text"], modality_output=["text"], capabilities=[],
                    context_window=1, cost_tier="low", recommended_for="x", example_request={},
                    official_doc_url="https://x", status="active", created_at=now, updated_at=now,
                    default_access="restricted" if slug == B and groups_b else "open",
                    tags=[], allowed_groups=(groups_b or []) if slug == B else [], denied_groups=[],
                    self_service_enabled=is_open, self_service_default_quota=quota,
                )
            )
        await s.commit()


async def _member_key(*models: str, service: bool = False) -> tuple[str, str, list[str]]:
    """(member_id, token, allocation ids) for a key made the old way."""
    async with get_sessionmaker()() as s:
        m = Member(
            id=str(ULID()), email=f"{ULID()}@x.com", provider=MemberProvider.external, display_name="p",
            status=MemberStatus.active, created_at=datetime.now(UTC), created_by="t",
        )
        s.add(m)
        await s.flush()
        svc = AllocationService(s)
        allocs = [(await svc.create(member_id=m.id, resource_model=x)).allocation for x in models]
        for a in allocs:
            a.is_service_allocation = service
        _c, token = await svc.create_member_credential(m.id, "k", [a.id for a in allocs])
        await s.commit()
        return m.id, token.plaintext, [a.id for a in allocs]


async def _call(c: AsyncClient, token: str, model: str) -> Any:
    stub = {
        "id": "x", "object": "chat.completion", "created": 0, "model": model,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": "hi"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 400, "completion_tokens": 200, "total_tokens": 600},
    }
    with patch("ai_api.proxy.upstream.acompletion", return_value=stub):
        return await c.post(
            "/v1/chat/completions",
            headers={"Authorization": f"Bearer {token}"},
            json={"model": model, "messages": [{"role": "user", "content": "x"}]},
        )


async def _listed(c: AsyncClient, token: str) -> list[str]:
    r = await c.get("/v1/models", headers={"Authorization": f"Bearer {token}"})
    return [m["id"] for m in r.json()["data"]]


async def _set_status(member_id: str, model: str, status: AllocationStatus) -> None:
    async with get_sessionmaker()() as s:
        for a in (
            await s.execute(select(Allocation).where(Allocation.member_id == member_id, Allocation.resource_model == model))
        ).scalars():
            a.status = status
        await s.commit()


async def test_existing_key_reaches_an_open_model_it_was_never_given(app_client: AsyncClient) -> None:
    await _seed()
    member_id, token, _ = await _member_key(A)
    assert await _listed(app_client, token) == [A, B]
    r = await _call(app_client, token, "model-b")  # the bare name Codex sends
    assert r.status_code == 200, r.text
    assert (await _call(app_client, token, A)).status_code == 200
    async with get_sessionmaker()() as s:
        calls = list((await s.execute(select(CallRecord).order_by(CallRecord.started_at))).scalars())
        key = (await s.execute(select(Credential).where(Credential.name == "k"))).scalar_one()
        rows = list((await s.execute(select(Allocation).where(Allocation.member_id == member_id))).scalars())
    assert {c.member_id for c in calls} == {member_id}
    assert {(c.org_id, c.credential_id, c.allowance_source) for c in calls} == {("default", key.id, "personal")}
    assert sorted(a.resource_model for a in rows) == [A, B]


async def test_first_use_gets_the_same_quota_as_claiming_did(app_client: AsyncClient) -> None:
    await _seed(quota_b=500)
    _m, token, _ = await _member_key(A)
    assert (await _call(app_client, token, B)).status_code == 200  # 600 tokens used
    r = await _call(app_client, token, B)
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "quota_exceeded"


@pytest.mark.parametrize("seed", [{"open_b": False}, {"groups_b": ["staff"]}])
async def test_model_not_open_to_the_member_stays_hidden(app_client: AsyncClient, seed: dict[str, Any]) -> None:
    await _seed(**seed)
    _m, token, _ = await _member_key(A)
    assert await _listed(app_client, token) == [A]
    hidden, missing = [await _call(app_client, token, m) for m in (B, "azure/nope")]
    assert hidden.status_code == missing.status_code == 403
    texts = [r.json()["error"]["message"] for r in (hidden, missing)]
    assert texts[0].replace(B, "?") == texts[1].replace("azure/nope", "?")
    assert "model-a" in texts[0]
    assert "領取" not in texts[0]


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (AllocationStatus.paused, "allocation_paused"),
        (AllocationStatus.quarantined, "allocation_quarantined"),
        (AllocationStatus.revoked, "allocation_revoked"),
    ],
)
async def test_blocking_a_model_applies_to_every_key(
    app_client: AsyncClient, status: AllocationStatus, code: str
) -> None:
    await _seed()
    member_id, token, _ = await _member_key(A, B)
    async with get_sessionmaker()() as s:
        only_a = (
            await s.execute(select(Allocation.id).where(Allocation.member_id == member_id, Allocation.resource_model == A))
        ).scalar_one()
        _c, other = await AllocationService(s).create_member_credential(member_id, "other", [only_a])
        await s.commit()
    await _set_status(member_id, B, status)
    for t in (token, other.plaintext):
        r = await _call(app_client, t, B)
        assert (r.status_code, r.json()["error"]["code"]) == (403, code)
        assert await _listed(app_client, t) == [A]
        assert (await _call(app_client, t, A)).status_code == 200


async def test_latest_grant_or_revoke_decides(app_client: AsyncClient) -> None:
    await _seed()
    member_id, token, _ = await _member_key(A, B)
    async with get_sessionmaker()() as s:
        svc = AllocationService(s)
        extra = (await svc.create(member_id=member_id, resource_model=B)).allocation
        await svc.revoke(extra.id)
        await s.commit()
    assert (await _call(app_client, token, B)).json()["error"]["code"] == "allocation_revoked"
    async with get_sessionmaker()() as s:
        await AllocationService(s).create(member_id=member_id, resource_model=B)
        await s.commit()
    assert (await _call(app_client, token, B)).status_code == 200


async def test_taken_away_stays_away_until_granted_again(app_client: AsyncClient) -> None:
    await _seed()
    member_id, token, _ = await _member_key(A)
    assert (await _call(app_client, token, B)).status_code == 200
    async with get_sessionmaker()() as s:
        entry = (await s.execute(select(Allocation).where(Allocation.resource_model == B))).scalar_one()
        await AllocationService(s).revoke(entry.id)
        await s.commit()
    assert (await _call(app_client, token, B)).json()["error"]["code"] == "allocation_revoked"
    async with get_sessionmaker()() as s:
        # Still written for the previous version, but no longer what blocks.
        await s.delete(await s.get_one(SelfServiceReclaimLock, (member_id, B)))
        await s.commit()
    assert (await _call(app_client, token, B)).json()["error"]["code"] == "allocation_revoked"
    async with get_sessionmaker()() as s:
        await AllocationService(s).create(member_id=member_id, resource_model=B)
        await s.commit()
    assert (await _call(app_client, token, B)).status_code == 200


async def test_new_member_key_needs_no_models(app_client: AsyncClient) -> None:
    await _seed()
    member_id, _t, _ = await _member_key(A)
    async with get_sessionmaker()() as s:
        _c, token = await AllocationService(s).create_member_credential(member_id, "new", [])
        await s.commit()
    assert await _listed(app_client, token.plaintext) == [A, B]
    assert (await _call(app_client, token.plaintext, B)).status_code == 200


async def test_service_key_keeps_its_fixed_models(app_client: AsyncClient) -> None:
    await _seed()
    member_id, token, ids = await _member_key(A, service=True)
    assert await _listed(app_client, token) == [A]
    assert (await _call(app_client, token, B)).status_code == 403
    assert (await _call(app_client, token, A)).status_code == 200
    # The same person's ordinary key gets its own, non-exempt, entry for that model.
    async with get_sessionmaker()() as s:
        b = (await AllocationService(s).create(member_id=member_id, resource_model=B)).allocation
        _c, mine = await AllocationService(s).create_member_credential(member_id, "mine", [b.id])
        await s.commit()
    assert (await _call(app_client, mine.plaintext, A)).status_code == 200
    async with get_sessionmaker()() as s:
        last = (await s.execute(select(CallRecord).order_by(CallRecord.id.desc()).limit(1))).scalar_one()
    assert last.allowance_source == "personal"
    assert last.allocation_id not in ids


async def test_mixed_key_is_open_but_only_the_service_model_is_exempt(app_client: AsyncClient) -> None:
    await _seed()
    _m, token, ids = await _member_key(A, B, service=True)
    async with get_sessionmaker()() as s:
        (await s.get(Allocation, ids[1])).is_service_allocation = False  # type: ignore[union-attr]
        await s.commit()
    for model in (A, B):
        assert (await _call(app_client, token, model)).status_code == 200
    async with get_sessionmaker()() as s:
        got = {(c.model, c.allowance_source) for c in (await s.execute(select(CallRecord))).scalars()}
    assert got == {(A, "service"), (B, "personal")}


async def test_rejected_call_still_names_the_person_and_key(app_client: AsyncClient) -> None:
    await _seed()
    member_id, token, _ = await _member_key(A)
    await _call(app_client, token, "azure/nope")
    async with get_sessionmaker()() as s:
        c = (await s.execute(select(CallRecord))).scalar_one()
    assert c.member_id == member_id
    assert c.credential_id is not None


async def test_model_granted_to_one_person_works_with_every_key_of_theirs(app_client: AsyncClient) -> None:
    await _seed()
    member_id, _t, _ = await _member_key(A)
    async with get_sessionmaker()() as s:
        (await s.get_one(ModelCatalog, B)).self_service_enabled = False
        service = AllocationService(s)
        await service.create(member_id=member_id, resource_model=B)
        _c, token = await service.create_member_credential(member_id, "new", [])
        await s.commit()
    assert await _listed(app_client, token.plaintext) == [A, B]
    assert (await _call(app_client, token.plaintext, B)).status_code == 200


async def test_my_models_lists_what_i_can_use_before_first_use(
    app_client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    await _seed()
    account = {"email": "p@x.com", "password": "VerySafePass123"}
    await app_client.post("/admin/members", headers=admin_headers, json={
        "email": account["email"], "provider": "local_password",
        "initial_password": account["password"], "send_invitation": False})
    await app_client.post("/auth/local/login", json=account)
    mine = (await app_client.get("/me/models")).json()
    assert [(m["slug"], m["allocation_id"]) for m in mine] == [(A, None), (B, None)]
