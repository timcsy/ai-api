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

from ai_api.models import Allocation, Member, ModelCatalog
from ai_api.proxy.allowlist import check_allowed, parse_provider
from ai_api.proxy.guard import enforce_model_binding
from ai_api.services import budget_gate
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


@dataclass
class PreflightRejection:
    code: str
    message: str
    http_status: int
    allocation: Allocation | None = None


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


async def _how_to_get(session: AsyncSession, member_id: str, model: str) -> str:
    """Where to add a model this key lacks. Never reveals a model the member may not see."""
    member = await session.get(Member, member_id)
    named = await session.execute(
        select(ModelCatalog).where(
            ModelCatalog.status == "active",
            (ModelCatalog.slug == model) | ModelCatalog.slug.endswith(f"/{model}", autoescape=True),
        )
    )
    candidates = list(named.scalars())
    if member is None or not await ModelAccessService(session).visible_to_member(member, candidates):
        return f"平台沒有提供 {model}，或沒有開放給你。"
    return (
        f"想用 {model}：先到網站「分配」領取（領過就跳過），再到「金鑰」編輯這把金鑰，把它加進可用模型。"
    )


async def run_preflight(
    session: AsyncSession,
    *,
    settings: Any,
    token: str,
    requested_model: str,
) -> PreflightSuccess | PreflightRejection:
    """Run all pre-upstream checks. Returns success context or a rejection."""
    # Phase 20: token → application key → pick the scope allocation by request
    # model. Invalid token → 401; model outside the key's scope → model_mismatch.
    # (Provider allowlist runs after this so it can key off the resolved
    # allocation's canonical model, supporting bare-Codex-slug aliasing.)
    alloc_service = AllocationService(session)
    credential = await alloc_service.lookup_credential_by_token(token)
    if credential is None:
        return PreflightRejection("unauthorized", "invalid credential", 401)
    allocation = await alloc_service.resolve_scope_allocation(credential, requested_model)
    if allocation is None:
        # Attribute the reject to a representative allocation in the key's scope
        # (the only one, in the single-allocation case) so it shows in its calls.
        repr_alloc = await alloc_service.first_scope_allocation(credential)
        # Make it actionable: name the model(s) this key CAN call as the bare
        # slugs Codex's /model picker lists, so a stray pick gives a "switch to X"
        # message instead of a cryptic failure.
        allowed = await alloc_service.scope_models(credential)
        if allowed:
            picks = "、".join(sorted({m.split("/", 1)[-1] for m in allowed}))
            msg = (
                f"模型 '{requested_model}' 不在這把金鑰的範圍。"
                f"可用的模型有 {picks}。在 Codex 用 /model 選其中之一。"
                f"{await _how_to_get(session, credential.member_id, requested_model)}"
            )
        else:
            msg = f"model '{requested_model}' is not in this credential's scope"
        return PreflightRejection("model_mismatch", msg, 403, repr_alloc)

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
