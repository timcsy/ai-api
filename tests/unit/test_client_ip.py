"""Lockouts count per caller, so the caller must not be one of our own proxies."""
from __future__ import annotations

import pytest
from starlette.requests import Request

from ai_api.api.auth import client_ip


@pytest.mark.parametrize(("forwarded", "expected"), [
    (None, "10.42.0.9"),
    ("10.42.0.1, 10.42.0.7", "10.42.0.9"),  # the cluster hid the caller
    ("8.8.8.8, 10.42.0.7", "8.8.8.8"),
    ("1.1.1.1, 8.8.8.8, 10.42.0.7", "8.8.8.8"),  # 1.1.1.1 is only the caller's claim
    ("1.1.1.1, nonsense, 10.42.0.7", "10.42.0.9"),
    ("2001:4860:4860::8888", "2001:4860:4860::8888"),
])
def test_client_ip(forwarded: str | None, expected: str) -> None:
    headers = [(b"x-forwarded-for", forwarded.encode())] if forwarded else []
    assert client_ip(Request({"type": "http", "headers": headers, "client": ("10.42.0.9", 1)})) == expected
