"""Ask the default model something on a member's behalf (spec 063 US5).

Goes through the same checks and the same bill as a call that member makes with a
key, so helping an admin can neither pass a limit nor cost money nobody sees.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, TypeVar

from sqlalchemy.ext.asyncio import AsyncSession
from ulid import ULID

from ai_api.config import get_settings
from ai_api.db import release
from ai_api.models import CallOutcome
from ai_api.org_scope import whole_platform
from ai_api.proxy import upstream
from ai_api.proxy.preflight import PreflightRejection, preflight_for_member
from ai_api.services import model_roles
from ai_api.services.pricing import billable, calculate_cost, lookup_price_for_call
from ai_api.services.records import RecordsService

T = TypeVar("T")
logger = logging.getLogger(__name__)

TRIES = 2
SECONDS = 50  # both tries together; the page's own proxy gives up at 60


class AskError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


async def ask(
    session: AsyncSession,
    member_id: str | None,
    messages: list[dict[str, str]],
    read: Callable[[str], T],
) -> T:
    """`read` turns the answer into a result; ValueError means "ask once more".

    With the operator's own limits, so checks may read the platform's settings even
    when the operator runs only one organisation; none of that reaches the answer.
    """
    with whole_platform():
        return await _ask(session, member_id, messages, read)


async def _ask(
    session: AsyncSession,
    member_id: str | None,
    messages: list[dict[str, str]],
    read: Callable[[str], T],
) -> T:
    if member_id is None:
        raise AskError("sign_in_first", "請用管理員帳號登入後再使用，費用會記在你的用量。")
    model = await model_roles.default_model(session)
    if model is None:
        raise AskError("no_model", "還沒有設定新安裝預設的主力模型，請先到「模型」設定，或直接手動填寫。")
    ready = await preflight_for_member(
        session, settings=get_settings(), member_id=member_id, slug=model.slug
    )
    if isinstance(ready, PreflightRejection):
        raise AskError("no_model", f"{model.display_name} 目前不能用：{ready.message}")
    try:
        async with asyncio.timeout(SECONDS):
            for _ in range(TRIES):
                try:
                    return read(await _call(session, ready, messages))
                except ValueError as exc:
                    logger.info("unusable answer from %s: %s", model.slug, type(exc).__name__)
    except Exception:
        logger.exception("asking %s failed", model.slug)
    raise AskError("no_answer", f"{model.display_name} 這次沒有給出可用的結果。請再試一次、換個說法，或直接手動填寫。")


async def _call(session: AsyncSession, ready: Any, messages: list[dict[str, str]]) -> str:
    started = datetime.now(UTC)
    await release(session)
    answer = await upstream.acompletion(
        model=ready.upstream_model,
        messages=messages,
        api_key=ready.resolved.api_key,
        api_base=ready.resolved.base_url,
        api_version=(ready.resolved.extra_config or {}).get("api_version"),
    )
    body = answer if isinstance(answer, dict) else answer.model_dump()
    usage = body.get("usage") or {}
    price = await lookup_price_for_call(
        session,
        provider=ready.provider,
        model=ready.canonical_model.split("/", 1)[-1],
        call_time=started,
    )
    tokens = billable(usage)
    await RecordsService(session).record_call(
        request_id=str(ULID()),
        allocation_id=ready.allocation.id,
        subject=ready.allocation.subject_snapshot,
        model=ready.canonical_model,
        started_at=started,
        status_code=200,
        outcome=CallOutcome.success,
        total_tokens=usage.get("total_tokens"),
        cost_usd=calculate_cost(price=price, **tokens),
        prompt_tokens=tokens["prompt_tokens"],
        completion_tokens=tokens["completion_tokens"],
        cached_tokens=tokens["cached_tokens"],
    )
    # Kept even when the answer turns out to be unusable: it was paid for.
    await session.commit()
    return str(body["choices"][0]["message"]["content"] or "")
