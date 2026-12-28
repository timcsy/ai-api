from datetime import date, timedelta

from calendar_rules import open_days_after, roll_forward
from models import Book, Loan, Member, RuleError

LIMIT = {"student": 5, "teacher": 20}
PERIOD = {"student": 14, "teacher": 60}
FINE_PER_DAY = 5
HOLD_DAYS = 3
MAX_DEBT = 100


class Library:
    def __init__(self, holidays: set[date] | None = None):
        self.holidays = set(holidays or ())
        self.members: dict[str, Member] = {}
        self.books: dict[str, Book] = {}

    def add_member(self, member_id: str, role: str) -> None:
        self.members[member_id] = Member(member_id, role)

    def add_book(self, book_id: str, price: int) -> None:
        self.books[book_id] = Book(book_id, price)

    # --- helpers ---------------------------------------------------------
    def _loans_of(self, member_id: str) -> list[Loan]:
        return [b.loan for b in self.books.values() if b.loan and b.loan.member_id == member_id]

    def _due(self, start: date, role: str) -> date:
        return roll_forward(start + timedelta(days=PERIOD[role]), self.holidays)

    def _fine(self, book: Book, today: date) -> int:
        days = open_days_after(book.loan.due, today, self.holidays)
        return min(days * FINE_PER_DAY, book.price)

    def _expire_holds(self, book: Book, today: date) -> None:
        while book.queue and book.hold_until and today > book.hold_until:
            book.queue.pop(0)
            book.hold_until = book.hold_until + timedelta(days=HOLD_DAYS) if book.queue else None

    # --- operations ------------------------------------------------------
    def borrow(self, member_id: str, book_id: str, today: date) -> date:
        member, book = self.members[member_id], self.books[book_id]
        self._expire_holds(book, today)
        loans = self._loans_of(member_id)
        if book.lost or book.loan:
            raise RuleError("not available")
        if len(loans) >= LIMIT[member.role]:
            raise RuleError("limit reached")
        if any(today > loan.due for loan in loans):
            raise RuleError("has overdue books")
        if member.balance >= MAX_DEBT:
            raise RuleError("unpaid balance")
        if book.queue and book.queue[0] != member_id:
            raise RuleError("on hold for someone else")
        if book.queue:
            book.queue.pop(0)
        book.hold_until = None
        book.loan = Loan(member_id, self._due(today, member.role))
        return book.loan.due

    def renew(self, member_id: str, book_id: str, today: date) -> date:
        book = self.books[book_id]
        loan = book.loan
        if not loan or loan.member_id != member_id:
            raise RuleError("not your loan")
        if loan.renewed or today > loan.due or book.queue:
            raise RuleError("cannot renew")
        loan.due = self._due(loan.due, self.members[member_id].role)
        loan.renewed = True
        return loan.due

    def return_book(self, book_id: str, today: date) -> int:
        book = self.books[book_id]
        if not book.loan:
            raise RuleError("not on loan")
        fine = self._fine(book, today)
        self.members[book.loan.member_id].balance += fine
        book.loan = None
        if book.queue:
            book.hold_until = today + timedelta(days=HOLD_DAYS)
        return fine

    def reserve(self, member_id: str, book_id: str, today: date) -> int:
        book = self.books[book_id]
        self._expire_holds(book, today)
        if book.lost or not (book.loan or book.queue):
            raise RuleError("cannot reserve")
        if member_id in book.queue or (book.loan and book.loan.member_id == member_id):
            raise RuleError("already reserved or borrowed")
        book.queue.append(member_id)
        return len(book.queue)

    def report_lost(self, book_id: str, today: date) -> int:
        book = self.books[book_id]
        if not book.loan:
            raise RuleError("not on loan")
        charge = book.price + self._fine(book, today)
        self.members[book.loan.member_id].balance += charge
        book.loan = None
        book.lost = True
        book.queue.clear()
        book.hold_until = None
        return charge

    def pay(self, member_id: str, amount: int) -> int:
        member = self.members[member_id]
        if amount <= 0 or amount > member.balance:
            raise ValueError("invalid amount")
        member.balance -= amount
        return member.balance
