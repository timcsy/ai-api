"""Every address the pages call exists. Removing an endpoint must remove its callers too
(spec 065 left one page asking for a list that was gone)."""
from __future__ import annotations

import re
from pathlib import Path

from httpx import AsyncClient

PAGES = Path(__file__).parents[2] / "frontend" / "src"
CALL = re.compile(r"""\bapi(?:<[^()]*>)?\(\s*([`"])(/[^`"]*)\1""")


def _parts(url: str) -> list[str]:
    url = re.sub(r"\$\{[^}]*\}", "{}", url)
    url = re.sub(r"\$\{.*", "", url).split("?")[0]  # a nested template ends the match early
    # A query built elsewhere is glued to the last part: /admin/usage${query}
    return ["{}" if p == "{}" else p.replace("{}", "") for p in url.strip("/").split("/")]


def _same(called: list[str], real: list[str]) -> bool:
    slashes = next((p for p in ("{slug}", "{key}") if p in real), None)  # may contain slashes
    if slashes:
        i = real.index(slashes)
        tail = real[i + 1 :]
        return called[:i] == real[:i] and len(called) > i and (not tail or called[-len(tail) :] == tail)
    return len(called) == len(real) and all(c == r or c == "{}" or r[0] == "{" for c, r in zip(called, real, strict=True))


def test_every_called_address_exists(app_client: AsyncClient) -> None:
    app = app_client._transport.app  # type: ignore[attr-defined]
    real = [p.strip("/").split("/") for p in app.openapi()["paths"]]
    calls = {
        (f.name, m[2])
        for f in PAGES.rglob("*.ts*")
        if "__tests__" not in f.parts
        for m in CALL.finditer(f.read_text())
    }
    assert len(calls) > 80  # the pattern still finds them
    assert not sorted(c for c in calls if not any(_same(_parts(c[1]), r) for r in real))
