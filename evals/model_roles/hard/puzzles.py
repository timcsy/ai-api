"""Counting puzzles; answers are computed by brute force here, never typed in by hand."""
import json
from functools import lru_cache
from itertools import combinations, product


def p1():
    return sum(1 for n in range(10000, 100000) if n % 11 == 0 and sum(map(int, str(n))) % 7 == 0)


def p2():
    return sum(1 for m in range(1 << 20) if not m & (m >> 1) and sum(i + 1 for i in range(20) if m >> i & 1) % 5 == 0)


def p3():
    return sum(1 for m in range(1 << 16) if all((m >> i & 15) not in (0b0110, 0b1001) for i in range(13)))


def p4():
    pts = list(product(range(5), repeat=2))
    n = 0
    for t in combinations(pts, 3):
        d = sorted((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 for a, b in combinations(t, 2))
        n += d[0] + d[1] == d[2]
    return n


def p5():
    seen = set()
    n = 0
    for c in product(range(4), repeat=8):
        if c in seen or any(c[i] == c[i - 1] for i in range(8)):
            continue
        n += 1
        for k in range(8):
            r = c[k:] + c[:k]
            seen |= {r, r[::-1]}
    return n


def p6():
    @lru_cache(None)
    def f(x, y, last, turns):
        if (x, y) == (4, 4) or x > 8 or y > 8 or turns > 5:
            return 0
        if (x, y) == (8, 8):
            return int(turns == 5)
        return f(x + 1, y, 0, turns + (last == 1)) + f(x, y + 1, 1, turns + (last == 0))
    return f(0, 0, 2, 0)


END = "可以推理，但不能執行程式。最後一行寫「答案：」加上一個整數。"
Q = [
 ("p1", "五位正整數中，是 11 的倍數，且各位數字和是 7 的倍數的有幾個？", p1),
 ("p2", "集合 {1,2,...,20} 有多少個子集（包含空集合）不含任何兩個相鄰整數，且元素總和是 5 的倍數（空集合總和為 0）？", p2),
 ("p3", "長度 16 的 0/1 字串中，連續子字串既不出現 0110、也不出現 1001 的有幾個？", p3),
 ("p4", "5×5 的格子點（x、y 都是 0 到 4 的整數）中任取三點，可構成直角三角形的取法有幾種？", p4),
 ("p5", "用 4 種顏色的珠子串成 8 顆一圈的項鍊，相鄰兩顆不同色，旋轉或翻轉後相同視為同一種（不必用到所有顏色），共有幾種？", p5),
 ("p6", "從 (0,0) 走到 (8,8)，每步只能往右或往上走 1，不經過 (4,4)，且恰好轉彎 5 次的走法有幾種？", p6),
]
if __name__ == "__main__":
    print(json.dumps([{"id": i, "prompt": q + END, "answer": f()} for i, q, f in Q], ensure_ascii=False))
