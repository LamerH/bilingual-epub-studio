"""Sequence alignment of two Chinese paragraph lists (band-limited Needleman-Wunsch with 1-2 / 2-1 merges)."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache

_KEEP = re.compile(r"[^\w]", re.UNICODE)
_VARIANTS = str.maketrans({"圆": "元", "姊": "姐", "著": "着", "裡": "里", "裏": "里"})


@lru_cache(maxsize=1)
def _t2s():
    try:
        from opencc import OpenCC
        return OpenCC("t2s").convert
    except Exception:  # pragma: no cover
        return lambda s: s


def normalize(s: str) -> str:
    s = unicodedata.normalize("NFKC", s)
    s = _t2s()(s).translate(_VARIANTS)
    return _KEEP.sub("", s).replace("_", "")


class Grams:
    __slots__ = ("norm", "uni", "bi")

    def __init__(self, text: str):
        self.norm = normalize(text)
        n = self.norm
        self.uni = set(n)
        self.bi = {n[i:i + 2] for i in range(len(n) - 1)}


def dice(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return 2 * len(a & b) / (len(a) + len(b))


def similarity(a: Grams, b: Grams) -> float:
    if not a.norm and not b.norm:
        return 1.0
    if len(a.norm) <= 3 or len(b.norm) <= 3:
        la, lb = len(a.norm), len(b.norm)
        if not la or not lb:
            return 0.0
        return dice(a.uni, b.uni) * min(la, lb) / max(la, lb)
    bi = dice(a.bi, b.bi)
    uni = dice(a.uni, b.uni)
    return 0.7 * bi + 0.3 * uni


def _concat(*gs: Grams) -> Grams:
    g = Grams.__new__(Grams)
    g.norm = "".join(x.norm for x in gs)
    g.uni = set().union(*(x.uni for x in gs))
    g.bi = set().union(*(x.bi for x in gs))
    return g


@dataclass
class Pair:
    a: list[int]  # indexes into list A (bilingual's Chinese)
    b: list[int]  # indexes into list B (good translation)
    sim: float


def align(a_texts: list[str], b_texts: list[str], gap: float = -0.4,
          merge_penalty: float = 0.15, band: int = 40,
          b_nomerge: frozenset[int] = frozenset()) -> list[Pair]:
    A = [Grams(t) for t in a_texts]
    B = [Grams(t) for t in b_texts]
    n, m = len(A), len(B)
    NEG = float("-inf")
    w = abs(n - m) + band
    sim_cache: dict[tuple, float] = {}

    def sim(ai: tuple[int, ...], bj: tuple[int, ...]) -> float:
        key = (ai, bj)
        v = sim_cache.get(key)
        if v is None:
            ga = A[ai[0]] if len(ai) == 1 else _concat(*(A[i] for i in ai))
            gb = B[bj[0]] if len(bj) == 1 else _concat(*(B[j] for j in bj))
            v = sim_cache[key] = similarity(ga, gb)
        return v

    score = [[NEG] * (m + 1) for _ in range(n + 1)]
    back: list[list[tuple | None]] = [[None] * (m + 1) for _ in range(n + 1)]
    score[0][0] = 0.0
    for i in range(n + 1):
        for j in range(max(0, i - w), min(m, i + w) + 1):
            cur = score[i][j]
            if cur == NEG:
                continue
            cands = []
            if i < n:
                cands.append((i + 1, j, gap, (1, 0)))
            if j < m:
                cands.append((i, j + 1, gap, (0, 1)))
            if i < n and j < m:
                s = sim((i,), (j,))
                cands.append((i + 1, j + 1, 2 * s - 0.7, (1, 1)))
            if i + 1 < n and j < m:
                s = sim((i, i + 1), (j,))
                cands.append((i + 2, j + 1, 2 * s - 0.7 - merge_penalty, (2, 1)))
            if i < n and j + 1 < m and j not in b_nomerge and j + 1 not in b_nomerge:
                s = sim((i,), (j, j + 1))
                cands.append((i + 1, j + 2, 2 * s - 0.7 - merge_penalty, (1, 2)))
            for ni, nj, d, step in cands:
                if score[ni][nj] < cur + d:
                    score[ni][nj] = cur + d
                    back[ni][nj] = (i, j, step)
    pairs: list[Pair] = []
    i, j = n, m
    while (i, j) != (0, 0):
        pi, pj, step = back[i][j]
        ai = list(range(pi, i))
        bj = list(range(pj, j))
        s = sim(tuple(ai), tuple(bj)) if ai and bj else 0.0
        pairs.append(Pair(ai, bj, s))
        i, j = pi, pj
    pairs.reverse()
    return pairs


def chapter_similarity(a_texts: list[str], b_texts: list[str]) -> float:
    ga = Grams("".join(a_texts))
    gb = Grams("".join(b_texts))
    return dice(ga.bi, gb.bi)


def align_chapters(a_chs: list[list[str]], b_chs: list[list[str]], min_sim: float = 0.2) -> list[tuple[int, int, float]]:
    """Order-preserving 1:1 chapter matching. Returns [(ai, bj, sim)]."""
    n, m = len(a_chs), len(b_chs)
    S = [[chapter_similarity(a_chs[i], b_chs[j]) for j in range(m)] for i in range(n)]
    dp = [[0.0] * (m + 1) for _ in range(n + 1)]
    bk = [[None] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            best, how = dp[i - 1][j], "a"
            if dp[i][j - 1] > best:
                best, how = dp[i][j - 1], "b"
            if S[i - 1][j - 1] >= min_sim and dp[i - 1][j - 1] + S[i - 1][j - 1] > best:
                best, how = dp[i - 1][j - 1] + S[i - 1][j - 1], "m"
            dp[i][j], bk[i][j] = best, how
    res = []
    i, j = n, m
    while i > 0 and j > 0:
        how = bk[i][j]
        if how == "m":
            res.append((i - 1, j - 1, S[i - 1][j - 1]))
            i -= 1
            j -= 1
        elif how == "a":
            i -= 1
        else:
            j -= 1
    res.reverse()
    return res
