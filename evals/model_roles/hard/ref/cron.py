import calendar
from datetime import datetime, timedelta

MON = {m: i + 1 for i, m in enumerate(["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"])}
DOW = {d: i for i, d in enumerate(["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"])}


def num(s, names):
    if s.upper() in names:
        return names[s.upper()]
    if not (s.isascii() and s.isdigit()):
        raise ValueError(s)
    return int(s)


def field(f, lo, hi, names):
    out = set()
    for part in f.split(","):
        base, _, st = part.partition("/")
        if "/" in part and (not (st.isascii() and st.isdigit()) or int(st) == 0):
            raise ValueError(part)
        step = int(st) if st else 1
        if base == "*":
            a, b = lo, hi
        elif "-" in base:
            x, y = base.split("-", 1)
            a, b = num(x, names), num(y, names)
        else:
            a = num(base, names)
            b = hi if "/" in part else a
        if a < lo or b > hi or a > b:
            raise ValueError(part)
        out |= set(range(a, b + 1, step))
    return out


def next_run(expr, after):
    fs = expr.split()
    if len(fs) != 5:
        raise ValueError(expr)
    mi, ho, mo = field(fs[0], 0, 59, {}), field(fs[1], 0, 23, {}), field(fs[3], 1, 12, MON)
    last = False
    dom = set()
    ps = []
    for p in fs[2].split(","):
        if p.upper() == "L":
            last = True
        else:
            ps.append(p)
    if ps:
        dom = field(",".join(ps), 1, 31, {})
    nth, ps = set(), []
    for p in fs[4].split(","):
        if "#" in p:
            d, k = p.split("#", 1)
            d, k = num(d, DOW), num(k, {})
            if d > 7 or not 1 <= k <= 5:
                raise ValueError(p)
            nth.add((d % 7, k))
        else:
            ps.append(p)
    dow = {d % 7 for d in field(",".join(ps), 0, 7, DOW)} if ps else set()
    sd, sw = fs[2].startswith("*"), fs[4].startswith("*")
    t = after.replace(second=0, microsecond=0) + timedelta(minutes=1)
    day = datetime(t.year, t.month, t.day)
    for _ in range(366 * 41):
        if day.month in mo:
            a = day.day in dom or (last and day.day == calendar.monthrange(day.year, day.month)[1])
            w = day.isoweekday() % 7
            b = w in dow or (w, (day.day - 1) // 7 + 1) in nth
            if (a and b) if (sd or sw) else (a or b):
                for h in sorted(ho):
                    for m in sorted(mi):
                        c = day.replace(hour=h, minute=m)
                        if c >= t:
                            return c
        day += timedelta(days=1)
    return None
