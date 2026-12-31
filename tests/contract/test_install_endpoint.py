"""Phase 19 US2/US3 — install-script endpoints contract.

The dashboard's one-line install command points at these endpoints. The returned
script must carry the platform base_url, configure the custom `ccsh` provider
(Responses wire api, platform auth, no websockets), use device-flow + auth.json
(no env var), and write config merge-style so a /model switch does not decouple
(no readonly / wrapper).
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from httpx import AsyncClient

from ai_api.api import install
from ai_api.config import get_settings


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/install/codex.sh", "/install/codex.ps1"])
async def test_install_script_served_with_required_config(
    app_client: AsyncClient, path: str
) -> None:
    r = await app_client.get(path)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/plain")
    body = r.text
    assert len(body) > 200

    # Points at the platform + custom provider (US2/US3).
    assert get_settings().base_url.rstrip("/") in body  # injected base_url
    assert "model_providers.ccsh" in body
    assert 'wire_api = "responses"' in body
    assert "requires_openai_auth = true" in body
    # device-flow + no env var.
    assert "/device/authorize" in body
    assert "/device/token" in body
    assert "codex login --with-api-key" in body
    # Pins Codex's default model from the device-flow response (else Codex uses
    # its own built-in default model instead of the one the key grants). The
    # literal differs per shell (sh writes model = "..."; ps1 uses backtick
    # quotes), so match the common "model = " prefix.
    assert "model = " in body


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/install/codex.sh", "/install/codex.ps1"])
async def test_install_script_failsoft_when_cli_unavailable(
    app_client: AsyncClient, path: str
) -> None:
    """A Codex CLI install failure (network / AV / unsupported OS) must NOT
    hard-abort before the device-flow. The script tracks CLI availability in a
    flag and, when the CLI is missing, still writes config + mints a key and
    hands it over for a manual finish — so the member isn't left with nothing."""
    body = (await app_client.get(path)).text
    flag = "CODEX_CLI" if path.endswith(".sh") else "CodexCli"
    assert flag in body  # CLI presence is tracked, not assumed to be exit-on-fail
    # The degraded branch surfaces the key + how to finish (provider already set).
    assert "金鑰" in body
    assert "codex login --with-api-key" in body  # the manual-finish hint survives


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/install/codex.sh", "/install/codex.ps1"])
async def test_cli_is_opt_in_default_skips_to_desktop(
    app_client: AsyncClient, path: str
) -> None:
    """Most members use the Codex desktop app, not the CLI. The CLI install is
    OPT-IN (default skip): the script gates the large GitHub download behind an
    explicit flag, writes the key straight into auth.json so the desktop app /
    editor extension picks it up with no manual entry, and verifies over HTTPS
    (no CLI needed)."""
    body = (await app_client.get(path)).text
    # Opt-in marker + the gate variable (install is conditional, not forced).
    assert "CODEX_WITH_CLI" in body
    gate = "WANT_CLI" if path.endswith(".sh") else "WantCli"
    assert gate in body
    # Key written directly to auth.json for the desktop app (no CLI dependency).
    assert "OPENAI_API_KEY" in body
    # Self-test hits the gateway over HTTPS with the minted key.
    assert "/models" in body
    assert "Bearer" in body


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/install/codex.sh", "/install/codex.ps1"])
async def test_install_script_no_decouple_strategy(app_client: AsyncClient, path: str) -> None:
    """US3: merge-style default provider + websockets off; never readonly/wrapper."""
    body = (await app_client.get(path)).text
    assert 'model_provider = "ccsh"' in body  # default provider survives /model switch
    # Built-in openai provider redirected here too, so a pre-switch (openai-pinned)
    # chat keeps working on this platform instead of hitting api.openai.com + 401.
    # (ASCII-only: a non-ASCII char in the config block broke config.toml loading.)
    assert "openai_base_url" in body
    assert get_settings().base_url.rstrip("/") in body
    assert "supports_websockets = false" in body
    # Must NOT rely on read-only config or a wrapper/alias.
    low = body.lower()
    assert "chmod a-w" not in low
    assert "readonly" not in low
    assert "alias codex" not in low


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/install/codex.sh", "/install/codex.ps1"])
async def test_install_script_hardening(app_client: AsyncClient, path: str) -> None:
    """Phase 052: existing-login users must install cleanly.

    - `codex logout` runs BEFORE `codex login --with-api-key` so a stale prior
      login (e.g. a ChatGPT account) can't take precedence.
    - existing config/auth are backed up (timestamped) before being modified.
    - the script reminds the user to close a running Codex desktop app first.
    """
    body = (await app_client.get(path)).text
    # logout clears any prior login, and must precede our login.
    assert "codex logout" in body
    assert body.index("codex logout") < body.index("codex login --with-api-key")
    # timestamped backup before touching files.
    assert ".bak-" in body
    assert "備份" in body
    # remind the user to close a running Codex desktop app (incl. Windows tray).
    assert "桌面版" in body


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/install/codex.sh", "/install/codex.ps1"])
async def test_auth_path_var_not_clobbered_by_authorize_response(
    app_client: AsyncClient, path: str
) -> None:
    """Regression (2026-10-01, real Windows run): the auth.json PATH variable
    must NOT be reused for the /device/authorize RESPONSE. The response is now
    written to auth.json in step 4, so clobbering the path makes Set-Content /
    python write the key to a garbage path and crash.

    PowerShell variables are CASE-INSENSITIVE, so `$auth` IS `$Auth` (the path) —
    the response must use a clearly different name (e.g. $devAuth / DEV_AUTH)."""
    import re

    body = (await app_client.get(path)).text
    if path.endswith(".sh"):
        # The authorize curl result must not land in $AUTH (the auth.json path).
        assert not re.search(r"(?<![A-Z_])AUTH=\$\(curl", body)
        assert "DEV_AUTH=$(curl" in body
    else:
        # Case-insensitive: forbid `$auth = Invoke-RestMethod` in any casing.
        assert not re.search(r"\$auth\s*=\s*Invoke-RestMethod", body, re.IGNORECASE)
        assert "$devAuth = Invoke-RestMethod" in body


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/install/codex-restore.sh", "/install/codex-restore.ps1"])
async def test_restore_script_served(app_client: AsyncClient, path: str) -> None:
    """Restore endpoint puts back the most recent installer backup (*.bak-<ts>)."""
    r = await app_client.get(path)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/plain")
    body = r.text
    assert get_settings().base_url.rstrip("/") in body
    assert ".bak-" in body  # restores from the installer's backups
    assert "config.toml" in body and "auth.json" in body
    assert "桌面版" in body  # same close-desktop reminder as install


# Regression: a bare `$VAR` immediately followed by a non-ASCII char (e.g. a
# fullwidth paren in the Chinese messages) makes some shells swallow the leading
# byte of that char into the variable name → `set -u` "unbound variable" crash
# (hit on a real macOS install, 2026-07-03). Every var abutting non-ASCII text
# MUST be braced (${VAR}). Guard all install scripts against reintroducing it.
@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/install/codex.sh", "/install/codex.ps1"])
async def test_install_warns_history_is_provider_grouped(
    app_client: AsyncClient, path: str
) -> None:
    """Switching providers HIDES (never deletes) the old account's Codex chats.
    The installer must say so and point at the merge helper, so members don't
    think their history is gone."""
    body = (await app_client.get(path)).text
    assert "供應商" in body  # explains the provider-grouping behaviour
    assert "codex resume" in body  # one recovery path
    assert "codex-merge-history" in body  # the merge helper command


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "path", ["/install/codex-merge-history.sh", "/install/codex-merge-history.ps1"]
)
async def test_merge_history_script_served(app_client: AsyncClient, path: str) -> None:
    """The merge helper re-tags stored conversations to the current provider so
    they all show together — backing up sessions + the state DB first."""
    r = await app_client.get(path)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/plain")
    body = r.text
    assert get_settings().base_url.rstrip("/") in body
    # Backs up before changing anything (reversible), and reminds to close desktop.
    assert ".bak-" in body
    assert "桌面版" in body
    # Re-tags both stores: SQLite threads.model_provider + rollout session_meta.
    assert "model_provider" in body
    assert "threads" in body
    assert "rollout-" in body
    # Reads the active provider from config.toml (the merge target).
    assert "config.toml" in body


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "path", ["/install/codex.sh", "/install/codex.ps1",
             "/install/codex-restore.sh", "/install/codex-restore.ps1",
             "/install/codex-merge-history.sh", "/install/codex-merge-history.ps1"],
)
async def test_no_unbraced_var_before_non_ascii(app_client: AsyncClient, path: str) -> None:
    import re

    body = (await app_client.get(path)).text
    # `$name` (not `${name}`) directly followed by a non-ASCII byte.
    offenders = re.findall(r"\$[A-Za-z_][A-Za-z0-9_]*[^\x00-\x7F]", body)
    assert not offenders, f"{path}: unbraced $VAR before non-ASCII: {offenders[:5]}"


# --- Windows setup program (spec 067) ---------------------------------------


@pytest.fixture
def setup_program(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(install, "_SETUP_DIR", tmp_path)
    monkeypatch.setenv("CODEX_PACKAGE_DIR", str(tmp_path / "codex"))
    return tmp_path


async def test_no_setup_program_is_not_offered(app_client: AsyncClient, setup_program: Path) -> None:
    assert (await app_client.get("/install/windows")).json() == {"available": False}
    assert (await app_client.get("/install/codex-setup.exe")).status_code == 404


async def test_setup_program_built_for_another_address_is_not_offered(
    app_client: AsyncClient, setup_program: Path
) -> None:
    (setup_program / "codex-setup.exe").write_bytes(b"MZ")
    (setup_program / "platform.txt").write_text("https://somewhere.example")
    assert (await app_client.get("/install/windows")).json() == {"available": False}
    assert (await app_client.get("/install/codex-setup.exe")).status_code == 404


async def test_setup_program_is_served_with_its_hash(app_client: AsyncClient, setup_program: Path) -> None:
    (setup_program / "codex-setup.exe").write_bytes(b"MZ program")
    (setup_program / "platform.txt").write_text(get_settings().base_url + "\n")
    (setup_program / "version.txt").write_text("7\n")
    info = (await app_client.get("/install/windows")).json()
    r = await app_client.get(info["url"])
    assert info == {
        "available": True, "url": "/install/codex-setup.exe", "size": 10, "version": 7, "full": None,
        "codex": "https://persistent.oaistatic.com/codex-app-prod/ChatGPT-x64.msix",
        "sha256": hashlib.sha256(r.content).hexdigest(),
    }
    assert "attachment" in r.headers["content-disposition"]
    assert "codex-helper.exe" in r.headers["content-disposition"]



async def test_codex_itself_can_be_installed_with_a_command(app_client: AsyncClient) -> None:
    r = await app_client.get("/install/codex-app.ps1")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    assert "Add-ProvisionedAppxPackage" in r.text and "__BASE_URL__" not in r.text
