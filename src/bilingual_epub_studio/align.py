"""Sequence alignment of paragraph lists (same-language & cross-lingual Needleman-Wunsch with 1-2 / 2-1 merges)."""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache

_KEEP = re.compile(r"[^\w]", re.UNICODE)
_VARIANTS = str.maketrans({"圆": "元", "姊": "姐", "著": "着", "裡": "里", "裏": "里"})

# Common Japanese Shinjitai -> Simplified Chinese Hanzi mappings for JA<->ZH cognate matching.
_SHINJITAI_MAP = str.maketrans({
    k: v for k, v in {
        "円": "元", "話": "话", "買": "买", "売": "卖", "時": "时", "間": "间",
        "見": "见", "語": "语", "電": "电", "気": "气", "実": "实", "際": "际",
        "発": "发", "変": "变", "経": "经", "験": "验", "対": "对", "関": "关",
        "係": "系", "決": "决", "題": "题", "記": "记", "読": "读", "書": "书",
        "開": "开", "閉": "闭", "聞": "闻", "帰": "归", "駅": "站", "車": "车",
        "図": "图", "館": "馆", "場": "场", "悪": "恶", "優": "优", "難": "难",
        "違": "违", "遠": "远", "選": "选", "連": "连", "進": "进", "過": "过",
        "遅": "迟", "運": "运", "動": "动", "働": "动", "頭": "头", "顔": "脸",
        "楽": "乐", "様": "样", "機": "机", "権": "权", "線": "线", "終": "终",
        "続": "续", "絵": "绘", "絶": "绝", "緑": "绿", "総": "总", "練": "练",
        "習": "习", "聴": "听", "視": "视", "覚": "觉", "親": "亲", "観": "观",
        "計": "计", "訳": "译", "証": "证", "試": "试", "認": "认", "調": "调",
        "談": "谈", "論": "论", "議": "议", "譲": "让", "貸": "贷", "質": "质",
        "転": "转", "軽": "轻", "輪": "轮", "辺": "边", "達": "达", "鉄": "铁",
        "銀": "银", "銭": "钱", "鏡": "镜", "長": "长", "門": "门", "問": "问",
        "雑": "杂", "離": "离", "響": "响", "願": "愿", "類": "类", "風": "风",
        "飛": "飞", "飯": "饭", "飲": "饮", "馬": "马", "驚": "惊", "髪": "发",
        "斉": "齐", "歯": "齿", "齢": "龄", "龍": "龙", "亀": "龟", "週": "周",
        "価": "价", "値": "值", "満": "满", "済": "济", "単": "单", "純": "纯",
        "独": "独", "戦": "战", "勝": "胜", "負": "负", "夢": "梦", "愛": "爱",
        "涙": "泪", "約": "约", "規": "规", "則": "则", "績": "绩", "階": "阶",
        "層": "层", "現": "现", "製": "制", "飾": "饰", "隠": "隐", "傷": "伤",
        "熱": "热", "窓": "窗", "鍵": "键", "払": "付", "焼": "烧", "買": "买",
    }.items() if len(k) == 1 and len(v) == 1
})

_HANZI_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
_KANA_RE = re.compile(r"[\u3040-\u309f\u30a0-\u30ff]")
_LATIN_WORD_RE = re.compile(r"[a-zA-Z]{2,}")
_NUM_RE = re.compile(r"\d+")
_CJK_DIGIT_MAP = str.maketrans("一二三四五六七八九〇零", "12345678900")
_DIALOGUE_START = set('「『“"‘\'—–-―')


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


def normalize_hanzi(s: str) -> set[str]:
    s = unicodedata.normalize("NFKC", s)
    s = _t2s()(s).translate(_VARIANTS).translate(_SHINJITAI_MAP)
    return set(_HANZI_RE.findall(s))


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


def detect_script(texts: list[str]) -> str:
    sample = "".join(texts[:80])
    total = len(re.sub(r"\s+", "", sample))
    if total == 0:
        return "other"
    kana = len(_KANA_RE.findall(sample))
    hanzi = len(_HANZI_RE.findall(sample))
    latin = sum(1 for ch in sample if "A" <= ch <= "Z" or "a" <= ch <= "z")
    if kana / total >= 0.12:
        return "ja"
    if hanzi / total >= 0.25:
        return "zh"
    if latin / total >= 0.40:
        return "latin"
    return "other"


def resolve_pair_mode(a_texts: list[str], b_texts: list[str], lang_pair: str = "auto") -> str:
    if lang_pair in ("zh-zh", "same-cjk"):
        return "same-cjk"
    if lang_pair in ("ja-zh", "zh-ja"):
        return "ja-zh"
    if lang_pair in ("en-fr", "fr-en", "same-latin"):
        return "same-latin"
    if lang_pair in ("en-zh", "zh-en", "cross", "other"):
        return "cross"
    sa, sb = detect_script(a_texts), detect_script(b_texts)
    if sa == "zh" and sb == "zh":
        return "same-cjk"
    if {sa, sb} == {"ja", "zh"}:
        return "ja-zh"
    if sa == "latin" and sb == "latin":
        return "same-latin"
    return "cross"


class ParaFeat:
    __slots__ = ("length", "hanzi", "nums", "latin", "is_dialogue", "end_punct", "grams", "tri")

    def __init__(self, text: str, need_grams: bool = False, need_tri: bool = False):
        stripped = text.strip()
        nfkc = unicodedata.normalize("NFKC", stripped)
        self.length = len(re.sub(r"\s+", "", nfkc))
        self.hanzi = normalize_hanzi(nfkc)
        num_str = nfkc.translate(_CJK_DIGIT_MAP)
        self.nums = set(_NUM_RE.findall(num_str))
        self.latin = {w.lower() for w in _LATIN_WORD_RE.findall(nfkc)}
        self.is_dialogue = bool(stripped) and stripped[0] in _DIALOGUE_START
        if stripped.endswith(("?", "？", "?」", "？」", '?"', '?”')):
            self.end_punct = "q"
        elif stripped.endswith(("!", "！", "!」", "！」", '!"', '!”')):
            self.end_punct = "e"
        elif stripped.endswith(("…", "...", "…」", '..."')):
            self.end_punct = "ell"
        else:
            self.end_punct = ""
        self.grams = Grams(text) if need_grams else None
        if need_tri:
            low = re.sub(r"\s+", " ", nfkc.lower())
            self.tri = {low[i:i + 3] for i in range(max(0, len(low) - 2))}
        else:
            self.tri = set()


def _concat_feat(*fs: ParaFeat) -> ParaFeat:
    f = ParaFeat.__new__(ParaFeat)
    f.length = sum(x.length for x in fs)
    f.hanzi = set().union(*(x.hanzi for x in fs))
    f.nums = set().union(*(x.nums for x in fs))
    f.latin = set().union(*(x.latin for x in fs))
    f.is_dialogue = fs[0].is_dialogue
    f.end_punct = fs[-1].end_punct
    f.grams = _concat(*(x.grams for x in fs)) if fs[0].grams is not None else None
    f.tri = set().union(*(x.tri for x in fs)) if fs[0].tri else set()
    return f


def _length_score(la: int, lb: int, ratio: float) -> float:
    if la == 0 and lb == 0:
        return 1.0
    if la == 0 or lb == 0:
        return 0.0
    # Smooth log-ratio Gaussian: tolerant of natural translation variance
    c = 6.0
    diff = math.log((la * ratio + c) / (lb + c))
    return math.exp(-(diff * diff) / (2.0 * 0.48 * 0.48))


def _punct_score(fa: ParaFeat, fb: ParaFeat) -> float:
    s = 0.5
    if fa.is_dialogue == fb.is_dialogue:
        s += 0.35
    else:
        s -= 0.35
    if fa.end_punct and fb.end_punct:
        s += 0.15 if fa.end_punct == fb.end_punct else -0.1
    return max(0.0, min(1.0, s))


def multilingual_similarity(fa: ParaFeat, fb: ParaFeat, ratio: float, mode: str) -> float:
    if mode == "same-cjk" and fa.grams is not None and fb.grams is not None:
        return similarity(fa.grams, fb.grams)

    ls = _length_score(fa.length, fb.length, ratio)
    ps = _punct_score(fa, fb)
    has_num_lat = bool((fa.nums or fa.latin) and (fb.nums or fb.latin))
    nl = dice(fa.nums | fa.latin, fb.nums | fb.latin) if has_num_lat else 0.0

    if mode == "ja-zh":
        has_h = bool(fa.hanzi and fb.hanzi)
        hd = dice(fa.hanzi, fb.hanzi) if has_h else 0.0
        if has_h and has_num_lat:
            return 0.38 * ls + 0.37 * hd + 0.15 * ps + 0.10 * nl
        if has_h:
            return 0.42 * ls + 0.42 * hd + 0.16 * ps
        if has_num_lat:
            return 0.55 * ls + 0.25 * ps + 0.20 * nl
        return 0.68 * ls + 0.32 * ps

    if mode == "same-latin":
        td = dice(fa.tri, fb.tri)
        if has_num_lat:
            return 0.40 * ls + 0.30 * td + 0.15 * ps + 0.15 * nl
        return 0.48 * ls + 0.34 * td + 0.18 * ps

    # cross-script (e.g. en-zh, ja-en)
    if has_num_lat:
        return 0.56 * ls + 0.24 * ps + 0.20 * nl
    return 0.70 * ls + 0.30 * ps


@dataclass
class Pair:
    a: list[int]  # indexes into list A
    b: list[int]  # indexes into list B
    sim: float


def align(a_texts: list[str], b_texts: list[str], gap: float = -0.4,
          merge_penalty: float = 0.15, band: int = 40,
          b_nomerge: frozenset[int] = frozenset()) -> list[Pair]:
    """Original same-language (Chinese) paragraph aligner."""
    return align_multilingual(a_texts, b_texts, mode="same-cjk", gap=gap,
                              merge_penalty=merge_penalty, band=band, b_nomerge=b_nomerge)


def _align_segment(A: list[ParaFeat], B: list[ParaFeat], ratio: float, mode: str,
                   gap: float, merge_penalty: float, band: int,
                   b_nomerge: frozenset[int], a_offset: int = 0, b_offset: int = 0) -> list[Pair]:
    n, m = len(A), len(B)
    if n == 0 and m == 0:
        return []
    if n == 0:
        return [Pair([], [b_offset + j], 0.0) for j in range(m)]
    if m == 0:
        return [Pair([a_offset + i], [], 0.0) for i in range(n)]

    NEG = float("-inf")
    w = abs(n - m) + band
    sim_cache: dict[tuple, float] = {}

    def sim(ai: tuple[int, ...], bj: tuple[int, ...]) -> float:
        key = (ai, bj)
        v = sim_cache.get(key)
        if v is None:
            fa = A[ai[0]] if len(ai) == 1 else _concat_feat(*(A[i] for i in ai))
            fb = B[bj[0]] if len(bj) == 1 else _concat_feat(*(B[j] for j in bj))
            v = sim_cache[key] = multilingual_similarity(fa, fb, ratio, mode)
        return v

    base_offset = 0.7 if mode == "same-cjk" else 0.85
    allow_triple = mode == "cross"
    merge3_penalty = merge_penalty * 2.0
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
                cands.append((i + 1, j + 1, 2 * s - base_offset, (1, 1)))
            if i + 1 < n and j < m:
                s = sim((i, i + 1), (j,))
                cands.append((i + 2, j + 1, 2 * s - base_offset - merge_penalty, (2, 1)))
            if i < n and j + 1 < m and (b_offset + j) not in b_nomerge and (b_offset + j + 1) not in b_nomerge:
                s = sim((i,), (j, j + 1))
                cands.append((i + 1, j + 2, 2 * s - base_offset - merge_penalty, (1, 2)))
            if allow_triple:
                if i + 2 < n and j < m:
                    s = sim((i, i + 1, i + 2), (j,))
                    cands.append((i + 3, j + 1, 2 * s - base_offset - merge3_penalty, (3, 1)))
                if (i < n and j + 2 < m
                        and (b_offset + j) not in b_nomerge
                        and (b_offset + j + 1) not in b_nomerge
                        and (b_offset + j + 2) not in b_nomerge):
                    s = sim((i,), (j, j + 1, j + 2))
                    cands.append((i + 1, j + 3, 2 * s - base_offset - merge3_penalty, (1, 3)))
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
        pairs.append(Pair([a_offset + x for x in ai], [b_offset + y for y in bj], s))
        i, j = pi, pj
    pairs.reverse()
    return pairs


def align_multilingual(
    a_texts: list[str],
    b_texts: list[str],
    mode: str = "auto",
    gap: float | None = None,
    merge_penalty: float | None = None,
    band: int | None = None,
    b_nomerge: frozenset[int] = frozenset(),
    anchors: list[tuple[int, int]] | None = None,
) -> list[Pair]:
    """Multilingual band-limited Needleman-Wunsch with optional manual (ai, bj) anchors."""
    resolved = resolve_pair_mode(a_texts, b_texts, mode)
    eff_gap = (-0.55 if resolved == "cross" else -0.4) if gap is None else gap
    eff_merge = (0.08 if resolved == "cross" else 0.15) if merge_penalty is None else merge_penalty
    eff_band = (45 if resolved == "cross" else 40) if band is None else band
    need_grams = resolved == "same-cjk"
    need_tri = resolved == "same-latin"
    A = [ParaFeat(t, need_grams=need_grams, need_tri=need_tri) for t in a_texts]
    B = [ParaFeat(t, need_grams=need_grams, need_tri=need_tri) for t in b_texts]
    total_a = sum(f.length for f in A)
    total_b = sum(f.length for f in B)
    ratio = (total_b / total_a) if total_a > 0 and total_b > 0 else 1.0

    if not anchors:
        return _align_segment(A, B, ratio, resolved, eff_gap, eff_merge, eff_band, b_nomerge)

    clean_anchors = sorted({(a, b) for a, b in anchors if 0 <= a < len(A) and 0 <= b < len(B)})
    out: list[Pair] = []
    pa, pb = 0, 0
    for aa, bb in clean_anchors:
        if aa < pa or bb < pb:
            continue
        out.extend(_align_segment(A[pa:aa], B[pb:bb], ratio, resolved, eff_gap, eff_merge, eff_band, b_nomerge, pa, pb))
        out.append(Pair([aa], [bb], 1.0))
        pa, pb = aa + 1, bb + 1
    out.extend(_align_segment(A[pa:], B[pb:], ratio, resolved, eff_gap, eff_merge, eff_band, b_nomerge, pa, pb))
    return out


def chapter_similarity(a_texts: list[str], b_texts: list[str]) -> float:
    ga = Grams("".join(a_texts))
    gb = Grams("".join(b_texts))
    return dice(ga.bi, gb.bi)


def _chapter_sim_multilingual(a_texts: list[str], b_texts: list[str], mode: str, global_ratio: float) -> float:
    if mode == "same-cjk":
        return chapter_similarity(a_texts, b_texts)
    na, nb = len(a_texts), len(b_texts)
    count_sim = min(na, nb) / max(na, nb) if na and nb else 0.0
    la = sum(len(t) for t in a_texts)
    lb = sum(len(t) for t in b_texts)
    len_sim = _length_score(la, lb, global_ratio)

    if mode == "ja-zh":
        ha = normalize_hanzi("".join(a_texts))
        hb = normalize_hanzi("".join(b_texts))
        hd = dice(ha, hb)
        return 0.50 * hd + 0.30 * count_sim + 0.20 * len_sim

    if mode == "same-latin":
        sa = re.sub(r"\s+", " ", "".join(a_texts).lower())
        sb = re.sub(r"\s+", " ", "".join(b_texts).lower())
        ta = {sa[i:i + 3] for i in range(max(0, len(sa) - 2))}
        tb = {sb[i:i + 3] for i in range(max(0, len(sb) - 2))}
        return 0.40 * dice(ta, tb) + 0.35 * count_sim + 0.25 * len_sim

    # cross-script (e.g. en-zh)
    numa = set(_NUM_RE.findall("".join(a_texts).translate(_CJK_DIGIT_MAP)))
    numb = set(_NUM_RE.findall("".join(b_texts).translate(_CJK_DIGIT_MAP)))
    nd = dice(numa, numb) if (numa and numb) else count_sim
    return 0.50 * count_sim + 0.35 * len_sim + 0.15 * nd


def align_chapters(a_chs: list[list[str]], b_chs: list[list[str]], min_sim: float = 0.2) -> list[tuple[int, int, float]]:
    """Order-preserving 1:1 chapter matching (Chinese default). Returns [(ai, bj, sim)]."""
    return align_chapters_multilingual(a_chs, b_chs, mode="same-cjk", min_sim=min_sim)


def align_chapters_multilingual(
    a_chs: list[list[str]],
    b_chs: list[list[str]],
    mode: str = "auto",
    min_sim: float = 0.2,
) -> list[tuple[int, int, float]]:
    """Order-preserving 1:1 chapter matching across any language pair."""
    if not a_chs or not b_chs:
        return []
    sample_a = [t for ch in a_chs[:3] for t in ch[:30]]
    sample_b = [t for ch in b_chs[:3] for t in ch[:30]]
    resolved = resolve_pair_mode(sample_a, sample_b, mode)
    tot_a = sum(len(t) for ch in a_chs for t in ch)
    tot_b = sum(len(t) for ch in b_chs for t in ch)
    global_ratio = (tot_b / tot_a) if tot_a and tot_b else 1.0

    n, m = len(a_chs), len(b_chs)
    S = [[_chapter_sim_multilingual(a_chs[i], b_chs[j], resolved, global_ratio) for j in range(m)] for i in range(n)]
    eff_min = min_sim if resolved == "same-cjk" else max(0.25, min_sim)
    dp = [[0.0] * (m + 1) for _ in range(n + 1)]
    bk = [[None] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            best, how = dp[i - 1][j], "a"
            if dp[i][j - 1] > best:
                best, how = dp[i][j - 1], "b"
            if S[i - 1][j - 1] >= eff_min and dp[i - 1][j - 1] + S[i - 1][j - 1] > best:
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
