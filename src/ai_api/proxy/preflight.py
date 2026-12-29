"""Phase 11: shared pre-flight pipeline for proxy endpoints.

Both `/v1/chat/completions` and `/v1/responses` run the same authorization /
attribution / quota / binding / access / credential checks before talking to the
upstream. This module centralizes that pipeline so the two endpoints can't drift.

Returns a structured result rather than raising: the caller owns call recording,
and (per the "bind context before raising" lesson) the allocation is bound onto
the rejection so allocation-attributed rejects still record an allocation_id.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai_api.models import Allocation, Credential, Member, ModelCatalog
from ai_api.proxy.allowlist import check_allowed, parse_provider
from ai_api.proxy.auth import explain_unusable
from ai_api.proxy.guard import enforce_model_binding
from ai_api.services import budget_gate, pace
from ai_api.services.access import AccessService
from ai_api.services.allocations import AllocationService
from ai_api.services.model_access import ModelAccessService
from ai_api.services.provider_credentials import (
    ProviderCredentialService,
    ProviderUnavailableError,
    ResolvedCredential,
)
from ai_api.services.quota import (
    current_month_cost,
    current_month_usage,
    is_over_cost_quota,
    is_over_quota,
)


@dataclass
class PreflightSuccess:
    allocation: Allocation
    provider: str
    resolved: ResolvedCredential
    upstream_model: str
    # The allocation's canonical (provider-prefixed) slug, e.g. `azure/gpt-5.4`.
    # Downstream catalog/capability checks key off this, not the raw request
    # string (which may be a bare Codex slug aliased into scope).
    canonical_model: str
    credential_id: str | None = None


@dataclass
class PreflightRejection:
    code: str
    message: str
    http_status: int
    allocation: Allocation | None = None
    credential_id: str | None = None


async def _resolve_credential(
    service: ProviderCredentialService, provider: str, settings: Any
) -> ResolvedCredential:
    """DB-first credential lookup with Azure env fallback for transitional release."""
    cred = await service.get_next(provider)
    if cred is not None:
        return cred
    if provider == "azure" and settings.azure_openai_api_key:
        return ResolvedCredential(
            id="env-fallback",
            provider="azure",
            label="env-fallback",
            api_key=settings.azure_openai_api_key,
            base_url=settings.azure_openai_api_base or None,
            extra_config={"api_version": settings.azure_openai_api_version},
        )
    raise ProviderUnavailableError(provider)


async def resolve_credential_for_model(
    session: AsyncSession, model_row: Any, provider: str, settings: Any
) -> ResolvedCredential:
    """Resolve the credential a catalog model should use, honouring its pin.

    If the model row pins a specific credential (`provider_credential_id`), route
    there (the resource that hosts its deployment); otherwise round-robin across
    the provider's active credentials (with Azure env fallback). Raises
    ProviderUnavailableError when a pin is set but unusable (disabled/deleted/
    different provider) or no credential is available — so the admin test paths
    surface the same routing as the live proxy instead of round-robining onto a
    resource that lacks the deployment (→ 404 DeploymentNotFound).
    """
    service = ProviderCredentialService(session)
    pinned_id = getattr(model_row, "provider_credential_id", None) if model_row else None
    if pinned_id:
        resolved = await service.resolve_active_by_id(pinned_id)
        if resolved is None or resolved.provider != provider:
            raise ProviderUnavailableError(provider)
        return resolved
    return await _resolve_credential(service, provider, settings)


_SWITCH = "可以先在 Codex 用 /model 換別的模型；需要提高請聯絡管理員。"


async def _not_open(access: AccessService, credential: Credential, model: str) -> str:
    """Same words whether the model is hidden or does not exist."""
    names = sorted({m.split("/", 1)[-1] for m in await access.usable_models(credential)})
    picks = f"可用的模型有 {'、'.join(names)}，在 Codex 用 /model 選其中之一。" if names else ""
    return f"平台沒有提供 {model}，或沒有開放給這把金鑰。{picks}"


async def run_preflight(
    session: AsyncSession,
    *,
    settings: Any,
    token: str,
    requested_model: str,
) -> PreflightSuccess | PreflightRejection:
    """Run all pre-upstream checks. Returns success context or a rejection."""
    keys = AllocationService(session)
    credential = await keys.lookup_credential_by_token(token)
    if credential is None:
        return PreflightRejection(*await explain_unusable(token, keys), 401)
    result = await _check(session, settings, credential, requested_model)
    result.credential_id = credential.id
    if isinstance(result, PreflightSuccess):
        entry = result.allocation
        # Service use is bursty by design and has its own limits.
        if not entry.is_service_allocation and not await pace.take_turn(session, credential.member_id):
            return PreflightRejection("too_fast", pace.TOO_FAST, 429, entry, credential.id)
    return result


async def _check(
    session: AsyncSession, settings: Any, credential: Credential, requested_model: str
) -> PreflightSuccess | PreflightRejection:
    access = AccessService(session)
    allocation = await access.resolve(credential, requested_model)
    if allocation is None:
        return PreflightRejection(
            "model_mismatch",
            await _not_open(access, credential, requested_model),
            403,
            # So the reject also shows in the key's own call list.
            await AllocationService(session).first_scope_allocation(credential),
        )
    return await _check_entry(session, settings, allocation)


async def preflight_for_member(
    session: AsyncSession, *, settings: Any, member_id: str, slug: str
) -> PreflightSuccess | PreflightRejection:
    """The same checks for a call the platform makes for someone, without a key."""
    allocation = await AccessService(session).resolve_for_member(member_id, slug)
    if allocation is None:
        return PreflightRejection("model_mismatch", f"{slug} 沒有開放給你使用。", 403)
    return await _check_entry(session, settings, allocation)


async def _check_entry(
    session: AsyncSession, settings: Any, allocation: Allocation
) -> PreflightSuccess | PreflightRejection:
    # Canonical model = the allocation's provider-prefixed slug. Provider routing,
    # catalog lookup and the upstream call all key off this, so a bare Codex slug
    # (gpt-5.4) behaves exactly like its scoped azure/gpt-5.4.
    canonical_model = allocation.resource_model
    provider, _ = parse_provider(canonical_model)
    if not check_allowed(provider, settings.allowed_providers):
        return PreflightRejection(
            "provider_not_allowed",
            f"provider '{provider}' is not in the allowlist",
            403,
            allocation,
        )

    if allocation.status.value == "revoked":
        return PreflightRejection(
            "allocation_revoked", "allocation has been revoked", 403, allocation
        )
    if allocation.status.value == "quarantined":
        return PreflightRejection(
            "allocation_quarantined",
            "allocation is quarantined due to anomalous usage",
            403,
            allocation,
        )
    if allocation.status.value == "paused":
        return PreflightRejection(
            "allocation_paused", "allocation is paused", 403, allocation
        )

    # Monthly token quota. Steps aside once the personal budget is enforced: limits
    # belong to the person, not to each model (history/017).
    if allocation.quota_tokens_per_month is not None and not await budget_gate.governs(
        session, allocation
    ):
        usage = await current_month_usage(session, allocation.id)
        if is_over_quota(allocation, usage):
            return PreflightRejection(
                "quota_exceeded",
                f"模型 {canonical_model} 本月的額度已用完"
                f"（{usage:,}／{allocation.quota_tokens_per_month:,} tokens），下個月恢復。{_SWITCH}",
                403,
                allocation,
            )

    # Monthly cost quota (Phase 33): cross-unit USD spend cap, governs every endpoint
    # (token + non-token) via the cost common denominator. Independent of the token
    # cap — either one trips. Unpriced calls accrue 0, so they aren't governed here.
    if allocation.quota_cost_usd_per_month is not None:
        spent = await current_month_cost(session, allocation.id)
        if is_over_cost_quota(allocation, spent):
            return PreflightRejection(
                "cost_quota_exceeded",
                f"模型 {canonical_model} 本月的花費上限已用完"
                f"（${spent:.2f}／${allocation.quota_cost_usd_per_month:.2f}），下個月恢復。{_SWITCH}",
                403,
                allocation,
            )

    # Annual budget (spec 060). Off unless an admin switched it on.
    budget_message = await budget_gate.check(session, allocation, canonical_model)
    if budget_message is not None:
        return PreflightRejection("budget_limited", budget_message, 403, allocation)

    # Model binding.
    from fastapi import HTTPException

    try:
        enforce_model_binding(allocation, canonical_model)
    except HTTPException as exc:
        return PreflightRejection(
            exc.detail["error"]["code"],  # type: ignore[index]
            exc.detail["error"]["message"],  # type: ignore[index]
            exc.status_code,
            allocation,
        )

    # Model access policy (defensive secondary check; catalog filter is primary).

    model_row = (
        await session.execute(
            select(ModelCatalog).where(ModelCatalog.slug == canonical_model)
        )
    ).scalar_one_or_none()
    if model_row is not None:
        member_row = await session.get(Member, allocation.member_id)
        if member_row is not None and not await ModelAccessService(session).is_accessible(
            member_row, model_row
        ):
            return PreflightRejection(
                "model_forbidden",
                f"model '{canonical_model}' is not accessible to this member",
                403,
                allocation,
            )

    # Resolve provider credential. A catalog model may PIN itself to ONE specific
    # credential (the Azure resource that actually hosts its deployment); routing
    # there avoids the round-robin landing on a resource that lacks the deployment
    # (→ 404 DeploymentNotFound). NULL pin ⇒ round-robin across the provider's
    # active credentials (the pre-existing behaviour, with Azure env fallback).
    cred_service = ProviderCredentialService(session)
    pinned_id = model_row.provider_credential_id if model_row is not None else None
    if pinned_id:
        resolved_opt = await cred_service.resolve_active_by_id(pinned_id)
        if resolved_opt is None or resolved_opt.provider != provider:
            return PreflightRejection(
                "provider_unavailable",
                f"model '{canonical_model}' is pinned to a provider credential that "
                f"is not usable (disabled, deleted, or a different provider); an "
                f"admin must re-pin the model or re-enable that credential",
                503,
                allocation,
            )
        resolved = resolved_opt
    else:
        try:
            resolved = await _resolve_credential(cred_service, provider, settings)
        except ProviderUnavailableError:
            return PreflightRejection(
                "provider_unavailable",
                f"no active credential for provider '{provider}'",
                503,
                allocation,
            )

    # litellm needs a provider prefix to route; un-prefixed catalog slugs get the
    # resolved provider prepended (preserves the pre-alias behavior).
    upstream_model = (
        canonical_model if "/" in canonical_model else f"{provider}/{canonical_model}"
    )
    return PreflightSuccess(
        allocation=allocation,
        provider=provider,
        resolved=resolved,
        upstream_model=upstream_model,
        canonical_model=canonical_model,
    )
