"""One download for many computers: a zip with the Codex helper and OpenAI's own
package, unchanged (specs/069-codex-install).

Kept on a small disk and renewed by a scheduled job; only the newest one stays.
The helper has Windows check OpenAI's signature before it installs anything, so
this only makes sure that the file is whole and the right one.
"""
from __future__ import annotations

import hashlib
import json
import os
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path
from xml.etree import ElementTree

import httpx

OFFICIAL = "https://persistent.oaistatic.com/codex-app-prod/"
HELPER, PACKAGE = "codex-helper.exe", "ChatGPT-x64.msix"  # the helper finds any .msix next to it
NAME, PUBLISHER = "OpenAI.Codex", "CN=50BDFD77-8903-4850-9FFE-6E8522F64D5B"
_ABOUT = "codex.json"


@dataclass(frozen=True)
class Installer:
    file: str
    version: str  # of Codex
    size: int
    sha256: str
    program: str  # hash of the helper in it


def folder() -> Path:
    return Path(os.environ.get("CODEX_PACKAGE_DIR", "/codex"))


def current() -> Installer | None:
    try:
        found = Installer(**json.loads((folder() / _ABOUT).read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return None
    return found if found.file.endswith(".zip") and (folder() / found.file).is_file() else None


def _version(package: Path) -> str:
    with zipfile.ZipFile(package) as z, z.open("AppxManifest.xml") as f:
        identity = ElementTree.parse(f).getroot().find("{*}Identity")  # noqa: S314 -- from OpenAI, over TLS
    if identity is None or (identity.get("Name"), identity.get("Publisher"), identity.get("ProcessorArchitecture")) != (
        NAME, PUBLISHER, "x64",
    ):
        raise ValueError("not OpenAI's Codex for x64")
    return identity.get("Version", "")


def renew(program: Path, client: httpx.Client) -> str:
    """Bring the installer up to date; says what was done."""
    place, helper = folder(), program.read_bytes()
    helper_hash = hashlib.sha256(helper).hexdigest()
    answer = client.get(OFFICIAL + "windows-store-update.json").raise_for_status().json()
    latest = str(answer["buildVersion"])
    have = current()
    if have and have.version == latest and have.program == helper_hash:
        return f"up to date ({latest})"

    for left in place.glob("*.part"):  # an earlier try was cut off
        left.unlink()
    package = place / "package.part"
    with client.stream("GET", OFFICIAL + PACKAGE) as r, package.open("wb") as f:
        r.raise_for_status()
        for chunk in r.iter_bytes(1 << 20):
            f.write(chunk)
        size = f.tell()
        if size != int(r.headers["content-length"]):
            raise ValueError("the download was cut off")
    version = _version(package)
    if have and have.version == version and have.program == helper_hash:
        package.unlink()
        return f"announced {latest}, but the download is still {version}"

    whole = place / "whole.part"
    with zipfile.ZipFile(whole, "w", zipfile.ZIP_STORED) as z:  # both are compressed already
        z.writestr(zipfile.ZipInfo(HELPER), helper)
        z.write(package, PACKAGE)
    with whole.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    total = whole.stat().st_size
    made = Installer(f"codex-{version}-{helper_hash[:8]}.zip", version, total, digest, helper_hash)
    whole.replace(place / made.file)
    about = place / "about.part"
    about.write_text(json.dumps(asdict(made)), encoding="utf-8")
    about.replace(place / _ABOUT)
    # Whoever is still downloading an old one keeps it until they are done.
    for old in [package, *place.glob("codex-*.exe"), *place.glob("codex-*.zip")]:
        if old.name != made.file:
            old.unlink(missing_ok=True)
    return f"now {version}, {total} bytes"
