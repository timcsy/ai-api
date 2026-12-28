import re
import sys

sys.setrecursionlimit(200000)
ERR = {"#DIV/0!", "#VALUE!", "#REF!", "#CYCLE!", "#NAME?", "#ERROR!"}
TOK = re.compile(r'\s*(?:(\d+\.?\d*|\.\d+)|"([^"]*)"|(\$?[A-Za-z]{1,2}\$?\d+)(?![A-Za-z0-9(])|([A-Za-z]+)|(<>|<=|>=|[-+*/^&=<>(),:]))')
FN = {"SUM", "AVERAGE", "COUNT", "MIN", "MAX", "IF", "ROUND"}


class Bad(Exception):
    pass


def cn(c):
    n = 0
    for x in c.upper():
        n = n * 26 + ord(x) - 64
    return n


def key(c):
    m = re.fullmatch(r"([A-Za-z]{1,2})(\d+)", c)
    return (int(m[2]), cn(m[1]))


def ref(t):
    m = re.fullmatch(r"(\$?)([A-Za-z]+)(\$?)(\d+)", t)
    return ("ref", int(m[4]), cn(m[2]), bool(m[3]), bool(m[1]))


def parse(s):
    toks, i = [], 0
    s = s.rstrip()
    while i < len(s):
        m = TOK.match(s, i)
        if not m:
            raise Bad
        i = m.end()
        k = m.lastindex
        toks.append((k, m[k]))
    p = [0]

    def peek():
        return toks[p[0]] if p[0] < len(toks) else (0, None)

    def eat(v=None):
        t = peek()
        if t[0] == 0 or (v and t != (5, v)):
            raise Bad
        p[0] += 1
        return t

    def binl(sub, ops):
        def f():
            a = sub()
            while peek()[0] == 5 and peek()[1] in ops:
                o = eat()[1]
                a = ("op", o, a, sub())
            return a
        return f

    def atom():
        k, v = eat()
        if k == 1:
            return ("lit", float(v))
        if k == 2:
            return ("lit", v)
        if k == 3:
            r = ref(v)
            if peek() == (5, ":"):
                eat()
                k2, v2 = eat()
                if k2 != 3:
                    raise Bad
                return ("rng", r, ref(v2))
            return r
        if k == 4:
            if peek() != (5, "("):
                if v.upper() in ("TRUE", "FALSE"):
                    return ("lit", v.upper() == "TRUE")
                raise Bad
            eat("(")
            args = []
            if peek() != (5, ")"):
                args.append(cmp_())
                while peek() == (5, ","):
                    eat()
                    args.append(cmp_())
            eat(")")
            return ("fn", v.upper(), args)
        if v == "(":
            a = cmp_()
            eat(")")
            return a
        raise Bad

    def pow_():
        a = atom()
        if peek() == (5, "^"):
            eat()
            return ("op", "^", a, una())
        return a

    def una():
        if peek() in ((5, "-"), (5, "+")):
            o = eat()[1]
            return ("neg" if o == "-" else "pos", una())
        return pow_()

    cmp_ = binl(binl(binl(binl(una, "*/"), "+-"), "&"), ("=", "<>", "<", "<=", ">", ">="))
    a = cmp_()
    if p[0] != len(toks):
        raise Bad
    return a


def walk(a, f):
    if a[0] in ("ref", "rng"):
        return f(a)
    if a[0] == "op":
        return ("op", a[1], walk(a[2], f), walk(a[3], f))
    if a[0] in ("neg", "pos"):
        return (a[0], walk(a[1], f))
    if a[0] == "fn":
        return ("fn", a[1], [walk(x, f) for x in a[2]])
    return a


class E(Exception):
    pass


class Sheet:
    def __init__(self):
        self.c, self.v = {}, {}

    def set(self, cell, raw):
        self.v = {}
        k = key(cell)
        if raw == "":
            self.c.pop(k, None)
        elif raw.startswith("="):
            try:
                self.c[k] = parse(raw[1:])
            except Bad:
                self.c[k] = ("err", "#ERROR!")
        else:
            try:
                self.c[k] = ("lit", float(raw)) if re.fullmatch(r"\s*[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?\s*", raw) else ("lit", raw)
            except ValueError:
                self.c[k] = ("lit", raw)

    def get(self, cell):
        return self.val(key(cell))

    def val(self, k):
        if k in self.v:
            return self.v[k]
        if k not in self.c:
            return None
        self.v[k] = "#CYCLE!"
        try:
            r = self.ev(self.c[k])
            r = 0.0 if r is None else r
        except E as e:
            r = str(e)
        self.v[k] = r
        return r

    def cell(self, a):
        v = self.val((a[1], a[2]))
        if isinstance(v, str) and v in ERR:
            raise E(v)
        return v

    def num(self, v):
        if v is None:
            return 0.0
        if isinstance(v, str):
            raise E("#VALUE!")
        return float(v)

    def txt(self, v):
        if v is None:
            return ""
        if isinstance(v, bool):
            return "TRUE" if v else "FALSE"
        if isinstance(v, float):
            return str(int(v)) if v == int(v) else repr(v)
        return v

    def ev(self, a):
        t = a[0]
        if t == "lit":
            return a[1]
        if t == "err":
            raise E(a[1])
        if t == "ref":
            return self.cell(a)
        if t == "rng":
            raise E("#VALUE!")
        if t in ("neg", "pos"):
            x = self.num(self.ev(a[1]))
            return -x if t == "neg" else x
        if t == "op":
            x, y, o = self.ev(a[2]), self.ev(a[3]), a[1]
            if o == "&":
                return self.txt(x) + self.txt(y)
            if o in "+-*/^":
                x, y = self.num(x), self.num(y)
                if o == "/":
                    if y == 0:
                        raise E("#DIV/0!")
                    return x / y
                return x + y if o == "+" else x - y if o == "-" else x * y if o == "*" else x ** y
            if x is None:
                x = "" if isinstance(y, str) else 0.0
            if y is None:
                y = "" if isinstance(x, str) else 0.0
            if isinstance(x, str) != isinstance(y, str):
                if o in ("=", "<>"):
                    return o == "<>"
                raise E("#VALUE!")
            if isinstance(x, str):
                x, y = x.lower(), y.lower()
            return {"=": x == y, "<>": x != y, "<": x < y, "<=": x <= y, ">": x > y, ">=": x >= y}[o]
        f, args = a[1], a[2]
        if f not in FN:
            raise E("#NAME?")
        if f == "IF":
            if len(args) not in (2, 3):
                raise E("#VALUE!")
            if self.num(self.ev(args[0])) != 0:
                return self.ev(args[1])
            return self.ev(args[2]) if len(args) == 3 else False
        if f == "ROUND":
            if len(args) != 2:
                raise E("#VALUE!")
            from decimal import ROUND_HALF_UP, Decimal
            x, n = self.num(self.ev(args[0])), int(self.num(self.ev(args[1])))
            return float(Decimal(repr(x)).quantize(Decimal(1).scaleb(-n), ROUND_HALF_UP))
        ns = []
        for g in args:
            if g[0] in ("ref", "rng"):
                p, q = (g, g) if g[0] == "ref" else (g[1], g[2])
                for r in range(min(p[1], q[1]), max(p[1], q[1]) + 1):
                    for c in range(min(p[2], q[2]), max(p[2], q[2]) + 1):
                        v = self.val((r, c))
                        if isinstance(v, str) and v in ERR and f != "COUNT":
                            raise E(v)
                        if isinstance(v, float):
                            ns.append(v)
            else:
                ns.append(self.num(self.ev(g)))
        if f == "COUNT":
            return float(len(ns))
        if f == "SUM":
            return float(sum(ns))
        if f == "AVERAGE":
            if not ns:
                raise E("#DIV/0!")
            return sum(ns) / len(ns)
        return (min if f == "MIN" else max)(ns) if ns else 0.0

    def _shift(self, one, two):
        def f(a):
            if a[0] == "ref":
                r = one(a[1])
                return ("err", "#REF!") if r is None else (a[0], r, *a[2:])
            lo, hi = sorted((a[1][1], a[2][1]))
            z = two(lo, hi)
            if z is None:
                return ("err", "#REF!")
            x, y = a[1], a[2]
            if x[1] > y[1]:
                z = (z[1], z[0])
            return ("rng", ("ref", z[0], *x[2:]), ("ref", z[1], *y[2:]))
        return f

    def insert_row(self, n):
        self.v = {}
        up = lambda r: r + 1 if r >= n else r  # noqa: E731
        f = self._shift(up, lambda a, b: (up(a), up(b)))
        self.c = {(up(r), c): walk(a, f) for (r, c), a in self.c.items()}

    def delete_row(self, n):
        self.v = {}
        dn = lambda r: r - 1 if r > n else r  # noqa: E731
        f = self._shift(lambda r: None if r == n else dn(r), lambda a, b: None if a == b == n else (dn(a), b - 1 if b >= n else b))
        self.c = {(dn(r), c): walk(a, f) for (r, c), a in self.c.items() if r != n}

    def copy(self, src, dst):
        self.v = {}
        s, d = key(src), key(dst)
        dr, dc = d[0] - s[0], d[1] - s[1]

        def one(a):
            r, c = a[1] + (0 if a[3] else dr), a[2] + (0 if a[4] else dc)
            return None if r < 1 or c < 1 else ("ref", r, c, a[3], a[4])

        def f(a):
            if a[0] == "ref":
                return one(a) or ("err", "#REF!")
            x, y = one(a[1]), one(a[2])
            return ("rng", x, y) if x and y else ("err", "#REF!")
        if s in self.c:
            self.c[d] = walk(self.c[s], f)
        else:
            self.c.pop(d, None)
