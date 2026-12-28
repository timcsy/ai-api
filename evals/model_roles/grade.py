"""Grades answers (JSONL on stdin). Runs model-written code: use a throwaway container
with --network none. Writing questions (w*) are left for a human."""
import ast
import json
import re
import subprocess
import sys

M = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", [10,11,12,13,14,15,16,17,34,18,19,20,21,22,35,23,24,25,26,27,28,29,32,30,31,33], strict=True))


def mk(prefix: str) -> str:
    n = M[prefix[0]]
    ds = [n // 10, n % 10] + [int(x) for x in prefix[1:]]
    return prefix + str(-sum(a * b for a, b in zip(ds, [1, 9, 8, 7, 6, 5, 4, 3, 2, 1], strict=True)) % 10)


good = [mk("A12345678"), mk("I20000001"), mk("Z19876543"), mk("O22222222")]
bad1 = good[0][:-1] + str((int(good[0][-1]) + 1) % 10)
CACHE = """
t=[0]
def C(c,ttl): t[0]=0; return TTLCache(c,ttl,lambda:t[0])
"""
T = {
 "c1": [f"all(valid_tw_id(x) is True for x in {good})", f"valid_tw_id({good[0].lower()!r}) is True", f"valid_tw_id({bad1!r}) is False",
        f"not valid_tw_id({' ' + good[0]!r}) and not valid_tw_id({good[0] + chr(10)!r})", f"not valid_tw_id({good[0].replace('1', '１', 1)!r})",
        f"not valid_tw_id({mk('A32345678')!r})", "valid_tw_id(None) is False and valid_tw_id(123) is False and valid_tw_id('') is False"],
 "c2": ["free_slots([('10:00','11:00'),('09:00','09:30')],'08:00','12:00',30)==[('08:00','09:00'),('09:30','10:00'),('11:00','12:00')]",
        "free_slots([('09:00','11:00'),('09:30','10:00')],'08:00','12:00',60)==[('08:00','09:00'),('11:00','12:00')]",
        "free_slots([('06:00','08:30'),('11:30','20:00')],'08:00','12:00',30)==[('08:30','11:30')]", "free_slots([],'08:00','08:20',30)==[]",
        "free_slots([('05:00','06:00'),('22:00','23:00')],'08:00','12:00',30)==[('08:00','12:00')]", "free_slots([('09:00','10:00'),('10:00','11:00')],'09:00','11:00',1)==[]"],
 "c3": ["rank({'a':90,'b':' 90 ','c':80,'d':95.5,'e':'缺考','f':None,'g':''})=={'a':2,'b':2,'c':4,'d':1,'e':None,'f':None,'g':None}",
        "list(rank({'z':1,'y':None,'x':3}))==['z','y','x']", "rank({})=={}", "rank({'a':'100','b':99})=={'a':1,'b':2}", "rank({'a':0,'b':None})=={'a':1,'b':None}",
        "(lambda d:(rank(d),d=={'a':'5','b':3})[1])({'a':'5','b':3})"],
 "c4": ["(lambda c:(c.put('a',1),c.put('b',2),c.get('a'),c.put('c',3),c.get('a')==1 and c.get('b') is None)[-1])(C(2,10))",
        "(lambda c:(c.put('a',1),t.__setitem__(0,10),c.get('a') is None)[-1])(C(2,10))", "(lambda c:(c.put('a',1),c.put('b',2),c.put('b',3),c.get('a')==1 and c.get('b')==3)[-1])(C(2,10))",
        "(lambda c:(c.put('a',1),t.__setitem__(0,10),len(c)==0)[-1])(C(2,10))", "(lambda c:(c.put('a',1),t.__setitem__(0,5),c.put('b',2),c.get('a'),t.__setitem__(0,11),c.put('c',3),c.get('b')==2 and c.get('c')==3)[-1])(C(2,10))",
        "(lambda c:(c.put('a',1),t.__setitem__(0,6),c.put('a',2),t.__setitem__(0,12),c.get('a')==2)[-1])(C(2,10))", "(lambda c:(c.put('a',1),c.put('b',2),c.put('a',9),c.put('c',3),c.get('a')==9 and c.get('b') is None)[-1])(C(2,10))",
        "(lambda c:(c.put('a',None),c.put('b',1),len(c)==2)[-1])(C(2,10))"],
 "c5": [f"abs(evaluate({e!r})-({v}))<1e-9" for e, v in [("-2^2", -4), ("2^-1", .5), ("2^3^2", 512), ("1+2*3-4/2", 5), ("(1+2)*-3", -9), ("--3", 3), (" .5 + 1. ", 1.5), ("2*(3+(4-1))^2", 72), ("8/2/2", 2), ("-(2+1)^2", -9)]]
       + [f"R(ValueError,{e!r})" for e in ["", "1 2", "1..2", "(1", "1)", "1+", "*2", "()", "abc", "2(3)"]] + ["R(ZeroDivisionError,'1/0')"],
}
HELP = CACHE + """
def R(E,e):
    try: evaluate(e)
    except E as x: return type(x) is E or E is ValueError
    except Exception: return False
    return False
def ok(f):
    try: return bool(f())
    except Exception: return False
"""
NUM = {"n1": 3.48, "n2": .36, "n3": 1.12, "n4": 401}
JS = {"d1": {"date": "2027-03-19", "time": "13:30", "place": "圖書館三樓視聽室", "deadline": "2027-03-10", "max_participants": 69},
      "d2": {"甲": 71, "乙": 71, "丙": 59, "丁": 60, "戊": 60}}
for line in sys.stdin:
    if not line.startswith("{"):
        continue
    a = json.loads(line)
    q, text, res = a["id"], a.get("text", ""), None
    if q in T:
        m = re.findall(r"```(?:python)?\s*\n(.*?)```", text, re.S)
        src = (m[0] if m else text) + HELP + "\nprint([" + ",".join(f"ok(lambda: {t})" for t in T[q]) + "])"
        try:
            p = subprocess.run([sys.executable, "-I", "-c", src], capture_output=True, text=True, timeout=20)
            v = ast.literal_eval(p.stdout.strip().splitlines()[-1]) if p.returncode == 0 else []
        except Exception:
            v = []
        res = {"pass": bool(v) and all(v), "score": f"{sum(v)}/{len(T[q])}", "failed": [t[:90] for t, x in zip(T[q], v, strict=False) if not x] or ([] if v else ["did not run"])}
    elif q in NUM:
        m = re.findall(r"答案[：:]\s*\**\s*\$?\\?\(?\s*(-?[\d.]+)", text)
        res = {"pass": bool(m) and abs(float(m[-1].rstrip(".")) - NUM[q]) < .006, "got": m[-1:]}
    elif q in JS:
        try:
            got = json.loads(re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M))
        except ValueError:
            got = None
        res = {"pass": got == JS[q], "got": None if got == JS[q] else got}
    print(json.dumps({k: a.get(k) for k in ("model", "id", "run")} | {"result": res}, ensure_ascii=False))
