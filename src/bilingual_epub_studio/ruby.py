"""Add romaji <ruby> annotations to Japanese paragraphs without touching existing ruby."""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path

from lxml import etree

from .romaji import hira_to_kata, is_kana, kata_to_hira, to_romaji
from .xmlfix import XHTML_NS

NS = "{" + XHTML_NS + "}"
KANJI = re.compile("[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3005\u3006\u30f6]")
_KANJI_ONLY = re.compile("[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")


# Words where UniDic's surface reading is unnatural for learners (kana readings, converted at start-up).
_BUILTIN_KANA = {
    "私": "わたし", "一月": "いちがつ", "二月": "にがつ", "三月": "さんがつ", "四月": "しがつ",
    "五月": "ごがつ", "六月": "ろくがつ", "七月": "しちがつ", "八月": "はちがつ", "九月": "くがつ",
    "十月": "じゅうがつ", "十一月": "じゅういちがつ", "十二月": "じゅうにがつ",
    "一人": "ひとり", "二人": "ふたり", "今日": "きょう", "明日": "あした", "昨日": "きのう",
}


def load_names(path: str | Path | None) -> dict[str, str]:
    """names.csv: `surface,romaji` per line ('#' comments allowed)."""
    names: dict[str, str] = {}
    if not path:
        return names
    with open(path, encoding="utf-8-sig", newline="") as f:
        for row in csv.reader(f):
            if len(row) >= 2 and row[0].strip() and not row[0].startswith("#"):
                names[row[0].strip()] = row[1].strip()
    return names


def is_japanese_p(p: etree._Element) -> bool:
    for el in p.iter():
        if isinstance(el.tag, str) and "koboSpan" in (el.get("class") or "").split():
            return True
    return False


@dataclass
class Stats:
    annotated: int = 0
    skipped_existing: int = 0
    skipped_noreading: int = 0
    skipped_boundary: int = 0
    unknown: dict[str, int] = field(default_factory=dict)


class Annotator:
    def __init__(self, names: dict[str, str] | None = None, mode: str = "romaji"):
        import fugashi  # lazy: heavy import

        self.tagger = fugashi.Tagger()
        self.mode = mode  # "romaji" | "hiragana"
        if mode == "hiragana":
            self.names = dict(_BUILTIN_KANA)  # names.csv is romaji-only; ignored here
        else:
            self.names = {k: to_romaji(v) for k, v in _BUILTIN_KANA.items()}
            self.names.update(names or {})  # user names.csv wins
        self._name_re = (
            re.compile("|".join(re.escape(k) for k in sorted(self.names, key=len, reverse=True)))
            if self.names else None
        )
        self.stats = Stats()

    # -- reading helpers -------------------------------------------------
    @staticmethod
    def _reading(w) -> str | None:
        f = w.feature
        for attr in ("kana", "pron", "lForm"):
            v = getattr(f, attr, None)
            if v and v != "*" and not KANJI.search(v):
                return v
        return None

    @staticmethod
    def _split_okurigana(surface: str, reading_hira: str) -> list[str | tuple[str, str]]:
        """Return pieces: plain kana prefix/suffix + (kanji core, reading) tuple."""
        a, b = 0, len(surface)
        r0, r1 = 0, len(reading_hira)
        sk = kata_to_hira(surface)
        while a < b - 1 and is_kana(surface[a]) and r0 < r1 - 1 and sk[a] == reading_hira[r0]:
            a += 1
            r0 += 1
        while b - 1 > a and is_kana(surface[b - 1]) and r1 - 1 > r0 and sk[b - 1] == reading_hira[r1 - 1]:
            b -= 1
            r1 -= 1
        core = surface[a:b]
        if not _KANJI_ONLY.search(core) and not re.search("[\u3005\u3006]", core):
            return [(surface, reading_hira)]
        pieces: list[str | tuple[str, str]] = []
        if a:
            pieces.append(surface[:a])
        pieces.append((core, reading_hira[r0:r1]))
        if b < len(surface):
            pieces.append(surface[b:])
        return pieces

    # -- paragraph traversal ---------------------------------------------
    def _collect(self, p: etree._Element):
        segs: list[list] = []  # [holder, kind, text, in_ruby, start]

        def walk(el, in_ruby):
            if el.text:
                segs.append([el, "text", el.text, in_ruby])
            for ch in el:
                if not isinstance(ch.tag, str):  # comment / PI
                    if ch.tail:
                        segs.append([ch, "tail", ch.tail, in_ruby])
                    continue
                local = ch.tag.rsplit("}", 1)[-1]
                if local in ("rt", "rp"):
                    pass
                else:
                    walk(ch, in_ruby or local == "ruby")
                if ch.tail:
                    segs.append([ch, "tail", ch.tail, in_ruby])

        walk(p, False)
        pos = 0
        for s in segs:
            s.append(pos)
            pos += len(s[2])
        return segs, "".join(s[2] for s in segs)

    def annotate(self, p: etree._Element) -> int:
        segs, text = self._collect(p)
        if not KANJI.search(text):
            return 0
        spans: list[tuple[int, int, str, bool]] = []  # start,end,reading,is_name
        taken = [False] * len(text)
        if self._name_re:
            for m in self._name_re.finditer(text):
                spans.append((m.start(), m.end(), self.names[m.group()], True))
                for k in range(m.start(), m.end()):
                    taken[k] = True
        pos = 0
        for w in self.tagger(text):
            idx = text.find(w.surface, pos)
            if idx < 0:
                continue
            pos = idx + len(w.surface)
            if not KANJI.search(w.surface):
                continue
            if any(taken[idx:pos]):
                continue
            rd = self._reading(w)
            if not rd:
                self.stats.skipped_noreading += 1
                self.stats.unknown[w.surface] = self.stats.unknown.get(w.surface, 0) + 1
                continue
            spans.append((idx, pos, kata_to_hira(rd), False))
        spans.sort()

        by_seg: dict[int, list] = {}
        for s, e, rd, is_name in spans:
            target = None
            for i, seg in enumerate(segs):
                st, ln = seg[4], len(seg[2])
                if st <= s and e <= st + ln:
                    target = i
                    break
                if st > s:
                    break
            if target is None:
                self.stats.skipped_boundary += 1
                continue
            if segs[target][3]:
                self.stats.skipped_existing += 1
                continue
            by_seg.setdefault(target, []).append((s - segs[target][4], e - segs[target][4], rd, is_name))

        count = 0
        for i, items in by_seg.items():
            holder, kind, txt = segs[i][0], segs[i][1], segs[i][2]
            pieces: list = []
            cur = 0
            for s, e, rd, is_name in items:
                if s > cur:
                    pieces.append(txt[cur:s])
                surface = txt[s:e]
                if is_name:
                    pieces.append((surface, rd))
                else:
                    for part in self._split_okurigana(surface, rd):
                        if isinstance(part, tuple):
                            pieces.append((part[0], part[1] if self.mode == "hiragana" else to_romaji(part[1])))
                        else:
                            pieces.append(part)
                cur = e
            if cur < len(txt):
                pieces.append(txt[cur:])
            count += sum(1 for x in pieces if isinstance(x, tuple))
            _apply(holder, kind, pieces)
        self.stats.annotated += count
        return count


def _apply(holder: etree._Element, kind: str, pieces: list) -> None:
    leading = ""
    elems: list[etree._Element] = []
    for it in pieces:
        if isinstance(it, str):
            if elems:
                elems[-1].tail = (elems[-1].tail or "") + it
            else:
                leading += it
        else:
            ruby = etree.Element(NS + "ruby")
            ruby.text = it[0]
            rt = etree.SubElement(ruby, NS + "rt")
            rt.text = it[1]
            elems.append(ruby)
    if kind == "text":
        holder.text = leading
        for i, e in enumerate(elems):
            holder.insert(i, e)
    else:
        holder.tail = leading
        parent = holder.getparent()
        idx = parent.index(holder)
        for i, e in enumerate(elems):
            parent.insert(idx + 1 + i, e)
