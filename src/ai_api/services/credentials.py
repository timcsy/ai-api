"""Credential service: generate plaintext tokens + derive fingerprints."""
from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from ai_api.models import Credential

TOKEN_PREFIX = "aiapi_"

PUBLIC_DEVICE = "public_device"
OWN_DEVICE = "own_device"
PROGRAM = "program"
PUBLIC_DEVICE_LIFETIME = timedelta(hours=12)
IDLE_AFTER = timedelta(days=90)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)  # SQLite reads naive


def key_status(key: Credential, now: datetime | None = None) -> str:
    """active | revoked | expired | disabled — only `active` keys work."""
    if key.revoked_at is not None:
        return "revoked"
    if key.disabled_at is not None:
        return "disabled"
    if key.expires_at is not None and _aware(key.expires_at) <= (now or datetime.now(UTC)):
        return "expired"
    return "active"


def is_idle(key: Credential, now: datetime | None = None) -> bool:
    return _aware(key.last_used_at or key.created_at) < (now or datetime.now(UTC)) - IDLE_AFTER


@dataclass(frozen=True)
class GeneratedToken:
    plaintext: str
    fingerprint: str
    prefix: str


def generate_token() -> GeneratedToken:
    """Generate a new credential token.

    Format: ``aiapi_<32-byte url-safe base64 random>``.
    Returns plaintext (returned to caller once), fingerprint (SHA-256 hex), and
    the first 8 chars of the plaintext for display.
    """
    random_part = secrets.token_urlsafe(32)
    plaintext = TOKEN_PREFIX + random_part
    fingerprint = fingerprint_for(plaintext)
    prefix = plaintext[:8]
    return GeneratedToken(plaintext=plaintext, fingerprint=fingerprint, prefix=prefix)


def fingerprint_for(plaintext: str) -> str:
    return hashlib.sha256(plaintext.encode("utf-8")).hexdigest()
