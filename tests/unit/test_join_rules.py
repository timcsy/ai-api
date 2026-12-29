"""063: what a join rule matches."""
from __future__ import annotations

import time
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from ai_api.models import MemberProvider
from ai_api.services.join_rules import Conditions, matches


def person(login: str, google: bool = True) -> SimpleNamespace:
    p = MemberProvider.google_oidc if google else MemberProvider.local_password
    return SimpleNamespace(email=login, provider=p)


@pytest.mark.parametrize(
    ("conditions", "login", "google", "expected"),
    [
        ({"everyone": True}, "a", False, True),
        ({"signin": "google"}, "a@x.edu", True, True),
        ({"signin": "google"}, "a@x.edu", False, False),
        ({"signin": "password"}, "a", False, True),
        ({"email_domain": "x.edu"}, "a@x.edu", True, True),
        ({"email_domain": "x.edu"}, "a@sub.x.edu", True, False),
        ({"email_suffix": "x.edu"}, "a@sub.x.edu", True, True),
        # A name typed by an admin or a guest that merely looks like an email.
        ({"email_domain": "x.edu"}, "a@x.edu", False, False),
        ({"name_starts": "s"}, "s123@x.edu", True, True),
        ({"name_starts": "s"}, "ts1@x.edu", True, False),
        ({"name_ends": "9"}, "s9@x.edu", True, True),
        ({"name_contains": "x.edu"}, "s9@x.edu", True, False),
        ({"name_pattern": r"^(?:s\d+)$"}, "s123@x.edu", True, True),
        ({"name_pattern": r"^(?:s\d+)$"}, "s123a@x.edu", True, False),
        ({"login_pattern": r"^(?:s\d+@x\.edu)$"}, "s1@x.edu", True, True),
        ({"email_domain": "x.edu", "name_starts": "s"}, "s1@x.edu", True, True),
        ({"email_domain": "x.edu", "name_starts": "s"}, "t1@x.edu", True, False),
        ({"something_new": "x"}, "a", True, False),
        ({}, "a", True, False),
    ],
)
def test_matches(conditions: dict, login: str, google: bool, expected: bool) -> None:
    assert matches(conditions, person(login, google)) is expected


@pytest.mark.parametrize(
    "bad",
    [{}, {"everyone": True, "signin": "google"}, {"name_starts": " "}, {"name_pattern": "(a+)+"},
     {"signin": "sso"}, {"other": 1}],
)
def test_invalid_conditions_are_refused(bad: dict) -> None:
    with pytest.raises(ValidationError):
        Conditions(**bad)


def test_input_is_normalised() -> None:
    c = Conditions(email_domain=" @X.EDU ", name_starts="S")
    assert (c.email_domain, c.name_starts) == ("x.edu", "s")


def test_the_slowest_allowed_pattern_is_quick() -> None:
    slow = Conditions(login_pattern="a*a*a*b").model_dump(exclude_none=True)
    start = time.perf_counter()
    assert not matches(slow, person("a" * 320, google=False))
    assert time.perf_counter() - start < 0.2
