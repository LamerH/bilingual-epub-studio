"""Core pipeline: align chapters/paragraphs, swap in the good Chinese, add romaji, write a clean EPUB."""

from __future__ import annotations

import copy
import logging
import posixpath
import re
from dataclasses import dataclass, field
from pathlib import Path

from lxml import etree

from .align import Grams, align, align_chapters, similarity
from .epubio import Epub, validate
from .ruby import Annotator, is_japanese_p, load_names
from .xmlfix import XHTML_NS, XML_ID, parse_xhtml, serialize_xhtml

log = logging.getLogger("epub-merge")
NS = "{" + XHTML_NS + "}"
P, A_TAG, DIV, BODY = NS + "p", NS + "a", NS + "div", NS + "body"
HEADINGS = {NS + f"h{i}" for i in range(1, 7)}
OPEN_BRACKETS = "「『（(【《“‘"


@dataclass
class Options:
    romaji: bool = True
    extras: bool = True
    min_sim: float = 0.25      # below this a pair is NOT replaced
    low_sim: float = 0.45      # below this a replaced pair is flagged for review
    min_chapter_paragraphs: int = 5
    names_path: str | None = None
    # lines of the good translation that are scanner/uploader credits, not story text
    drop_patterns: tuple[str, ...] = (r"录入|轻之国度|图源|转自|百合会|LKID|扫图|仅供个人学习|禁作商业|更多小说与漫画",)
    anchor_sim: float = 0.3    # neighbours must reach this for a dissimilar 1:1 pair to be trusted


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


def _set_text(p: etree._Element, new: str, original: str) -> None:
    indent = original.startswith("\u3000") and not new.startswith(tuple(OPEN_BRACKETS))
    for ch in list(p):
        p.remove(ch)
    p.text = ("\u3000" if indent else "") + new


def merge(bi_path: str, zh_path: str, out_path: str | None, opts: Options | None = None,
          dry_run: bool = False) -> Result:
    opts = opts or Options()
    bi, zh = Epub.read(bi_path), Epub.read(zh_path)
    result = Result()
    report: dict = {"chapters": [], "normalised_files": [], "extras": [], "romaji": {}}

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

    # ---- 6. romaji ----------------------------------------------------------
    if opts.romaji:
        ann = Annotator(load_names(opts.names_path))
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
        log.info("romaji: %d ruby added, %d existing kept", s.annotated, s.skipped_existing)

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
