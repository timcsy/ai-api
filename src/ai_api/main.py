"""FastAPI application entrypoint."""
from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from ai_api.api import (
    admin_access,
    admin_audit,
    admin_budget,
    admin_catalog,
    admin_diagnose,
    admin_groups,
    admin_members,
    admin_model_access,
    admin_notifications,
    admin_oauth,
    admin_org_rules,
    admin_organizations,
    admin_overview,
    admin_prices,
    admin_providers,
    admin_self_service,
    admin_suppliers,
    admin_system,
    allocations,
    auth,
    catalog,
    credentials,
    device,
    groups,
    health,
    install,
    join,
    me,
    oauth,
    records,
    usage,
)
from ai_api.config import get_settings
from ai_api.db import dispose_engine
from ai_api.observability.logging import setup_logging
from ai_api.observability.request_id import RequestIdMiddleware
from ai_api.org_scope import OrgScopeMiddleware
from ai_api.proxy.detached import drain_detached
from ai_api.proxy.device_status import router as device_status_router
from ai_api.proxy.models import router as models_router
from ai_api.proxy.realtime import router as realtime_router
from ai_api.proxy.registry import build_router as build_proxy_registry_router
from ai_api.proxy.responses import router as responses_router
from ai_api.proxy.router import router as proxy_router
from ai_api.services.pace import PaceMiddleware


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    setup_logging()
    yield
    await drain_detached()
    await dispose_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="AI API Manager — Gateway Core",
        version="0.1.0",
        lifespan=lifespan,
    )

    app.add_middleware(RequestIdMiddleware)
    app.add_middleware(OrgScopeMiddleware)
    app.add_middleware(PaceMiddleware)

    # Phase 3a: CORS for upcoming 3b SPA. Allowlist driven by Settings.cors_origins.
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    app.include_router(health.router, tags=[])
    app.include_router(auth.router, tags=["auth"])
    app.include_router(me.router, tags=["me"])
    app.include_router(join.router, tags=["join"])
    app.include_router(groups.router, tags=["groups"])
    app.include_router(device.router, tags=["device"])
    app.include_router(oauth.router, tags=["oauth"])
    app.include_router(admin_oauth.router, prefix="/admin", tags=["admin-oauth"])
    app.include_router(install.router, tags=["install"])
    app.include_router(allocations.router, prefix="/admin", tags=["admin"])
    app.include_router(credentials.router, prefix="/admin", tags=["admin-credentials"])
    app.include_router(records.router, prefix="/admin", tags=["admin"])
    # Before the next one: /members/money is not a member.
    app.include_router(admin_overview.router, prefix="/admin", tags=["admin-overview"])
    app.include_router(admin_members.router, prefix="/admin", tags=["admin-members"])
    app.include_router(admin_providers.router, prefix="/admin", tags=["admin-providers"])
    app.include_router(admin_suppliers.router, prefix="/admin", tags=["admin-suppliers"])
    app.include_router(admin_groups.router, prefix="/admin", tags=["admin-groups"])
    app.include_router(admin_organizations.router, prefix="/admin", tags=["admin-organizations"])
    app.include_router(admin_org_rules.router, prefix="/admin", tags=["admin-organizations"])
    app.include_router(admin_self_service.router, prefix="/admin", tags=["admin-self-service"])
    app.include_router(admin_prices.router, prefix="/admin", tags=["admin-prices"])
    # model_access (PATCH .../access) MUST register BEFORE admin_catalog (PATCH
    # .../{slug}) so the more-specific /access route wins via order.
    app.include_router(admin_model_access.router, prefix="/admin", tags=["admin-model-access"])
    app.include_router(admin_catalog.router, prefix="/admin", tags=["admin-catalog"])
    app.include_router(admin_audit.router, prefix="/admin", tags=["admin-audit"])
    app.include_router(admin_diagnose.router, prefix="/admin", tags=["admin-diagnose"])
    app.include_router(admin_access.router, prefix="/admin", tags=["admin-access"])
    app.include_router(admin_budget.router, prefix="/admin", tags=["admin-budget"])
    app.include_router(admin_system.router, prefix="/admin", tags=["admin-system"])
    app.include_router(
        admin_notifications.router, prefix="/admin/notifications", tags=["admin-notifications"]
    )
    app.include_router(usage.router, prefix="/admin", tags=["admin-usage"])
    app.include_router(catalog.router, prefix="/catalog", tags=["catalog"])
    app.include_router(proxy_router, prefix="/v1", tags=["proxy"])  # chat (streaming)
    app.include_router(device_status_router, prefix="/v1", tags=["proxy"])  # GET /v1/device/status
    app.include_router(models_router, prefix="/v1", tags=["proxy"])  # model discovery (GET /v1/models)
    app.include_router(responses_router, prefix="/v1", tags=["proxy"])  # responses (streaming)
    app.include_router(realtime_router, prefix="/v1", tags=["proxy"])  # realtime (live transcription WS)
    # Phase 31: all non-streaming inference endpoints come from the data-driven
    # registry (embeddings/ocr/images/rerank/audio + moderation/search/image_edit).
    app.include_router(build_proxy_registry_router(), prefix="/v1", tags=["proxy"])

    # Phase 017 FR-006: refuse to start in production (COOKIE_SECURE=true) when
    # ADMIN_BOOTSTRAP_TOKEN is empty or still the well-known dev default — that
    # token is a publicly-known admin skeleton key. Dev (COOKIE_SECURE=false)
    # keeps the zero-config default usable. Never echo the token value.
    from ai_api.config import DEFAULT_ADMIN_BOOTSTRAP_TOKEN

    if settings.cookie_secure and settings.admin_bootstrap_token in (
        "",
        DEFAULT_ADMIN_BOOTSTRAP_TOKEN,
    ):
        raise RuntimeError(
            "ADMIN_BOOTSTRAP_TOKEN is empty or still the dev default — refusing "
            "to start in production (COOKIE_SECURE=true). Set a strong random "
            "value via the deployment secret."
        )
    # Phase 5 FR-011 / SC-006: validate Fernet key at app construction so a
    # missing/malformed PROVIDER_KEY_ENC_KEY causes pod to refuse to start
    # (CrashLoopBackOff) rather than failing at first credential operation.
    from ai_api.services.crypto import get_fernet

    get_fernet()
    # Phase 2.5 FR-003: empty provider allowlist is a config error.
    if not settings.allowed_providers:
        raise RuntimeError(
            "ALLOWED_PROVIDERS is empty — refusing to start. "
            "Set at least one provider (e.g. ['azure'])."
        )
    return app


app = create_app()
