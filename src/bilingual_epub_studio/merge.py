"""Core pipeline: swap mode (bilingual base + good translation) and embed mode (flexible base + secondary EPUB)."""

from __future__ import annotations

import copy
import logging
import posixpath
import re
from dataclasses import dataclass, field

from lxml import etree

from .align import (
    Grams,
    align,
    align_chapters,
    align_chapters_multilingual,
    align_multilingual,
    detect_script,
    resolve_pair_mode,
    similarity,
)
from .epubio import Epub, validate
from .ruby import Annotator, is_japanese_p, load_names
from .xmlfix import XHTML_NS, parse_xhtml, serialize_xhtml

log = logging.getLogger("epub-merge")
NS = "{" + XHTML_NS + "}"
EPUB_NS = "http://www.idpf.org/2007/ops"
EPUB_TYPE = "{" + EPUB_NS + "}type"
P, A_TAG, DIV, BODY, HEAD, LINK = NS + "p", NS + "a", NS + "div", NS + "body", NS + "head", NS + "link"
DETAILS, SUMMARY, ASIDE, SECTION = NS + "details", NS + "summary", NS + "aside", NS + "section"
HEADINGS = {NS + f"h{i}" for i in range(1, 7)}
OPEN_BRACKETS = "「『（(【《“‘"
_KANA_RE = re.compile(r"[\u3040-\u309f\u30a0-\u30ff]")
_INLINE_KEEP = {"ruby", "rt", "rp", "rb", "rtc", "em", "strong", "i", "b", "sup", "sub", "br"}
_SKIP_FILE_RE = re.compile(
    r"(^|/)(toc|nav|copyright|colophon|cover|titlepage|newsletter|caution|bookwalker)[^/]*\.x?html?$",
    re.I,
)

BILINGUAL_CSS = """\
/* Bilingual EPUB Studio */
p.bt-src, .bt-src {
  opacity: 0.4;
  margin-block-end: 0.2em;
}
p.bt-src.bt-src-primary, .bt-src.bt-src-primary {
  opacity: 1;
}
p.bt-trans, .bt-trans {
  opacity: 1;
  margin-block-start: 0.15em;
  margin-block-end: 0.9em;
}
details.bt-fold {
  display: block;
  margin-block-start: 0.1em;
  margin-block-end: 0.9em;
}
details.bt-fold > summary.bt-fold-summary {
  font-size: 0.82em;
  opacity: 0.55;
  cursor: pointer;
  text-indent: 0;
  margin-block-end: 0.2em;
  user-select: none;
  -webkit-user-select: none;
}
details.bt-fold > p.bt-trans {
  margin-block-start: 0.2em;
  margin-block-end: 0.25em;
}
a.bt-note-ref {
  display: inline-block;
  font-size: 0.72em;
  vertical-align: 0.02em;
  text-indent: 0;
  margin-inline-start: 0.3em;
  padding: 0.06em 0.28em;
  border: 1px solid currentColor;
  border-radius: 3px;
  opacity: 0.65;
  text-decoration: none;
  line-height: 1.05;
}
section.bt-footnotes {
  margin-block-start: 2em;
  padding-block-start: 0.8em;
  border-top: 1px solid currentColor;
  font-size: 0.88em;
  opacity: 0.85;
}
aside.bt-footnote {
  margin-block-end: 0.5em;
}
"""


@dataclass
class Options:
    mode: str = "swap"             # swap (bilingual core replace) | embed (flexible base + secondary)
    lang_pair: str = "auto"        # auto | ja-zh | en-zh | en-fr | zh-zh | cross
    order: str = "secondary-first" # secondary-first (original above base) | base-first (base above secondary)
    extract_filter: str = "auto"   # auto | all | ja | zh | en | opacity | kobo | css:<pattern>
    display: str = "parallel"      # parallel | popup (EPUB3 noteref+footnote) | details (<details> fold)
    fold_translation: bool = False # legacy alias for display="details"
    fold_label: str = ""           # custom label (default: "译" for popup, "译文" for details)
    ruby: str = "none"             # extra annotation: none | romaji | hiragana (original ruby is always kept)
    extras: bool = True
    min_sim: float = 0.25          # below this a pair is NOT replaced/embedded
    low_sim: float = 0.45          # below this a pair is flagged for review
    min_chapter_paragraphs: int = 5
    names_path: str | None = None
    # lines of the good translation that are scanner/uploader credits, not story text
    drop_patterns: tuple[str, ...] = (
        r"录入|轻之国度|图源|转自|百合会|LKID|扫图|仅供个人学习|禁作商业|更多小说与漫画|轻小说文库|wenku8",
    )
    anchor_sim: float = 0.3        # neighbours must reach this for a dissimilar 1:1 pair to be trusted


@dataclass
class Result:
    report: dict = field(default_factory=dict)
    errors: list[tuple[str, str]] = field(default_factory=list)


def _text(el) -> str:
    return "".join(el.itertext())


def _clean(s: str) -> str:
    return s.replace("\u3000", " ").strip()


def _body(root):
    return root.find(BODY)


def _is_toc(root) -> bool:
    b = _body(root)
    return b is not None and "toc" in (b.get("class") or "")


def _has_opacity_marker(el: etree._Element) -> bool:
    st = (el.get("style") or "").replace(" ", "").lower()
    return "opacity:0." in st


def _is_marked_source_p(p: etree._Element) -> bool:
    return is_japanese_p(p) or _has_opacity_marker(p)


def _bilingual_zh_paragraphs(root) -> list[etree._Element]:
    out = []
    b = _body(root)
    if b is None:
        return out
    for p in b.iter(P):
        if not is_japanese_p(p) and _clean(_text(p)):
            out.append(p)
    return out


def _good_items(root, drop: re.Pattern | None = None) -> list[tuple[str, etree._Element]]:
    b = _body(root)
    items = []
    if b is None:
        return items
    for el in b.iter(P, *HEADINGS):
        t = _clean(_text(el))
        if t and not (drop and el.tag == P and drop.search(t)):
            items.append((t, el))
    return items


def _detect_book_filter(docs: dict[str, etree._Element], spine: list[str], base_script: str) -> str:
    """In auto mode, detect whether the secondary EPUB is bilingual (e.g. koboSpan / opacity:0.4) and pick filter."""
    marked = 0
    unmarked = 0
    kana_p = 0
    plain_p = 0
    for n in spine:
        root = docs.get(n)
        if root is None or _is_toc(root):
            continue
        b = _body(root)
        if b is None:
            continue
        for p in b.iter(P):
            t = _clean(_text(p))
            if not t:
                continue
            if _is_marked_source_p(p):
                marked += 1
            else:
                unmarked += 1
            if _KANA_RE.search(t):
                kana_p += 1
            else:
                plain_p += 1
    total = marked + unmarked
    if total == 0:
        return "all"
    if marked >= 3 and unmarked >= 3 and 0.2 <= marked / total <= 0.8:
        return "kobo_or_opacity" if base_script != "ja" else "non_marked"
    if kana_p >= 3 and plain_p >= 3 and 0.25 <= kana_p / total <= 0.75:
        return "ja" if base_script == "zh" else ("zh" if base_script == "ja" else "all")
    return "all"


def _match_filter(el: etree._Element, text: str, filt: str) -> bool:
    if filt == "all":
        return True
    if filt == "kobo_or_opacity":
        return _is_marked_source_p(el)
    if filt == "non_marked":
        return not _is_marked_source_p(el)
    if filt == "kobo":
        return is_japanese_p(el)
    if filt == "opacity":
        return _has_opacity_marker(el)
    if filt == "ja":
        return _is_marked_source_p(el) or bool(_KANA_RE.search(text))
    if filt == "zh":
        return not _is_marked_source_p(el) and not _KANA_RE.search(text)
    if filt == "en":
        lat = sum(1 for c in text if "A" <= c <= "Z" or "a" <= c <= "z")
        return lat >= max(1, len(text) * 0.35)
    if filt.startswith("css:"):
        needle = filt[4:].strip().lower()
        cls = (el.get("class") or "").lower()
        st = (el.get("style") or "").replace(" ", "").lower()
        return needle in cls or needle in st
    return True


def _extract_items(root: etree._Element, filt: str, drop: re.Pattern | None = None) -> list[tuple[str, etree._Element]]:
    b = _body(root)
    if b is None:
        return []
    out = []
    for el in b.iter(P, *HEADINGS):
        t = _clean(_text(el))
        if not t:
            continue
        if drop and el.tag == P and drop.search(t):
            continue
        if _match_filter(el, t, filt):
            out.append((t, el))
    return out


def _append_clean_inline(src: etree._Element, dst: etree._Element) -> None:
    """Copy inline nodes from src into dst, preserving <ruby>/<rt> and stripping koboSpan/id/opacity."""
    def _add_text(parent: etree._Element, s: str | None) -> None:
        if not s:
            return
        if len(parent) == 0:
            parent.text = (parent.text or "") + s
        else:
            parent[-1].tail = (parent[-1].tail or "") + s

    def _walk(node: etree._Element, target: etree._Element) -> None:
        _add_text(target, node.text)
        for ch in node:
            if not isinstance(ch.tag, str):
                _add_text(target, ch.tail)
                continue
            local = ch.tag.rsplit("}", 1)[-1]
            if local in _INLINE_KEEP:
                new_el = etree.SubElement(target, NS + local)
                if local != "br":
                    _walk(ch, new_el)
                _add_text(target, ch.tail)
            else:
                # Unwrap koboSpan / generic spans while keeping nested ruby & text
                _walk(ch, target)
                _add_text(target, ch.tail)

    _walk(src, dst)


def _add_class(el: etree._Element, cls: str) -> None:
    cur = (el.get("class") or "").split()
    if cls not in cur:
        cur.append(cls)
        el.set("class", " ".join(cur))


def _effective_display(opts: Options) -> str:
    if opts.display in ("popup", "details"):
        return opts.display
    if opts.fold_translation:
        return "details"
    return "parallel"


def _effective_label(opts: Options, disp: str) -> str:
    lbl = (opts.fold_label or "").strip()
    if lbl:
        return lbl
    return "译" if disp == "popup" else "译文"


def _ensure_footnotes_section(root: etree._Element) -> etree._Element:
    body = _body(root)
    nsmap = None if root.nsmap.get("epub") == EPUB_NS else {"epub": EPUB_NS}
    sec = body.find(f"{SECTION}[@class='bt-footnotes']")
    if sec is None:
        sec = etree.SubElement(body, SECTION, nsmap=nsmap)
        sec.set("class", "bt-footnotes")
        sec.set(EPUB_TYPE, "footnotes")
    return sec


def _move_to_popup_footnote(
    root: etree._Element,
    src_el: etree._Element,
    trans_els: etree._Element | list[etree._Element],
    note_num: int,
    label: str = "译",
) -> None:
    """Attach an EPUB3 noteref link to src_el and move trans_els into <aside epub:type='footnote'> at chapter end."""
    els = trans_els if isinstance(trans_els, list) else [trans_els]
    nsmap = None if root.nsmap.get("epub") == EPUB_NS else {"epub": EPUB_NS}
    fn_id = f"bt-fn-{note_num}"
    ref_id = f"bt-ref-{note_num}"

    a = etree.SubElement(src_el, A_TAG, nsmap=nsmap)
    a.set("class", "bt-note-ref")
    a.set(EPUB_TYPE, "noteref")
    a.set("role", "doc-noteref")
    a.set("id", ref_id)
    a.set("href", f"#{fn_id}")
    a.text = label

    sec = _ensure_footnotes_section(root)
    aside = etree.SubElement(sec, ASIDE, nsmap=nsmap)
    aside.set("class", "bt-footnote")
    aside.set(EPUB_TYPE, "footnote")
    aside.set("role", "doc-footnote")
    aside.set("id", fn_id)
    for el in els:
        parent = el.getparent()
        if parent is not None:
            parent.remove(el)
        el.tail = None
        aside.append(el)


def _wrap_in_fold(els_or_el: etree._Element | list[etree._Element], label: str = "译文") -> etree._Element:
    """Wrap one or more paragraph elements inside a native HTML5 <details class='bt-fold'> collapsible block."""
    els = els_or_el if isinstance(els_or_el, list) else [els_or_el]
    first = els[0]
    parent = first.getparent()
    if parent is None:
        return first
    idx = parent.index(first)
    det = etree.Element(DETAILS)
    det.set("class", "bt-fold")
    summ = etree.SubElement(det, SUMMARY)
    summ.set("class", "bt-fold-summary")
    summ.text = label.strip() or "译文"
    det.tail = els[-1].tail
    for el in els:
        p = el.getparent()
        if p is not None:
            p.remove(el)
        el.tail = None
        det.append(el)
    parent.insert(idx, det)
    return det


def _group_logical_chapters(
    ep: Epub,
    docs: dict[str, etree._Element],
    spine: list[str],
    filt: str,
    drop: re.Pattern | None,
    min_paras: int,
    count_p_only: bool = True,
) -> list[tuple[list[str], list[tuple[str, etree._Element, str]]]]:
    """Group illustration-split spine files into logical chapters using TOC boundaries."""
    starts = ep.toc_starts()
    use_toc = len(starts) >= 3
    groups: list[tuple[list[str], list[tuple[str, etree._Element, str]]]] = []
    cur_files: list[str] = []
    cur_items: list[tuple[str, etree._Element, str]] = []

    def _flush() -> None:
        nonlocal cur_files, cur_items
        if cur_items:
            groups.append((cur_files, cur_items))
            cur_files, cur_items = [], []

    for n in spine:
        root = docs.get(n)
        if root is None:
            continue
        if _SKIP_FILE_RE.search(n) or _is_toc(root):
            _flush()
            continue
        items = _extract_items(root, filt, drop)
        if not items:
            # Pure illustration / divider page: keep current logical chapter open
            continue
        if (not use_toc or n in starts) and cur_items:
            _flush()
        cur_files.append(n)
        cur_items.extend((t, e, n) for t, e in items)
    _flush()

    out = []
    for fs, its in groups:
        cnt = sum(1 for _, e, _ in its if e.tag == P) if count_p_only else len(its)
        if cnt >= min_paras:
            out.append((fs, its))
    return out


def _inject_stylesheet(ep: Epub, docs: dict[str, etree._Element], modified_files: set[str]) -> None:
    if not modified_files:
        return
    opf_path = ep.opf_path
    opf_dir = posixpath.dirname(opf_path)
    css_path = posixpath.normpath(posixpath.join(opf_dir, "bilingual-studio.css"))
    ep.files[css_path] = BILINGUAL_CSS.encode("utf-8")

    opf = etree.fromstring(ep.files[opf_path])
    ons = "{http://www.idpf.org/2007/opf}"
    manifest = opf.find(ons + "manifest")
    if manifest is not None:
        css_href = posixpath.relpath(css_path, opf_dir)
        if not any(i.get("href") == css_href for i in manifest):
            item = etree.Element(ons + "item", id="bilingual-studio-css", href=css_href)
            item.set("media-type", "text/css")
            manifest.append(item)
            ep.files[opf_path] = etree.tostring(opf, encoding="utf-8", xml_declaration=True)

    for n in modified_files:
        root = docs.get(n)
        if root is None:
            continue
        head = root.find(HEAD)
        if head is None:
            continue
        rel = posixpath.relpath(css_path, posixpath.dirname(n))
        if not any(l.get("href") == rel for l in head.iter(LINK)):
            lnk = etree.SubElement(head, LINK, rel="stylesheet", type="text/css", href=rel)
            lnk.tail = "\n"


def _set_text(p: etree._Element, new: str, original: str) -> None:
    indent = original.startswith("\u3000") and not new.startswith(tuple(OPEN_BRACKETS))
    for ch in list(p):
        p.remove(ch)
    p.text = ("\u3000" if indent else "") + new


def merge(bi_path: str, zh_path: str, out_path: str | None, opts: Options | None = None,
          dry_run: bool = False) -> Result:
    opts = opts or Options()
    if opts.mode == "embed":
        return _merge_embed(bi_path, zh_path, out_path, opts, dry_run=dry_run)
    return _merge_swap(bi_path, zh_path, out_path, opts, dry_run=dry_run)


def _merge_embed(base_path: str, sec_path: str, out_path: str | None, opts: Options,
                 dry_run: bool = False) -> Result:
    """Embed aligned paragraphs from Secondary EPUB into Base EPUB, preserving Base layout/images/extras."""
    base, sec = Epub.read(base_path), Epub.read(sec_path)
    result = Result()
    eff_display = _effective_display(opts)
    eff_label = _effective_label(opts, eff_display)
    is_hidden_trans = eff_display in ("popup", "details")
    report: dict = {
        "mode": "embed",
        "order": opts.order,
        "display": eff_display,
        "fold_translation": eff_display == "details",
        "chapters": [],
        "normalised_files": [],
        "extras": [],
        "romaji": {},
    }

    # 1. Tolerant parse of every XHTML in Base & Secondary
    base_docs: dict[str, etree._Element] = {}
    for name, data in base.files.items():
        if name.lower().endswith((".xhtml", ".html", ".htm")):
            pr = parse_xhtml(data)
            base_docs[name] = pr.root
            if pr.notes:
                report["normalised_files"].append({"file": name, "fixes": pr.notes})
                log.info("repaired base %s: %s", name, "; ".join(pr.notes))

    sec_spine = [n for n in sec.spine_paths() if n in sec.files and n.lower().endswith((".xhtml", ".html", ".htm"))]
    sec_docs = {n: parse_xhtml(sec.files[n]).root for n in sec_spine}

    # 2. Extract base logical chapters (grouping illustration-split spine files via TOC)
    drop = re.compile("|".join(opts.drop_patterns)) if opts.drop_patterns else None
    base_spine = [n for n in base.spine_paths() if n in base_docs]
    base_chs = _group_logical_chapters(base, base_docs, base_spine, "all", drop, opts.min_chapter_paragraphs, True)

    base_sample = [t for _, items in base_chs[:3] for t, _, _ in items[:40]]
    base_script = detect_script(base_sample)

    # 3. Extract secondary logical chapters with noise filtering
    eff_filter = opts.extract_filter
    if eff_filter == "auto":
        eff_filter = _detect_book_filter(sec_docs, sec_spine, base_script)
    report["extract_filter"] = eff_filter
    sec_chs = _group_logical_chapters(sec, sec_docs, sec_spine, eff_filter, drop, opts.min_chapter_paragraphs, False)

    sec_sample = [t for _, items in sec_chs[:3] for t, _, _ in items[:40]]
    resolved_pair = resolve_pair_mode(base_sample, sec_sample, opts.lang_pair)
    report["lang_pair_resolved"] = resolved_pair

    # 4. Align chapters
    matches = align_chapters_multilingual(
        [[t for t, _, _ in items] for _, items in base_chs],
        [[t for t, _, _ in items] for _, items in sec_chs],
        mode=resolved_pair,
    )
    matched_base = {a for a, _, _ in matches}
    for i, (fs, _) in enumerate(base_chs):
        if i not in matched_base:
            report["chapters"].append({"base_file": fs[0], "base_files": fs, "status": "kept_base_only"})

    # 5. Paragraph alignment + injection
    total_embedded = total_flagged = 0
    modified_files: set[str] = set()
    note_counters: dict[str, int] = {}
    for ai, bj, csim in matches:
        base_files, base_items = base_chs[ai]
        sec_files, sec_items = sec_chs[bj]
        base_name = base_files[0]
        sec_name = sec_files[0]
        a_texts = [t for t, _, _ in base_items]
        b_texts = [t for t, _, _ in sec_items]
        pairs = align_multilingual(a_texts, b_texts, mode=resolved_pair)
        ch = {
            "base_file": base_name,
            "base_files": base_files,
            "secondary_file": sec_name,
            "secondary_files": sec_files,
            "chapter_similarity": round(csim, 3),
            "base_paragraphs": len(a_texts),
            "secondary_paragraphs": len(b_texts),
            "embedded": 0,
            "skipped": [],
            "review": [],
        }

        def trusted(k: int) -> bool:
            q = pairs[k]
            return len(q.a) == 1 and len(q.b) == 1 and q.sim >= opts.anchor_sim

        for k, pr in enumerate(pairs):
            anchored = (
                pr.a and pr.b and len(pr.a) == 1 and len(pr.b) == 1
                and k > 0 and k + 1 < len(pairs) and trusted(k - 1) and trusted(k + 1)
            )
            if not pr.a or not pr.b:
                if pr.a and not pr.b:
                    ch["skipped"].append({
                        "kind": "unmatched_base",
                        "sim": 0.0,
                        "base": " | ".join(a_texts[i] for i in pr.a)[:120],
                        "secondary": "",
                    })
                continue
            if pr.sim < opts.min_sim and not anchored:
                ch["skipped"].append({
                    "sim": round(pr.sim, 3),
                    "base": " | ".join(a_texts[i] for i in pr.a)[:120],
                    "secondary": " | ".join(b_texts[j] for j in pr.b)[:120],
                })
                continue

            anchor_el = base_items[pr.a[0]][1]
            anchor_file = base_items[pr.a[0]][2]
            parent = anchor_el.getparent()
            if parent is None:
                continue

            # Build clean secondary element (preserving <ruby>/<rt>)
            sec_p = etree.Element(P)
            if opts.order == "secondary-first":
                sec_p.set("class", "bt-src bt-src-primary" if is_hidden_trans else "bt-src")
            else:
                sec_p.set("class", "bt-trans")
            for idx_b, j in enumerate(pr.b):
                if idx_b > 0:
                    if len(sec_p) == 0:
                        sec_p.text = (sec_p.text or "") + " "
                    else:
                        sec_p[-1].tail = (sec_p[-1].tail or "") + " "
                _append_clean_inline(sec_items[j][1], sec_p)

            same_file_a_els = [base_items[i][1] for i in pr.a if base_items[i][2] == anchor_file]
            pos = parent.index(anchor_el)
            if opts.order == "secondary-first":
                parent.insert(pos, sec_p)
                for el in same_file_a_els:
                    _add_class(el, "bt-trans")
                p_trans_els = [el for el in same_file_a_els if el.tag == P]
                if p_trans_els:
                    if eff_display == "details":
                        _wrap_in_fold(p_trans_els, eff_label)
                    elif eff_display == "popup":
                        note_counters[anchor_file] = note_counters.get(anchor_file, 0) + 1
                        _move_to_popup_footnote(base_docs[anchor_file], sec_p, p_trans_els, note_counters[anchor_file], eff_label)
            else:
                for el in same_file_a_els:
                    _add_class(el, "bt-src")
                    if is_hidden_trans:
                        _add_class(el, "bt-src-primary")
                last_el = same_file_a_els[-1]
                last_parent = last_el.getparent()
                if last_parent is not None:
                    last_parent.insert(last_parent.index(last_el) + 1, sec_p)
                else:
                    parent.insert(pos + 1, sec_p)
                if eff_display == "details":
                    _wrap_in_fold(sec_p, eff_label)
                elif eff_display == "popup":
                    note_counters[anchor_file] = note_counters.get(anchor_file, 0) + 1
                    _move_to_popup_footnote(base_docs[anchor_file], last_el, sec_p, note_counters[anchor_file], eff_label)

            modified_files.add(anchor_file)
            ch["embedded"] += 1
            # In cross-lingual modes (e.g. EN-ZH), 2:1 / 3:1 merges are common; only flag low-confidence merges
            merge_thresh = 0.55 if resolved_pair == "cross" else 1.01
            is_low = pr.sim < (merge_thresh if len(pr.a) != len(pr.b) else opts.low_sim)
            if is_low:
                ch["review"].append({
                    "sim": round(pr.sim, 3),
                    "shape": f"{len(pr.a)}:{len(pr.b)}",
                    "base": " | ".join(a_texts[i] for i in pr.a)[:120],
                    "secondary": " | ".join(b_texts[j] for j in pr.b)[:120],
                })
        total_embedded += ch["embedded"]
        total_flagged += len(ch["review"]) + len(ch["skipped"])
        report["chapters"].append(ch)
        log.info("%s <- %s  sim=%.2f embedded=%d review=%d skipped=%d",
                 base_name, sec_name, csim, ch["embedded"], len(ch["review"]), len(ch["skipped"]))

    report["summary"] = {"paragraphs_replaced": total_embedded, "paragraphs_embedded": total_embedded, "flagged": total_flagged}

    # 6. Inject CSS
    _inject_stylesheet(base, base_docs, modified_files)

    # 7. Optional extra ruby (default none)
    if opts.ruby != "none":
        ann = Annotator(load_names(opts.names_path), mode=opts.ruby)
        for n in modified_files:
            b = _body(base_docs[n])
            if b is None:
                continue
            for p in b.iter(P):
                if "bt-src" in (p.get("class") or "").split() and _KANA_RE.search(_text(p)):
                    ann.annotate(p)
        s = ann.stats
        report["romaji"] = {"ruby_added": s.annotated, "kept_existing_ruby": s.skipped_existing}

    # 8. Serialize + strict XML validation
    for n, root in base_docs.items():
        base.files[n] = serialize_xhtml(root)
    result.errors = validate(base)
    report["validation_errors"] = [{"file": f, "error": e} for f, e in result.errors]
    result.report = report
    if out_path and not dry_run:
        base.write(out_path)
    return result


def _merge_swap(bi_path: str, zh_path: str, out_path: str | None, opts: Options,
                dry_run: bool = False) -> Result:
    bi, zh = Epub.read(bi_path), Epub.read(zh_path)
    result = Result()
    eff_display = _effective_display(opts)
    eff_label = _effective_label(opts, eff_display)
    report: dict = {"mode": "swap", "display": eff_display, "fold_translation": eff_display == "details", "chapters": [], "normalised_files": [], "extras": [], "romaji": {}}

    # ---- 1. tolerant parse of every XHTML in the bilingual book -------------
    docs: dict[str, etree._Element] = {}
    for name, data in bi.files.items():
        if name.lower().endswith((".xhtml", ".html", ".htm")):
            pr = parse_xhtml(data)
            docs[name] = pr.root
            if pr.notes:
                report["normalised_files"].append({"file": name, "fixes": pr.notes})
                log.info("repaired %s: %s", name, "; ".join(pr.notes))

    zh_docs = {n: parse_xhtml(zh.files[n]).root for n in zh.spine_paths()
               if n in zh.files and n.lower().endswith((".xhtml", ".html"))}

    # ---- 2. chapter lists ---------------------------------------------------
    bi_spine = [n for n in bi.spine_paths() if n in docs]
    bi_chs = [(n, _bilingual_zh_paragraphs(docs[n])) for n in bi_spine if not _is_toc(docs[n])]
    bi_chs = [(n, ps) for n, ps in bi_chs if len(ps) >= opts.min_chapter_paragraphs]
    drop = re.compile("|".join(opts.drop_patterns)) if opts.drop_patterns else None
    zh_chs = []
    for n, root in zh_docs.items():
        items = _good_items(root, drop)
        if sum(1 for _, e in items if e.tag == P) >= opts.min_chapter_paragraphs:
            zh_chs.append((n, items))

    matches = align_chapters([[_clean(_text(p)) for p in ps] for _, ps in bi_chs],
                             [[t for t, _ in it] for _, it in zh_chs])
    matched_bi = {a for a, _, _ in matches}
    matched_zh = {b for _, b, _ in matches}
    for i, (n, _) in enumerate(bi_chs):
        if i not in matched_bi:
            log.warning("bilingual chapter not matched, left untouched: %s", n)
            report["chapters"].append({"bilingual_file": n, "status": "unmatched"})

    # ---- 3. paragraph alignment + replacement ------------------------------
    total_replaced = total_flagged = 0
    modified_files: set[str] = set()
    for ai, bj, csim in matches:
        bi_name, bi_ps = bi_chs[ai]
        zh_name, zh_items = zh_chs[bj]
        a_texts = [_clean(_text(p)) for p in bi_ps]
        b_texts = [t for t, _ in zh_items]
        nomerge = frozenset(k for k, (_, e) in enumerate(zh_items) if e.tag in HEADINGS)
        pairs = align(a_texts, b_texts, b_nomerge=nomerge)
        ch = {"bilingual_file": bi_name, "good_file": zh_name, "chapter_similarity": round(csim, 3),
              "bilingual_paragraphs": len(a_texts), "good_paragraphs": len(b_texts),
              "replaced": 0, "kept_original": [], "review": []}
        def trusted(k: int) -> bool:
            q = pairs[k]
            return len(q.a) == 1 and len(q.b) == 1 and q.sim >= opts.anchor_sim
        note_counter = 0
        for k, pr in enumerate(pairs):
            anchored = (pr.a and pr.b and len(pr.a) == 1 and len(pr.b) == 1
                        and k > 0 and k + 1 < len(pairs) and trusted(k - 1) and trusted(k + 1))
            if not pr.a:
                ch["kept_original"].append({"kind": "good_only", "good": " | ".join(b_texts[j] for j in pr.b)[:120]})
                continue
            if not pr.b:
                ch["kept_original"].append({"kind": "bilingual_only", "bilingual": " | ".join(a_texts[i] for i in pr.a)[:120]})
                continue
            if pr.sim < opts.min_sim and not anchored:
                ch["kept_original"].append({
                    "kind": "low_similarity", "sim": round(pr.sim, 3),
                    "bilingual": " | ".join(a_texts[i] for i in pr.a)[:120],
                    "good": " | ".join(b_texts[j] for j in pr.b)[:120]})
                continue
            new = "".join(b_texts[j] for j in pr.b)
            first = bi_ps[pr.a[0]]
            original = _text(first)
            _set_text(first, new, original)
            if eff_display == "details":
                _add_class(first, "bt-trans")
                _wrap_in_fold(first, eff_label)
                modified_files.add(bi_name)
            elif eff_display == "popup":
                prev = first.getprevious()
                if prev is not None and prev.tag == P and is_japanese_p(prev):
                    # Remove faded inline opacity:0.4 on the Japanese source when translation is in popup
                    st = prev.get("style") or ""
                    if "opacity" in st.lower():
                        new_st = re.sub(r"opacity\s*:\s*[^;]+;?", "", st, flags=re.I).strip()
                        if new_st:
                            prev.set("style", new_st)
                        else:
                            del prev.attrib["style"]
                    _add_class(first, "bt-trans")
                    note_counter += 1
                    _move_to_popup_footnote(docs[bi_name], prev, first, note_counter, eff_label)
                    modified_files.add(bi_name)
            for i in pr.a[1:]:  # split paragraph in the old translation: blank the extras
                for c in list(bi_ps[i]):
                    bi_ps[i].remove(c)
                bi_ps[i].text = ""
            ch["replaced"] += 1
            if pr.sim < opts.low_sim or len(pr.a) != len(pr.b):
                ch["review"].append({"sim": round(pr.sim, 3), "shape": f"{len(pr.a)}:{len(pr.b)}",
                                     "old": " | ".join(a_texts[i] for i in pr.a)[:120], "new": new[:120]})
        total_replaced += ch["replaced"]
        total_flagged += len(ch["review"]) + len(ch["kept_original"])
        report["chapters"].append(ch)
        log.info("%s <- %s  sim=%.2f replaced=%d review=%d kept=%d", bi_name, zh_name, csim,
                 ch["replaced"], len(ch["review"]), len(ch["kept_original"]))
    report["summary"] = {"paragraphs_replaced": total_replaced, "flagged": total_flagged}

    if eff_display in ("details", "popup") and modified_files:
        _inject_stylesheet(bi, docs, modified_files)

    # ---- 4. table-of-contents page: swap titles ----------------------------
    all_headings = [(t, Grams(t)) for _, root in zh_docs.items() for t, _ in
                    [(h, None) for h in [_clean(_text(e)) for e in root.iter(*HEADINGS)] if h]]
    for n, root in docs.items():
        if not _is_toc(root):
            continue
        for jp in [p for p in root.iter(P) if is_japanese_p(p)]:
            zp = jp.getnext()
            if zp is None or zp.tag != P or is_japanese_p(zp) or not _clean(_text(zp)):
                continue
            g = Grams(_text(zp))
            best = max(all_headings, key=lambda h: similarity(g, h[1]), default=None)
            if best and similarity(g, best[1]) >= 0.45:
                _set_text(zp, best[0], _text(zp))

    # ---- 5. extras (zh chapters with no counterpart) -------------------------
    if opts.extras and matches:
        last_bi = bi_chs[max(a for a, _, _ in matches)][0]
        _append_extras(bi, docs, last_bi, [zh_chs[j] for j in range(len(zh_chs)) if j not in matched_zh],
                       report)

    # ---- 6. optional ruby ---------------------------------------------------
    if opts.ruby != "none":
        ann = Annotator(load_names(opts.names_path), mode=opts.ruby)
        for n, root in docs.items():
            b = _body(root)
            if b is None:
                continue
            for p in [p for p in b.iter(P) if is_japanese_p(p)]:
                ann.annotate(p)
        s = ann.stats
        report["romaji"] = {"ruby_added": s.annotated, "kept_existing_ruby": s.skipped_existing,
                            "no_reading": s.skipped_noreading, "crossed_markup_boundary": s.skipped_boundary,
                            "unknown_words": dict(sorted(s.unknown.items(), key=lambda kv: -kv[1])[:50])}
        log.info("ruby (%s): %d added, %d existing kept", opts.ruby, s.annotated, s.skipped_existing)

    # ---- 7. write normalised files + strict validation -----------------------
    for n, root in docs.items():
        bi.files[n] = serialize_xhtml(root)
    result.errors = validate(bi)
    report["validation_errors"] = [{"file": f, "error": e} for f, e in result.errors]
    result.report = report
    if out_path and not dry_run:
        bi.write(out_path)
    return result


# ---------------------------------------------------------------------------
def _append_extras(bi: Epub, docs, after_file: str, extras, report) -> None:
    if not extras:
        return
    opf_path = bi.opf_path
    opf_dir = posixpath.dirname(opf_path)
    opf = etree.fromstring(bi.files[opf_path])
    ons = "{http://www.idpf.org/2007/opf}"
    manifest, spine = opf.find(ons + "manifest"), opf.find(ons + "spine")
    after_href = posixpath.relpath(after_file, opf_dir)
    after_id = next(i.get("id") for i in manifest if i.get("href") == after_href)
    spine_ref = next(r for r in spine if r.get("idref") == after_id)
    folder = posixpath.dirname(after_file)
    insert_pos = list(spine).index(spine_ref) + 1
    added: list[tuple[str, str, str]] = []  # path, title, anchor

    for k, (zname, items) in enumerate(extras, 1):
        title = next((t for t, e in items if e.tag in HEADINGS), f"Extra {k}")
        path = posixpath.join(folder, f"x-{k:03d}.xhtml")
        anchor = f"extra-{k:03d}"
        root = etree.fromstring(
            f'<html xmlns="{XHTML_NS}" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="zh" class="vrtl">'
            '<head><meta charset="UTF-8"/><title></title>'
            '<link rel="stylesheet" type="text/css" href="../style/book-style.css"/></head>'
            '<body class="p-text"><div class="main"><p><br/></p><div class="start-3em"><p class="font-1em30"></p></div>'
            '<p><br/></p><p><br/></p></div></body></html>')
        root.find(f"{NS}head/{NS}title").text = title
        tp = root.find(f".//{NS}div[@class='start-3em']/{NS}p")
        tp.set("id", anchor)
        tp.text = title
        main = root.find(f".//{NS}div[@class='main']")
        heading_seen = False
        for t, e in items:
            if e.tag in HEADINGS and not heading_seen:
                heading_seen = True
                continue
            p = etree.SubElement(main, P)
            p.text = ("\u3000" if not t.startswith(tuple(OPEN_BRACKETS)) else "") + t
        docs[path] = root
        bi.files[path] = b""  # placeholder, serialised later
        item = etree.Element(ons + "item", id=f"x-{k:03d}", href=posixpath.relpath(path, opf_dir))
        item.set("media-type", "application/xhtml+xml")
        manifest.append(item)
        spine.insert(insert_pos, etree.Element(ons + "itemref", idref=item.get("id"), linear="yes"))
        insert_pos += 1
        added.append((path, title, anchor))
        report["extras"].append({"title": title, "source": zname, "file": path, "paragraphs": len(items)})
    bi.files[opf_path] = etree.tostring(opf, encoding="utf-8", xml_declaration=True)

    # nav document (EPUB3) and NCX
    nav_item = next((i for i in manifest if "nav" in (i.get("properties") or "").split()), None)
    if nav_item is not None:
        npath = posixpath.normpath(posixpath.join(opf_dir, nav_item.get("href")))
        nroot = docs.get(npath)
        if nroot is not None:
            nav = next((n for n in nroot.iter(NS + "nav") if "toc" in (n.get("{http://www.idpf.org/2007/ops}type") or "")), None)
            if nav is not None:
                lis = list(nav.iter(NS + "li"))
                ref = next((li for li in lis if posixpath.basename(after_file) in
                            (li.find(A_TAG).get("href") if li.find(A_TAG) is not None else "")), None)
                if ref is not None:
                    parent = ref.getparent()
                    pos = list(parent).index(ref) + 1
                    for path, title, anchor in added:
                        li = etree.Element(NS + "li")
                        a = etree.SubElement(li, A_TAG, href=posixpath.relpath(path, posixpath.dirname(npath)) + "#" + anchor)
                        a.text = title
                        parent.insert(pos, li)
                        pos += 1
    ncx_item = next((i for i in manifest if i.get("media-type") == "application/x-dtbncx+xml"), None)
    if ncx_item is not None:
        cpath = posixpath.normpath(posixpath.join(opf_dir, ncx_item.get("href")))
        ncx = etree.fromstring(bi.files[cpath])
        nn = "{http://www.daisy.org/z3986/2005/ncx/}"
        nm = ncx.find(nn + "navMap")
        pts = list(nm.iter(nn + "navPoint"))
        ref = next((p for p in pts if posixpath.basename(after_file) in p.find(nn + "content").get("src")), None)
        if ref is not None:
            pos = list(nm).index(ref) + 1
            for k, (path, title, anchor) in enumerate(added, 1):
                np_ = copy.deepcopy(ref)
                np_.set("id", f"num_x{k}")
                np_.find(f"{nn}navLabel/{nn}text").text = title
                np_.find(nn + "content").set("src", posixpath.relpath(path, posixpath.dirname(cpath)) + "#" + anchor)
                nm.insert(pos, np_)
                pos += 1
            for order, p in enumerate(nm.iter(nn + "navPoint"), 1):
                p.set("playOrder", str(order))
            bi.files[cpath] = etree.tostring(ncx, encoding="utf-8", xml_declaration=True)

    # contents page: append lines for extras
    for n, root in docs.items():
        if _is_toc(root):
            holder = next((d for d in root.iter(DIV) if "font-1em10" in (d.get("class") or "")), None)
            if holder is not None:
                for path, title, anchor in added:
                    p = etree.SubElement(holder, P)
                    a = etree.SubElement(p, A_TAG, href=posixpath.relpath(path, posixpath.dirname(n)) + "#" + anchor)
                    a.text = title
