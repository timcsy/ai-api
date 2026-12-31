"""Top-level pytest configuration."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import AsyncClient

# Ensure src/ is on path even if package not installed in editable mode.
ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

# Provide deterministic defaults for tests if env not set.
os.environ.setdefault("ADMIN_BOOTSTRAP_TOKEN", "test-admin-token")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("AZURE_OPENAI_API_BASE", "https://test.openai.azure.com")
os.environ.setdefault("AZURE_OPENAI_API_KEY", "test-azure-key-DO-NOT-LEAK")
os.environ.setdefault("AZURE_OPENAI_API_VERSION", "2024-06-01")
os.environ.setdefault("AZURE_OPENAI_TEST_MODEL", "gpt-test")
os.environ.setdefault("OAUTH_REDIRECT_ALLOWLIST", "https://app.test/,https://myapp.example/")
# Phase 5: deterministic Fernet key for ProviderCredential encryption tests.
os.environ.setdefault(
    "PROVIDER_KEY_ENC_KEY", "wG4iqV3qxGqQfp_8ARDqVU93G8YzxBOFnHTL98_3l9I="
)



def _sqlite_keeps_the_moment() -> None:
    """SQLite stores the clock face and drops the zone, so midnight in Taiwan would be
    compared as midnight UTC. Postgres compares moments; make the tests do the same."""
    from datetime import UTC, datetime

    from sqlalchemy.dialects.sqlite.base import DATETIME

    original = DATETIME.bind_processor

    def bind_processor(self, dialect):  # type: ignore[no-untyped-def]
        write = original(self, dialect)
        return lambda v: write(v.astimezone(UTC) if isinstance(v, datetime) and v.tzinfo else v)

    DATETIME.bind_processor = bind_processor  # type: ignore[method-assign]


_sqlite_keeps_the_moment()


@pytest_asyncio.fixture
async def make_provider_credential():
    """Phase 5: helper to inject a ProviderCredential row for tests. Shared
    across contract/integration to avoid duplication."""
    from ai_api.db import get_sessionmaker
    from ai_api.services.provider_credentials import ProviderCredentialService

    sm = get_sessionmaker()

    async def _make(
        *,
        provider: str,
        label: str = "test",
        api_key: str = "test-key-1234",
        base_url: str | None = None,
        extra_config: dict | None = None,
    ):
        async with sm() as s:
            cred = await ProviderCredentialService(s).create(
                provider=provider,
                label=label,
                api_key=api_key,
                base_url=base_url,
                extra_config=extra_config,
            )
            await s.commit()
            return cred

    return _make


@pytest.fixture
def make_group(app_client: AsyncClient, admin_headers: dict[str, str]):
    """make_group("name", member_id, …) → the group's id; reuses a group of that name."""

    async def _make(name: str, *member_ids: str) -> str:
        r = await app_client.get("/admin/groups", headers=admin_headers)
        gid = next((g["id"] for g in r.json() if g["name"] == name), None)
        if gid is None:
            r = await app_client.post("/admin/groups", headers=admin_headers, json={"name": name})
            gid = r.json()["id"]
        if member_ids:
            r = await app_client.post(
                f"/admin/groups/{gid}/members", headers=admin_headers,
                json={"member_ids": list(member_ids)},
            )
            assert r.status_code == 200, r.text
        return gid

    return _make
