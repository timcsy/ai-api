"""Hidden checks. Runs in the task container after the model finished: check.py <task> → JSON."""
import contextlib
import json
import re
import signal
import sys
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, "/work")
task = sys.argv[1]
results = {}


def case(name, fn, sec=5):
    def boom(*_):
        raise TimeoutError
    signal.signal(signal.SIGALRM, boom)
    signal.alarm(sec)
    try:
        results[name] = bool(fn())
    except BaseException:
        results[name] = False
    finally:
        signal.alarm(0)


def raises(E, fn):
    try:
        fn()
    except E:
        return True
    return False


if task == "regex":
    import mini_re
    P = [("a*b", "aaab"), ("(a|ab)(c|bcd)(d*)", "abcd"), ("(a*)*", "aaa"), ("(a*)+", "b"), ("(a|b)*?c", "abac"), (r"(\w+) \1", "say hey hey you"), (r"(a)?b\1", "b"), (r"(?:(a)|b)*\1", "abab"),
         ("[^a-c]+", "abcxyz"), ("[]a]+", "x]a]"), (r"[\d\-x]+", "a1-x9"), ("[a-]+", "b-a-"), ("a{2,3}", "aaaa"), ("a{2,3}?", "aaaa"), ("a{,2}", "aaa"), ("a{2}", "a"), ("a{x}", "a{x}"), ("x{,}", "xxx"),
         (r"\bfoo\b", "a foo b"), (r"\Boo", "foo"), ("^a|b$", "cb"), ("a$", "a\n"), ("a.c", "a\nc"), ("(?=ab)a", "ab"), ("(?!ab)a", "ab aa"), (r"(?<=\d)x", "ax1x"), ("(?<!a)b", "abcb"),
         ("(?=(a+))a*b\\1", "baaabac"), ("(?P<q>['\"]).*?(?P=q)", "say \"it's\" ok"), ("a|ab|abc", "abc"), ("(?:a|ab|abc)$", "abc"), ("", "abc"), ("|a", "a"), ("(|a)+", "aaa"), ("(a+|b+)*c", "aabbaac"),
         (r"\.\*\\", r"x.*\ "), (r"[\]\\]+", "a]\\"), (r"\s+\S", "a \t\nb"), ("(a(b)?)+", "abaab"), (r"(a(b)?)+\2", "ababab"), (r"(?:x*){2,}y", "xxy"), ("(ab){2}", "ababab"), ("(ab)??c", "abc"),
         (r"\w+@\w+\.(?:com|tw)", "to me@ab.tw."), (r"(\d{1,3})(?=(?:\d{3})+$)", "1234567"), (r"[^\W\d_]+", "12_ab3"), ("中.+?學", "在中山大學大學"), (r"\d", "٣"), ("(?!)", "a"), ("(?:)*b", "ab"), ("^^a", "a"),
         (r"((a)|b)+\2", "aba"), ("(?=(\\w))\\1\\1", "abbc"), ("a++"[:2] + "?b", "aab"), ("[a-c-e]+", "a-e"), ("$", "ab\n"), ("(?<=^a)b", "ab"), (r"(?<=(a))b\1", "aba")]
    for i, (p, t) in enumerate(P):
        case(f"search {i} {p!r}", lambda p=p, t=t: mini_re.search(p, t) == ((m := re.search(p, t)) and m.span()))
        case(f"full {i} {p!r}", lambda p=p, t=t: bool(mini_re.fullmatch(p, t)) == bool(re.fullmatch(p, t)))
    for p, t in (("a*b", "a" * 10000 + "b"), ("(ab)*c", "ab" * 5000 + "c"), ("(?:a|b)*?c", "ab" * 5000 + "c"), ("[a-z]+$", "a" * 10000)):
        case(f"long {p}", lambda p=p, t=t: mini_re.fullmatch(p, t) is not False and bool(mini_re.fullmatch(p, t)), 10)
    case("no re", lambda: not re.search(r"^\s*(import|from)\s+(re|sre\w*|regex|_sre)\b|__import__|importlib", Path("/work/mini_re.py").read_text(), re.M))
elif task == "cron":
    import cron
    sys.path.insert(0, "/hidden")
    import importlib.util
    sp = importlib.util.spec_from_file_location("ref_cron", "/hidden/ref/cron.py")
    ref = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(ref)
    T = [datetime(2026, 1, 31, 23, 59, 30), datetime(2027, 2, 28, 12, 0), datetime(2028, 2, 28, 9, 30, 15), datetime(2026, 12, 31, 23, 59)]
    for e in ["* * * * *", "0 0 * * *", "*/15 9-17 * * MON-FRI", "0 0 1,15 * *", "0 0 13 * 5", "0 0 */2 * 1", "0 0 13 * */2", "0 0 L * *", "0 12 L 2 *", "0 0 L,15 * MON", "0 9 * * MON#1", "30 8 * * 5#5", "0 0 * * 7",
              "0 0 * * 5-7", "0 0 29 2 *", "0 0 30 2 *", "0 0 31 4,6,9,11 *", "5/20 * * * *", "10-40/15 3 * * *", "0 0 1 jan,Jul *", "59 23 31 12 *", "0 0 1 1 sun", "0 0 29 2 *", "0 9 * * tue#2,fri", "0 9 1 * TUE#2", "0 0 */5 2 *", "0 0 31 * 7",
              "0 0 1/10 * *", "0 0 * 2 0#5", "0 0 * * 0#5", "0,30 0 * * 0,6"]:
        case(f"next {e}", lambda e=e: all(cron.next_run(e, t) == ref.next_run(e, t) for t in T), 12)
    for e in ["", "* * * *", "60 * * * *", "* 24 * * *", "* * 0 * *", "* * * 13 *", "* * * * 8", "5-1 * * * *", "*/0 * * * *", "a * * * *", "* * * * MON#6", "1,,2 * * * *", "* * * * * *", "-1 * * * *", "1- * * * *", "*/ * * * *", "* * * FOO *", "* * 32 * *", "L * * * *"]:
        case(f"invalid {e!r}", lambda e=e: raises(ValueError, lambda: cron.next_run(e, T[0])))
elif task == "sheet":
    import importlib.util

    import sheet
    sp = importlib.util.spec_from_file_location("ref_sheet", "/hidden/ref/sheet.py")
    ref = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(ref)

    def same(ops, gets):
        a, b = sheet.Sheet(), ref.Sheet()
        for o in ops:
            for s in (a, b):
                getattr(s, o[0])(*o[1:]) if not isinstance(o[0], tuple) else [s.set(*x) for x in o]
        for g in gets.split():
            x, y = a.get(g), b.get(g)
            if isinstance(y, float):
                if isinstance(x, bool) or not isinstance(x, (int, float)) or abs(x - y) > 1e-9:
                    return False
            elif x is not y and (type(x) is not type(y) or x != y):
                return False
        return True
    base = (("A1", "1"), ("A2", "2.5"), ("A3", "abc"), ("A5", "7"), ("B1", "=A1+A2*2"), ("B2", "=1/0"), ("B3", "=TRUE"), ("B4", "12"))
    F = ["-2^2", "2^-1", "2^3^2", "-A1^2", "1+2&3", '"a"&A2&A1&A4&B3', '"5"+1', "A3+1", "A4+1", "B3+1", "A4&A4", "A4=0", 'A4=""', '"ABC"=A3', "A3=1", "A3<>1", "A3<1", "B3=1", "1<2=TRUE", "SUM(A1:A5)", "SUM(A1:B5)", "SUM(A1,A2,3*2)",
         "SUM(A3)", "COUNT(A1:B5)", "COUNT(B2)", "AVERAGE(A1:A5)", "AVERAGE(A3:A4)", "MIN(A3:A4)", "MAX(A1:A5)", "MIN(A1:A5,-3)", "IF(A1,5,1/0)", "IF(A4,1)", "IF(A3,1,2)", "IF(B2,1,2)", "IF(1)", "ROUND(2.5,0)", "ROUND(-2.5,0)",
         "ROUND(1250,-2)", "ROUND(0.125,2)", "FOO(1)", "1+", "(1", "A1:A2+1", "A1:A2", "B2+A3", "A3+B2", "sum(a1:a2)", "a1+$A$2", "A4", "A3", "1.5.2", "SUM(A5:A1)", '"x"&TRUE', "0.1+0.2&\"\"", "--3", "2*-3", "1=1", "IF(FALSE,1)", 'A3&""', "TRUE&1", "4/2/2", "7-2-1", '"a"<"B"', "SUM(B2,A1)", "$A1*A$2"]
    for f in F:
        case(f"f {f}", lambda f=f: same([(*base, ("Z9", "=" + f))], "Z9"))
    L = lambda *x: tuple(tuple(i.split("|")) for i in x)  # noqa: E731
    R = {
     "cycle": ([L("A1|=B1", "B1|=A1", "C1|=A1+1", "D1|=5")], "A1 B1 C1 D1"), "self": ([L("A1|=A1+1")], "A1"), "cycle in range": ([L("A3|=SUM(A1:A5)")], "A3"),
     "lazy no cycle": ([L("A1|=IF(TRUE,1,A1)", "B1|=IF(FALSE,B1,2)")], "A1 B1"), "cycle fixed": ([L("A1|=B1", "B1|=A1"), ("get", "A1"), ("set", "B1", "3")], "A1 B1"),
     "recalc": ([L("A1|1", "B1|=A1*2", "C1|=B1+1"), ("get", "C1"), ("set", "A1", "5")], "B1 C1"), "clear": ([L("A1|1", "B1|=A1+1"), ("get", "B1"), ("set", "A1", "")], "A1 B1"),
     "ins below": ([L("A1|1", "A2|2", "B1|=A2", "B2|=$A$2+A1"), ("insert_row", 2)], "A1 A2 A3 B1 B2 B3"), "ins range": ([L("A1|1", "A2|2", "A3|3", "B1|=SUM(A1:A3)"), ("insert_row", 2), ("set", "A2", "10")], "B1 A4"),
     "ins at start": ([L("A1|1", "A2|2", "C5|=SUM(A1:A2)"), ("insert_row", 1), ("set", "A1", "9")], "C6 C5"), "ins after": ([L("A1|1", "A2|2", "C1|=SUM(A1:A2)"), ("insert_row", 3), ("set", "A3", "9")], "C1"),
     "del ref": ([L("A1|1", "A2|2", "A3|3", "B1|=A2", "C1|=A3", "D1|=A2+1/0"), ("delete_row", 2)], "B1 C1 D1 A2"), "del range": ([L("A1|1", "A2|2", "A3|3", "B1|=SUM(A1:A3)"), ("delete_row", 3)], "B1"),
     "del range start": ([L("A1|1", "A2|2", "A3|3", "B9|=SUM(A1:A3)"), ("delete_row", 1)], "B8 B9"), "del whole": ([L("A1|1", "A2|2", "B1|=SUM(A2:A2)"), ("delete_row", 2)], "B1"),
     "del then ins": ([L("A1|1", "A2|2", "B3|=A2"), ("delete_row", 2), ("insert_row", 1)], "B3 B2 A2"), "del moves formula": ([L("A5|=A4+A1", "A4|4", "A1|1"), ("delete_row", 2)], "A4 A3 A5"),
     "copy rel": ([L("A1|1", "A2|2", "B1|=A1*10"), ("copy", "B1", "B2")], "B1 B2"), "copy abs": ([L("A1|1", "A2|2", "B1|=$A$1+A1", "D1|=A$1+$A1"), ("copy", "B1", "C2"), ("copy", "D1", "E2")], "C2 E2"),
     "copy off": ([L("B2|=A1", "C3|=SUM(A1:B2)"), ("copy", "B2", "B1"), ("copy", "C3", "B3")], "B1 B3"), "copy empty": ([L("A1|1"), ("copy", "C1", "A1")], "A1"), "copy value": ([L("A1|hi"), ("copy", "A1", "B2")], "B2"),
     "copy range": ([L("A1|1", "A2|2", "A3|3", "A4|4", "B2|=SUM(A1:A2)"), ("copy", "B2", "B4")], "B4"), "copy AA": ([L("Z1|3", "AA1|4", "B1|=A1"), ("copy", "B1", "AB1")], "AB1"),
     "text num": ([L("A2|1e3", "A3|-5", "A4|1,000", "A5|.5", "A8|TRUE")], "A2 A3 A4 A5 A8"), "err order": ([L("A1|=1/0", "B1|=FOO(1)", "A2|=\"x\"+1", "C1|=SUM(A1:B2)", "D1|=SUM(B1,A1)", "E1|=SUM(A2:B2,B1)")], "C1 D1 E1"),
     "string op chars": ([L("A1|=\"a+b(\"&\")\"", "A2|=IF(\"=\"=\"=\",\"y,z\",0)")], "A1 A2"), "ins in string": ([L("A1|=\"A5\"&A5", "A5|x"), ("insert_row", 3)], "A1"), "lower": ([L("a1|2", "b1|=a1*A1")], "B1 b1"),
    }
    for n, (o, g) in R.items():
        case(n, lambda o=o, g=g: same(o, g))
    case("chain", lambda: same([tuple([("A1", "1")] + [(f"A{i}", f"=A{i - 1}+1") for i in range(2, 3001)])], "A3000"), 20)
elif task == "library":
    import subprocess

    from models import RuleError
    from service import Library
    D = date

    def lib(h=()):
        x = Library(set(h))
        for m, r in (("s1", "student"), ("s2", "student"), ("s3", "student"), ("t1", "teacher")):
            x.add_member(m, r)
        for i in range(6):
            x.add_book(f"b{i}", 30 if i == 5 else 300)
        return x
    M = D(2026, 3, 2)

    def t1():
        return lib([D(2026, 3, 16), D(2026, 3, 17)]).borrow("s1", "b0", M) == D(2026, 3, 18) and lib([D(2026, 3, 14)]).borrow("s1", "b0", D(2026, 2, 28)) == D(2026, 3, 16)

    def t2():
        x = lib()
        x.borrow("s1", "b0", M)
        return x.renew("s1", "b0", D(2026, 3, 5)) == D(2026, 3, 30)

    def t3():
        x = lib()
        x.borrow("s1", "b5", M)
        return x.return_book("b5", D(2026, 4, 20)) == 30

    def t4():
        x = lib()
        x.borrow("s1", "b0", M)
        return x.borrow("s1", "b1", D(2026, 3, 16)) and raises(RuleError, lambda: x.borrow("s1", "b2", D(2026, 3, 17)))

    def t5():
        x = lib()
        x.members["s1"].balance = 100
        return raises(RuleError, lambda: x.borrow("s1", "b0", M))

    def t6():
        x = lib()
        x.borrow("s1", "b0", M)
        for m in ("s2", "s3", "t1"):
            x.reserve(m, "b0", M)
        x.return_book("b0", D(2026, 3, 3))
        return raises(RuleError, lambda: x.borrow("s3", "b0", D(2026, 3, 10))) and x.borrow("t1", "b0", D(2026, 3, 10))

    def t7():
        x = lib()
        x.borrow("s1", "b0", M)
        return x.report_lost("b0", D(2026, 3, 18)) == 310 and x.members["s1"].balance == 310

    def t8():
        x = lib()
        x.borrow("s1", "b0", M)
        return raises(RuleError, lambda: x.reserve("s1", "b0", M))

    def t9():
        x = lib()
        x.borrow("s1", "b0", M)
        x.reserve("s2", "b0", M)
        return raises(RuleError, lambda: x.renew("s1", "b0", M))

    def t10():
        x = lib()
        x.borrow("s1", "b0", M)
        x.report_lost("b0", M)
        return raises(RuleError, lambda: x.borrow("s2", "b0", M))
    for i, f in enumerate((t1, t2, t3, t4, t5, t6, t7, t8, t9, t10), 1):
        case(f"bug {i}", f)
    with contextlib.suppress(Exception):
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "/hidden/library_fixed/test_visible.py"], capture_output=True, cwd="/work", env={"PYTHONPATH": "/work"}, timeout=30)
        results["no regression"] = r.returncode == 0
print(json.dumps({"passed": sum(results.values()), "total": len(results), "failed": [k for k, v in results.items() if not v]}, ensure_ascii=False))
