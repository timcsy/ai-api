"""Codex's own plugin list, kept for computers that cannot fetch it from GitHub.

Codex reads the list from a copy of github.com/openai/plugins in its folder. Without
Git it often fails to get one and falls back to an old export from before there was
a list for API keys: the store is empty then (specs/069-codex-install). The helper
puts this copy there; Codex goes on updating it by itself wherever it can.
"""
from __future__ import annotations

import json
import re
import zipfile
from collections.abc import Callable
from pathlib import Path

import httpx

from ai_api.services.codex_package import folder

LIST = ".agents/plugins/api_marketplace.json"  # what API-key sign-ins are shown
FULL = ".agents/plugins/marketplace.json"  # Codex wants this one to be there too
_NEWEST = "https://api.github.com/repos/{}/commits/HEAD"
_SOURCE = "https://codeload.github.com/{}/zip/{}"
OFFICIAL, NEON = "openai/plugins", "neondatabase/agent-skills"


def current(kind: str = "plugins") -> tuple[Path, str] | None:
    """The file and the version (a commit) it was made from; `neon` is the other kind."""
    found = sorted(folder().glob(f"{kind}-*.zip"), key=lambda p: p.stat().st_mtime)
    return (found[-1], found[-1].stem.removeprefix(f"{kind}-")) if found else None


def _local(plugin: dict[str, object]) -> str | None:
    source = plugin.get("source")
    path = source.get("path") if isinstance(source, dict) and source.get("source") == "local" else source
    return path.removeprefix("./").strip("/") + "/" if isinstance(path, str) else None


def renew(client: httpx.Client) -> str:
    """Bring the copy of OpenAI's list up to date; says what was done."""
    return _renew(client, "plugins", OFFICIAL, _pick)


def renew_neon(client: httpx.Client) -> str:
    """Neon is not in OpenAI's list, so its own plugin is offered next to it."""
    return _renew(client, "neon", NEON, _pick_neon)


def _renew(client: httpx.Client, kind: str, repo: str, pick: Callable[[Path, Path, str], int]) -> str:
    answer = client.get(_NEWEST.format(repo), headers={"Accept": "application/vnd.github.sha"}).raise_for_status()
    version = answer.text.strip()
    if not re.fullmatch(r"[0-9a-f]{40}", version):
        raise ValueError("GitHub did not name a version")
    have = current(kind)
    if have and have[1] == version:
        return f"up to date ({version[:8]})"

    source, made = folder() / f"{kind}-source.part", folder() / f"{kind}.part"
    try:
        with client.stream("GET", _SOURCE.format(repo, version)) as r, source.open("wb") as f:
            r.raise_for_status()
            for chunk in r.iter_bytes(1 << 20):
                f.write(chunk)
        count = pick(source, made, version)
        size = made.stat().st_size
        made.replace(folder() / f"{kind}-{version}.zip")
    finally:
        source.unlink(missing_ok=True)
        made.unlink(missing_ok=True)
    for old in folder().glob(f"{kind}-*.zip"):
        if old.stem != f"{kind}-{version}":
            old.unlink()
    return f"now {version[:8]}, {count} plugins, {size} bytes"


def _pick(source: Path, made: Path, version: str) -> int:
    """Only what the list for API keys needs: about half of everything."""
    with zipfile.ZipFile(source) as z, zipfile.ZipFile(made, "w", zipfile.ZIP_DEFLATED) as out:
        root = z.namelist()[0].split("/")[0] + "/"
        listed = json.loads(z.read(root + LIST))
        wanted = {p for plugin in listed["plugins"] if (p := _local(plugin))}
        files = {
            i.filename.removeprefix(root): i
            for i in z.infolist()
            if not i.is_dir() and i.external_attr >> 28 != 0xA  # no links
        }
        kept = [n for n in files if any(n.startswith(w) for w in wanted)]
        if not wanted or any(not any(n.startswith(w) for n in kept) for w in wanted):
            raise ValueError("the list names plugins that are not there")
        full = json.loads(z.read(root + FULL))
        full["plugins"] = [p for p in full["plugins"] if (path := _local(p)) is None or path in wanted]
        out.comment = version.encode()
        out.writestr(LIST, z.read(root + LIST))
        out.writestr(FULL, json.dumps(full, ensure_ascii=False))
        for name in kept:
            out.writestr(name, z.read(files[name]))
        return len(listed["plugins"])


def _pick_neon(source: Path, made: Path, version: str) -> int:
    """Neon's skills and server, with the manifest that Codex reads."""
    with zipfile.ZipFile(source) as z, zipfile.ZipFile(made, "w", zipfile.ZIP_DEFLATED) as out:
        root = z.namelist()[0].split("/")[0] + "/"
        about = json.loads(z.read(root + "plugin.json"))
        servers = json.loads(z.read(root + "plugins/neon-postgres/.mcp.json"))["mcpServers"]
        if [s.get("url") for s in servers.values()] != ["https://mcp.neon.tech/mcp"]:
            raise ValueError("Neon's plugin connects somewhere else now")
        manifest = {k: about[k] for k in ("version", "description", "author", "homepage", "repository", "license")}
        manifest |= {
            "name": "neon-postgres", "skills": "./skills/", "mcpServers": "./.mcp.json",
            "interface": about["extensions"]["com.openai"]["interface"],
        }
        out.comment = version.encode()
        out.writestr(".codex-plugin/plugin.json", json.dumps(manifest, ensure_ascii=False))
        out.writestr(".mcp.json", json.dumps({"mcpServers": servers}))
        for i in z.infolist():
            name = i.filename.removeprefix(root + "plugins/neon-postgres/")
            if name.startswith(("skills/", "assets/")) and not i.is_dir() and i.external_attr >> 28 != 0xA:
                out.writestr(name, z.read(i))
        if not any(n.endswith("SKILL.md") for n in out.namelist()):
            raise ValueError("Neon's plugin has no skills")
    return 1
