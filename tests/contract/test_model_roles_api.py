"""058 US2: admin sets roles / install default; members see roles of visible models."""
from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from ai_api.db import get_sessionmaker
from ai_api.models import AuthAuditLog, ModelCatalog
from tests.contract.test_me_usage import _login


async def _model(c: AsyncClient, h: dict[str, str], slug: str, price: tuple[str, str, str] | None = None, **kw: Any) -> None:
    body: dict[str, Any] = {"slug": slug, "provider": "azure", "display_name": slug.split("/")[1], **kw}
    if price:
        body["suggested_price"] = dict(zip(("input_per_1k", "cached_input_per_1k", "output_per_1k"), price, strict=True))
    r = await c.post("/admin/catalog/models", headers=h, json=body)
    assert r.status_code == 201, r.text


async def _role(c: AsyncClient, h: dict[str, str], slug: str, role: str | None, default: bool = False) -> Any:
    return await c.patch(f"/admin/catalog/models/{slug}/role", headers=h, json={"role": role, "install_default": default})


@pytest.fixture
async def catalog(app_client: AsyncClient, admin_headers: dict[str, str]) -> AsyncClient:
    r = await app_client.post("/admin/providers", headers=admin_headers, json={
        "provider": "azure", "label": "t", "api_key": "k-test-123456", "base_url": "https://x.openai.azure.com"})
    assert r.status_code == 201, r.text
    await _model(app_client, admin_headers, "azure/day", ("0.0001", "0.00001", "0.0005"))
    await _model(app_client, admin_headers, "azure/pro", ("0.001", "0.0001", "0.005"))
    await _model(app_client, admin_headers, "azure/page")
    return app_client


async def test_not_configured_by_default(catalog: AsyncClient, admin_headers: dict[str, str]) -> None:
    await _login(catalog, admin_headers, "a@x.com")
    b = (await catalog.get("/catalog/model-roles")).json()
    assert b["configured"] is False
    assert b["install_default"] is None
    assert b["models"]["azure/day"] == {"role": "advanced", "cost_multiple": None}


async def test_configured_roles_and_multiples(catalog: AsyncClient, admin_headers: dict[str, str]) -> None:
    r = await _role(catalog, admin_headers, "azure/day", "everyday", True)
    assert r.json() == {"slug": "azure/day", "role": "everyday", "is_install_default": True}
    await _login(catalog, admin_headers, "a@x.com")
    b = (await catalog.get("/catalog/model-roles")).json()
    assert b["configured"] is True
    assert b["install_default"] == "azure/day"
    assert b["models"] == {
        "azure/day": {"role": "everyday", "cost_multiple": 1.0},
        "azure/pro": {"role": "advanced", "cost_multiple": 10.0},
        "azure/page": {"role": "advanced", "cost_multiple": None},
    }


async def test_only_one_default(catalog: AsyncClient, admin_headers: dict[str, str]) -> None:
    await _role(catalog, admin_headers, "azure/day", "everyday", True)
    await _role(catalog, admin_headers, "azure/pro", "everyday", True)
    rows = {m["slug"]: m for m in (await catalog.get("/admin/catalog/models", headers=admin_headers)).json()}
    assert [s for s, m in rows.items() if m["is_install_default"]] == ["azure/pro"]
    assert rows["azure/day"]["role"] == "everyday"
    # leaving the everyday role drops the default as well
    r = await _role(catalog, admin_headers, "azure/pro", "advanced")
    assert r.json()["is_install_default"] is False


async def test_default_rejections(catalog: AsyncClient, admin_headers: dict[str, str]) -> None:
    r = await _role(catalog, admin_headers, "azure/pro", "advanced", True)
    assert (r.status_code, r.json()["detail"]["error"]["code"]) == (409, "default_requires_everyday")
    await catalog.patch("/admin/catalog/models/azure/pro", headers=admin_headers, json={"status": "deprecated"})
    r = await _role(catalog, admin_headers, "azure/pro", "everyday", True)
    assert (r.status_code, r.json()["detail"]["error"]["code"]) == (409, "default_requires_active")
    await catalog.post("/admin/catalog/models/azure/day/responses-support", headers=admin_headers, json={"available": False})
    r = await _role(catalog, admin_headers, "azure/day", "everyday", True)
    assert (r.status_code, r.json()["detail"]["error"]["code"]) == (409, "default_not_codex_compatible")
    assert (await _role(catalog, admin_headers, "azure/none", "everyday")).status_code == 404
    assert (await _role(catalog, admin_headers, "azure/day", "cheap")).status_code == 422


async def test_deprecating_the_default_stops_it(catalog: AsyncClient, admin_headers: dict[str, str]) -> None:
    await _role(catalog, admin_headers, "azure/day", "everyday", True)
    await catalog.patch("/admin/catalog/models/azure/day", headers=admin_headers, json={"status": "deprecated"})
    await _login(catalog, admin_headers, "a@x.com")
    b = (await catalog.get("/catalog/model-roles")).json()
    assert (b["configured"], b["install_default"]) == (False, None)


async def test_hidden_models_stay_hidden(catalog: AsyncClient, admin_headers: dict[str, str]) -> None:
    await catalog.patch("/admin/catalog/models/azure/pro/access", headers=admin_headers, json={"default_access": "restricted"})
    await _login(catalog, admin_headers, "a@x.com")
    r = await catalog.get("/catalog/model-roles")
    assert "azure/pro" not in r.text


async def test_auth_and_audit(catalog: AsyncClient, admin_headers: dict[str, str]) -> None:
    catalog.cookies.clear()
    assert (await catalog.get("/catalog/model-roles")).status_code == 401
    assert (await catalog.patch("/admin/catalog/models/azure/day/role", json={"role": "everyday"})).status_code == 401
    await _role(catalog, admin_headers, "azure/day", "everyday", True)
    async with get_sessionmaker()() as s:
        logs = (await s.execute(select(AuthAuditLog).where(AuthAuditLog.target_id == "azure/day"))).scalars().all()
        assert any((x.details or {}).get("role") == "everyday" for x in logs)
        assert (await s.get(ModelCatalog, "azure/day")).is_install_default is True
