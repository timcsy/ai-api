"""The plugin list kept for a Codex that cannot get it from GitHub (spec 069)."""
from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from typing import Any

import httpx
import pytest
from httpx import AsyncClient

from ai_api.services import codex_plugins
from tests.contract.test_device_status import _sign_in

GOLDEN = Path(__file__).parents[2] / "clients/windows-setup/testdata/plugins.zip"
V1, V2 = "1" * 40, "2" * 40
URL = "/v1/device/plugins"


def _plugin(name: str, source: Any = None) -> dict[str, Any]:
    return {"name": name, "source": source or {"source": "local", "path": f"./plugins/{name}"}}


class GitHub:
    def __init__(self) -> None:
        self.version, self.downloads = V1, 0
        self.listed = [_plugin("slides"), _plugin("far", {"source": "url", "url": "https://example.com/x.git"})]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.github.com":
            return httpx.Response(200, text=self.version)
        assert str(request.url) == f"https://codeload.github.com/openai/plugins/zip/{self.version}"
        self.downloads += 1
        body = io.BytesIO()
        with zipfile.ZipFile(body, "w") as z:
            for name, text in {
                "": "",
                codex_plugins.LIST: json.dumps({"plugins": self.listed}),
                codex_plugins.FULL: json.dumps({"plugins": [_plugin("slides"), _plugin("slides-two")]}),
                "plugins/slides/.codex-plugin/plugin.json": "{}",
                "plugins/slides-two/.codex-plugin/plugin.json": "{}",
                "README.md": "x",
            }.items():
                z.writestr(f"openai-plugins/{name}", text)
        return httpx.Response(200, content=body.getvalue())


@pytest.fixture
def place(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("CODEX_PACKAGE_DIR", str(tmp_path))
    return tmp_path


def renew(github: GitHub) -> str:
    with httpx.Client(transport=httpx.MockTransport(github)) as client:
        return codex_plugins.renew(client)


def _content(path: Path) -> tuple[bytes, dict[str, bytes]]:
    with zipfile.ZipFile(path) as z:
        return z.comment, {n: z.read(n) for n in z.namelist()}


def test_makes_what_the_helper_reads(place: Path) -> None:
    renew(GitHub())
    made = codex_plugins.current()
    assert made is not None and made[1] == V1
    assert _content(made[0]) == _content(GOLDEN)


def test_keeps_only_the_newest(place: Path) -> None:
    github = GitHub()
    renew(github)
    renew(github)
    assert github.downloads == 1
    github.version = V2
    renew(github)
    assert [p.name for p in place.iterdir()] == [f"plugins-{V2}.zip"]


def test_a_bad_download_leaves_the_old_one(place: Path) -> None:
    github = GitHub()
    renew(github)
    github.version, github.listed = V2, [_plugin("missing")]
    with pytest.raises(ValueError, match="not there"):
        renew(github)
    assert [p.name for p in place.iterdir()] == [f"plugins-{V1}.zip"]


async def test_only_for_signed_in_computers(
    app_client: AsyncClient, admin_headers: dict[str, str], place: Path
) -> None:
    assert (await app_client.get(URL)).status_code == 401
    key = await _sign_in(app_client, admin_headers)
    assert (await app_client.get(URL, headers=key)).status_code == 404
    renew(GitHub())
    r = await app_client.get(URL, headers=key)
    assert r.status_code == 200 and zipfile.is_zipfile(io.BytesIO(r.content))
    assert (await app_client.get(URL, headers=key, params={"have": V1})).status_code == 204
