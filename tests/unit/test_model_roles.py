"""058 US2: roles and the effective install default."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from ai_api.services import model_roles as mr


def _m(slug: str = "azure/a", role: str | None = None, default: bool = False, status: str = "active",
       caps: list[str] | None = None) -> Any:
    return SimpleNamespace(slug=slug, provider="azure", role=role, is_install_default=default,
                           status=status, capabilities=caps or ["chat"], display_name=slug)


def test_unclassified_counts_as_advanced() -> None:
    assert mr.effective_role(_m()) == "advanced"
    assert mr.effective_role(_m(role="everyday")) == "everyday"


@pytest.mark.parametrize(("kw", "expected"), [
    ({"role": "everyday", "default": True}, True),
    ({"role": "everyday", "default": False}, False),
    ({"role": "advanced", "default": True}, False),
    ({"role": "everyday", "default": True, "status": "deprecated"}, False),
    ({"role": "everyday", "default": True, "caps": ["responses:blocked", "responses:manual"]}, False),
])
def test_effective_install_default(kw: dict[str, Any], expected: bool) -> None:
    m = _m(**kw)
    assert (mr.install_default([m]) is m) is expected


def test_pick_for_install_prefers_default_then_everyday() -> None:
    adv, day, dflt = _m("azure/x"), _m("azure/b", "everyday"), _m("azure/c", "everyday", True)
    assert mr.pick_for_install([adv, day, dflt]) is dflt
    assert mr.pick_for_install([adv, day]) is day
    assert mr.pick_for_install([adv]) is None
