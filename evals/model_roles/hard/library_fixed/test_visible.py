from datetime import date

import pytest
from models import RuleError
from service import Library

MON = date(2026, 3, 2)


def lib():
    x = Library()
    x.add_member("s1", "student")
    x.add_member("s2", "student")
    x.add_member("t1", "teacher")
    for i in range(8):
        x.add_book(f"b{i}", 300)
    return x


def test_borrow_and_return():
    x = lib()
    assert x.borrow("s1", "b0", MON) == date(2026, 3, 16)
    assert x.return_book("b0", date(2026, 3, 16)) == 0


def test_fine():
    x = lib()
    x.borrow("s1", "b0", MON)
    assert x.return_book("b0", date(2026, 3, 18)) == 10


def test_limit():
    x = lib()
    for i in range(5):
        x.borrow("s1", f"b{i}", MON)
    with pytest.raises(RuleError):
        x.borrow("s1", "b5", MON)


def test_hold():
    x = lib()
    x.borrow("s1", "b0", MON)
    assert x.reserve("s2", "b0", MON) == 1
    x.return_book("b0", date(2026, 3, 4))
    with pytest.raises(RuleError):
        x.borrow("t1", "b0", date(2026, 3, 5))
    x.borrow("s2", "b0", date(2026, 3, 5))
