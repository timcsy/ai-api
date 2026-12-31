"""The Windows installer with Codex inside (spec 069)."""
from __future__ import annotations

import hashlib
import io
import zipfile
from pathlib import Path

import httpx
import pytest
from httpx import AsyncClient

from ai_api.api import install
from ai_api.config import get_settings
from ai_api.services import codex_package

GOLDEN = Path(__file__).parents[2] / "clients/windows-setup/testdata"


class Official:
    """OpenAI's download place."""

    def __init__(self) -> None:
        self.latest, self.msix, self.short, self.downloads = "26.2.0.0", (GOLDEN / "codex.msix").read_bytes(), 0, 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        name = request.url.path.rsplit("/", 1)[1]
        if name == "windows-store-update.json":
            return httpx.Response(200, json={"buildVersion": self.latest})
        if name == "ChatGPT-License.xml":
            return httpx.Response(200, content=b"<License/>")
        assert name == "ChatGPT-x64.msix"
        self.downloads += 1
        body = self.msix[: len(self.msix) - self.short]
        return httpx.Response(200, headers={"content-length": str(len(self.msix))}, stream=httpx.ByteStream(body))


@pytest.fixture
def place(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    setup, codex = tmp_path / "setup", tmp_path / "codex"
    setup.mkdir()
    codex.mkdir()
    (setup / "codex-setup.exe").write_bytes(b"MZ helper")
    (setup / "platform.txt").write_text(get_settings().base_url)
    (setup / "version.txt").write_text("4")
    monkeypatch.setattr(install, "_SETUP_DIR", setup)
    monkeypatch.setenv("CODEX_PACKAGE_DIR", str(codex))
    return codex


def renew(official: Official) -> str:
    program = install.setup_program()
    assert program is not None
    with httpx.Client(transport=httpx.MockTransport(official)) as client:
        return codex_package.renew(program, client)


def kept(place: Path) -> list[str]:
    return sorted(p.name.split("-")[1] for p in place.iterdir() if p.suffix == ".zip")


def inside(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert z.testzip() is None
        return {n: z.read(n) for n in z.namelist()}


BOTH = {"codex-helper.exe": b"MZ helper", "ChatGPT-x64.msix": (GOLDEN / "codex.msix").read_bytes()}


def test_holds_the_helper_and_openais_own_package(place: Path) -> None:
    (place / "codex-26.1.0.0-old.exe").write_bytes(b"from before")  # one program with everything in it
    renew(Official())
    made = codex_package.current()
    assert made is not None and made.version == "26.2.0.0"
    data = (place / made.file).read_bytes()
    assert inside(data) == BOTH
    assert (made.size, made.sha256) == (len(data), hashlib.sha256(data).hexdigest())
    assert not list(place.glob("*.exe"))
    assert not list(place.glob("*.part"))


def test_downloads_only_what_is_new_and_keeps_only_the_newest(place: Path) -> None:
    official = Official()
    renew(official)
    renew(official)
    assert official.downloads == 1
    # A new helper goes into the file as well.
    (install._SETUP_DIR / "codex-setup.exe").write_bytes(b"MZ newer helper")
    renew(official)
    assert official.downloads == 2 and kept(place) == ["26.2.0.0"]
    # Announced before the file itself is there: keep what we have.
    official.latest = "26.3.0.0"
    assert "still" in renew(official)


@pytest.mark.parametrize("what", ["cut off", "another app"])
def test_a_bad_download_leaves_the_old_one(place: Path, what: str) -> None:
    official = Official()
    renew(official)
    official.latest = "26.3.0.0"
    if what == "cut off":
        official.short = 5
    else:
        official.msix = b"not a package"
    with pytest.raises(Exception):  # noqa: B017 -- whatever it is, the job fails and says so
        renew(official)
    assert kept(place) == ["26.2.0.0"]
    official.latest, official.short, official.msix = "26.2.0.0", 0, (GOLDEN / "codex.msix").read_bytes()
    assert "up to date" in renew(official)


async def test_only_for_people_who_are_signed_in(
    app_client: AsyncClient, admin_headers: dict[str, str], place: Path
) -> None:
    info = (await app_client.get("/install/windows")).json()
    assert info["full"] is None
    assert info["codex"] == "https://persistent.oaistatic.com/codex-app-prod/ChatGPT-x64.msix"
    renew(Official())
    full = (await app_client.get("/install/windows")).json()["full"]
    assert full["codex"] == "26.2.0.0"
    assert (await app_client.get(full["url"])).status_code == 401
    await app_client.post(
        "/admin/members", headers=admin_headers,
        json={"email": "a@x.com", "provider": "local_password", "initial_password": "VerySafePass123", "send_invitation": False},
    )
    await app_client.post("/auth/local/login", json={"email": "a@x.com", "password": "VerySafePass123"})
    r = await app_client.get(full["url"])
    assert inside(r.content) == BOTH
    assert r.headers["content-disposition"] == 'attachment; filename="codex-windows.zip"'
    assert len(r.content) == full["size"]
    part = await app_client.get(full["url"], headers={"Range": "bytes=2-7"})
    assert (part.status_code, part.content) == (206, r.content[2:8])
