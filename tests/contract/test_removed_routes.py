"""065/066: what nobody used is gone; what looks similar and is in use is not."""
from __future__ import annotations

import pytest
from httpx import AsyncClient


@pytest.mark.parametrize(
    "gone",
    ["/admin/quota-pool", "/admin/source-restrictions", "/admin/self-service-locks", "/me/claimable-models",
     "/admin/anomaly"],
)
def test_gone(app_client: AsyncClient, gone: str) -> None:
    app = app_client._transport.app  # type: ignore[attr-defined]
    assert not [p for p in app.openapi()["paths"] if p.startswith(gone)]


def test_still_there(app_client: AsyncClient) -> None:
    paths = app_client._transport.app.openapi()["paths"]  # type: ignore[attr-defined]
    assert set(paths["/me/allocations"]) == {"get"}  # claiming was the POST
    for kept in ("/admin/whitelist", "/admin/rules", "/admin/allocations/{allocation_id}"):
        assert any(p.startswith(kept) for p in paths), kept
    assert "patch" in paths["/admin/catalog/models/{slug}/self-service"]
