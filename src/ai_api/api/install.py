"""Install-script endpoints (Phase 19).

Serve the Codex one-line installer per OS as plain text, injecting this
platform's base_url so the member never has to know or type it. The scripts
themselves run device-flow (no token copy-paste).
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse

import ai_api
from ai_api.api.deps import current_member
from ai_api.config import get_settings
from ai_api.services import codex_package

router = APIRouter()

_TEMPLATE_DIR = Path(ai_api.__file__).resolve().parent / "install"
# Put here when the image is built (clients/windows-setup, deploy/docker/Dockerfile).
_SETUP_DIR = Path("/app/windows-setup")
_EXE = "application/vnd.microsoft.portable-executable"


def _render(template_name: str) -> str:
    text = (_TEMPLATE_DIR / template_name).read_text(encoding="utf-8")
    base_url = get_settings().base_url.rstrip("/")
    return text.replace("__BASE_URL__", base_url)


@router.get("/install/codex.sh", response_class=PlainTextResponse)
async def install_codex_sh() -> str:
    """macOS / Linux installer: `curl -fsSL <base>/install/codex.sh | sh`."""
    return _render("codex.sh.tmpl")


@router.get("/install/codex.ps1", response_class=PlainTextResponse)
async def install_codex_ps1() -> str:
    """Windows installer: `irm <base>/install/codex.ps1 | iex`."""
    return _render("codex.ps1.tmpl")


@router.get("/install/codex-app.ps1", response_class=PlainTextResponse)
async def install_codex_app_ps1() -> str:
    """Windows: Codex itself, for when the helper cannot be used."""
    return _render("codex-app.ps1.tmpl")


@router.get("/install/codex-restore.sh", response_class=PlainTextResponse)
async def restore_codex_sh() -> str:
    """macOS / Linux restore: `curl -fsSL <base>/install/codex-restore.sh | sh`.

    Puts back the most recent installer backup (*.bak-<ts>) of config.toml /
    auth.json — switch Codex back to the settings you had before installing."""
    return _render("codex-restore.sh.tmpl")


@router.get("/install/codex-restore.ps1", response_class=PlainTextResponse)
async def restore_codex_ps1() -> str:
    """Windows restore: `irm <base>/install/codex-restore.ps1 | iex`."""
    return _render("codex-restore.ps1.tmpl")


@router.get("/install/codex-merge-history.sh", response_class=PlainTextResponse)
async def merge_history_codex_sh() -> str:
    """macOS / Linux: re-tag all stored Codex conversations to the current
    provider so they all show together (Codex groups history by provider and
    hides the others). Backs up sessions + state DB first. Reversible."""
    return _render("codex-merge-history.sh.tmpl")


@router.get("/install/codex-merge-history.ps1", response_class=PlainTextResponse)
async def merge_history_codex_ps1() -> str:
    """Windows: `irm <base>/install/codex-merge-history.ps1 | iex`."""
    return _render("codex-merge-history.ps1.tmpl")


def setup_program() -> Path | None:
    """The Windows setup program, if there is one made for this very platform:
    the address is part of the file, so a copy made for another one is no use."""
    program, made_for = _SETUP_DIR / "codex-setup.exe", _SETUP_DIR / "platform.txt"
    if not program.is_file() or not made_for.is_file():
        return None
    same = made_for.read_text(encoding="utf-8").strip().rstrip("/") == get_settings().base_url.rstrip("/")
    return program if same else None


@router.get("/install/windows")
def windows_setup_info() -> dict[str, Any]:
    """Whether the double-click setup is offered here, and its SHA-256."""
    program = setup_program()
    if program is None:
        return {"available": False}
    data = program.read_bytes()
    full = codex_package.current()
    return {
        "available": True,
        "url": "/install/codex-setup.exe",
        "sha256": hashlib.sha256(data).hexdigest(),
        "size": len(data),
        "version": int((_SETUP_DIR / "version.txt").read_text(encoding="utf-8")),
        "codex": codex_package.OFFICIAL + codex_package.PACKAGE,
        "full": full
        and {"url": "/install/codex-full.zip", "codex": full.version, "size": full.size, "sha256": full.sha256},
    }


@router.get("/install/codex-setup.exe", response_class=FileResponse)
def windows_setup() -> FileResponse:
    program = setup_program()
    if program is None:
        raise HTTPException(404, detail={"error": {"code": "not_found", "message": "not available here"}})
    return FileResponse(program, media_type=_EXE, filename=codex_package.HELPER)


@router.get("/install/codex-full.zip", response_class=FileResponse, dependencies=[Depends(current_member)])
def windows_both() -> FileResponse:
    """The helper and OpenAI's package. For our own people only: it is their software,
    handed out the way an organisation may, not offered to the public."""
    full = codex_package.current() if setup_program() else None
    if full is None:
        raise HTTPException(404, detail={"error": {"code": "not_found", "message": "not available here"}})
    return FileResponse(codex_package.folder() / full.file, media_type="application/zip", filename="codex-windows.zip")
