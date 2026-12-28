from datetime import date, timedelta


def is_closed(day: date, holidays: set[date]) -> bool:
    return day.isoweekday() == 7 or day in holidays


def roll_forward(day: date, holidays: set[date]) -> date:
    while is_closed(day, holidays):
        day += timedelta(days=1)
    return day


def open_days_after(start: date, end: date, holidays: set[date]) -> int:
    """Open days in (start, end]."""
    n = 0
    day = start + timedelta(days=1)
    while day <= end:
        if not is_closed(day, holidays):
            n += 1
        day += timedelta(days=1)
    return n
