from dataclasses import dataclass, field
from datetime import date


class RuleError(Exception):
    pass


@dataclass
class Member:
    id: str
    role: str  # "student" | "teacher"
    balance: int = 0


@dataclass
class Loan:
    member_id: str
    due: date
    renewed: bool = False


@dataclass
class Book:
    id: str
    price: int
    loan: Loan | None = None
    lost: bool = False
    queue: list[str] = field(default_factory=list)
    hold_until: date | None = None
