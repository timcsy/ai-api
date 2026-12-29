"""Application settings loaded from environment / .env file."""
from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Well-known dev default for ADMIN_BOOTSTRAP_TOKEN. Shared with the startup
# guard (main.create_app) and its tests so the "is this still the insecure
# default?" check has a single source of truth.
DEFAULT_ADMIN_BOOTSTRAP_TOKEN = "local-dev-admin-only"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = Field(
        default="sqlite+aiosqlite:///./ai_api.db",
        alias="DATABASE_URL",
    )
    # DB connection pool (PostgreSQL only; ignored for SQLite). Defaults raised
    # above SQLAlchemy's 5+10 so each pod can absorb concurrent long-running
    # /v1 calls without exhausting the pool. Total across pods must stay under
    # Postgres max_connections — size per cluster via these env vars.
    db_pool_size: int = Field(default=20, alias="DB_POOL_SIZE")
    db_max_overflow: int = Field(default=30, alias="DB_MAX_OVERFLOW")
    db_pool_timeout: int = Field(default=30, alias="DB_POOL_TIMEOUT")
    db_pool_recycle: int = Field(default=1800, alias="DB_POOL_RECYCLE")
    admin_bootstrap_token: str = Field(
        default=DEFAULT_ADMIN_BOOTSTRAP_TOKEN,
        alias="ADMIN_BOOTSTRAP_TOKEN",
    )

    azure_openai_api_base: str = Field(default="", alias="AZURE_OPENAI_API_BASE")
    azure_openai_api_key: str = Field(default="", alias="AZURE_OPENAI_API_KEY")
    azure_openai_api_version: str = Field(
        default="2024-06-01", alias="AZURE_OPENAI_API_VERSION"
    )
    azure_openai_test_model: str = Field(
        default="gpt-4o-mini", alias="AZURE_OPENAI_TEST_MODEL"
    )

    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    # Phase 2: auth
    base_url: str = Field(default="http://localhost:8000", alias="BASE_URL")
    cookie_secure: bool = Field(default=False, alias="COOKIE_SECURE")
    cookie_domain: str = Field(default="", alias="COOKIE_DOMAIN")
    google_oauth_client_id: str = Field(default="", alias="GOOGLE_OAUTH_CLIENT_ID")
    google_oauth_client_secret: str = Field(default="", alias="GOOGLE_OAUTH_CLIENT_SECRET")
    google_discovery_url: str = Field(
        default="https://accounts.google.com/.well-known/openid-configuration",
        alias="GOOGLE_DISCOVERY_URL",
    )

    # Phase 2.5: hardening
    allowed_providers: list[str] = Field(
        default=["azure", "openai", "anthropic", "gemini"],
        alias="ALLOWED_PROVIDERS",
    )
    anomaly_check_interval_min: int = Field(default=5, alias="ANOMALY_CHECK_INTERVAL_MIN")
    anomaly_threshold_multiplier: float = Field(
        default=10.0, alias="ANOMALY_THRESHOLD_MULTIPLIER"
    )
    anomaly_absolute_cold_start: int = Field(
        default=10000, alias="ANOMALY_ABSOLUTE_COLD_START"
    )
    anomaly_min_calls: int = Field(default=100, alias="ANOMALY_MIN_CALLS")
    # Spec 066: successful calls by one person in any 60 minutes; service use is exempt.
    pace_remind_calls: int = Field(default=600, alias="PACE_REMIND_CALLS")
    pace_slow_calls: int = Field(default=1200, alias="PACE_SLOW_CALLS")
    pace_slow_per_minute: int = Field(default=20, ge=1, alias="PACE_SLOW_PER_MINUTE")
    pace_at_once: int = Field(default=8, ge=1, alias="PACE_AT_ONCE")  # per person and pod
    pace_pods: int = Field(default=1, ge=1, alias="PACE_PODS")
    perip_lockout_threshold: int = Field(default=100, alias="PERIP_LOCKOUT_THRESHOLD")

    # Phase 3a: usage & billing
    cors_origins: list[str] = Field(default=[], alias="CORS_ORIGINS")

    # Phase 13: subscription override for which audit event types trigger emails.
    # Empty list = use built-in default (allocation_quarantined / responses_upstream_error_burst
    # / provider_credential_auth_failed). Operator can override at deploy time via
    # NOTIFY_EVENT_TYPES_OVERRIDE="type_a,type_b".
    notify_event_types_override: list[str] = Field(
        default=[], alias="NOTIFY_EVENT_TYPES_OVERRIDE"
    )
    # Phase 13 US3: upstream error-burst detector thresholds.
    upstream_burst_threshold: int = Field(default=10, alias="UPSTREAM_BURST_THRESHOLD")
    upstream_burst_window_minutes: int = Field(
        default=5, alias="UPSTREAM_BURST_WINDOW_MINUTES"
    )

    # Phase 12: edge request body limit (informational, mirrors the value baked
    # into the frontend nginx pod via Helm — admin UI shows it so users know
    # how big a payload is accepted before they hit 413). Single source of
    # truth is the Helm value `requestBodyLimitMB`.
    request_body_limit_mb: int = Field(default=100, alias="REQUEST_BODY_LIMIT_MB")

    # Image-count mitigation: when a provider rejects a request for exceeding its
    # per-request image cap (e.g. Azure "Exceeded maximum number of images (50)"),
    # drop the OLDEST images down to that cap (keep the most recent N, replace the
    # rest with a text placeholder) and retry ONCE. Reactive: requests under the cap
    # are never touched. Off ⇒ the provider 4xx passes through unchanged.
    image_trim_enabled: bool = Field(default=True, alias="IMAGE_TRIM_ENABLED")

    # OAuth (first-party Authorization Code + PKCE): comma-separated redirect_uri
    # prefixes an app may be handed a code back to. Empty ⇒ the authorize step is
    # refused (fail-closed) — this allowlist is the critical anti-open-redirect
    # defense (a stray redirect_uri = token theft).
    oauth_redirect_allowlist: str = Field(default="", alias="OAUTH_REDIRECT_ALLOWLIST")

    # Phase 5: provider credential encryption
    # 32-byte url-safe base64 Fernet key (e.g., Fernet.generate_key()).
    # In production this MUST come from a K8s Secret; empty value triggers
    # startup failure when ProviderCredential code paths run.
    provider_key_enc_key: str = Field(default="", alias="PROVIDER_KEY_ENC_KEY")


@lru_cache
def get_settings() -> Settings:
    return Settings()
