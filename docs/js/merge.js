/**
 * Browser-side EPUB merge engine (mirrors src/bilingual_epub_studio/merge.py).
 * Two-stage workflow for interactive visual review:
 *   1. analyzeMerge(baseBuf, secBuf, opts, onProgress) -> session (with editable decisions & flagged items)
 *   2. buildFromSession(session, onProgress) -> { bytes, report, errors }
 */

import {
  Epub,
  posixBasename,
  posixDirname,
  posixJoin,
  posixRelpath,
  validateEpub,
} from './epub.js';
import {
  Grams,
  alignChaptersMultilingual,
  alignMultilingual,
  detectScript,
  resolvePairMode,
  similarity,
} from './align.js';
import {
  XHTML_NS,
  parseXhtml,
  parseXml,
  serializeXhtml,
  serializeXml,
} from './xmlfix.js';

const EPUB_NS = 'http://www.idpf.org/2007/ops';
const HEADINGS = new Set(['h1', 'h2', 'h3', 'h4', 'h5', 'h6']);
const INLINE_KEEP = new Set(['ruby', 'rt', 'rp', 'rb', 'rtc', 'em', 'strong', 'i', 'b', 'sup', 'sub', 'br']);
const OPEN_BRACKETS = new Set(['「', '『', '（', '(', '【', '《', '“', '‘']);
const RE_KANA = /[\u3040-\u309f\u30a0-\u30ff]/;
const DEFAULT_DROP_RE = /录入|轻之国度|图源|转自|百合会|LKID|扫图|仅供个人学习|禁作商业|更多小说与漫画|轻小说文库|wenku8/;
const SKIP_FILE_RE = /(^|\/)(toc|nav|copyright|colophon|cover|titlepage|newsletter|caution|bookwalker)[^/]*\.x?html?$/i;
const enc = new TextEncoder();

export const BILINGUAL_CSS = `/* Bilingual EPUB Studio */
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
`;

const tick = () => new Promise((r) => setTimeout(r, 0));

function cleanText(s) {
  return (s || '').replace(/\u3000/g, ' ').trim();
}

function getBody(doc) {
  return doc.getElementsByTagNameNS(XHTML_NS, 'body')[0] || doc.getElementsByTagName('body')[0] || null;
}

function isToc(doc) {
  const b = getBody(doc);
  return !!(b && (b.getAttribute('class') || '').includes('toc'));
}

function isKoboJapaneseP(el) {
  const spans = el.getElementsByTagName('*');
  for (let i = 0; i < spans.length; i++) {
    const cls = (spans[i].getAttribute('class') || '').split(/\s+/);
    if (cls.includes('koboSpan')) return true;
  }
  return false;
}

function hasOpacityMarker(el) {
  const st = (el.getAttribute('style') || '').replace(/\s+/g, '').toLowerCase();
  return st.includes('opacity:0.');
}

function isMarkedSourceP(el) {
  return isKoboJapaneseP(el) || hasOpacityMarker(el);
}

function collectBlocks(doc) {
  const b = getBody(doc);
  if (!b) return [];
  const out = [];
  const walker = doc.createTreeWalker(b, NodeFilter.SHOW_ELEMENT);
  let node = walker.nextNode();
  while (node) {
    const local = (node.localName || '').toLowerCase();
    if (local === 'p' || HEADINGS.has(local)) {
      out.push(node);
    }
    node = walker.nextNode();
  }
  return out;
}

function detectBookFilter(docs, spine, baseScript) {
  let marked = 0, unmarked = 0, kanaP = 0, plainP = 0;
  for (const n of spine) {
    const doc = docs.get(n);
    if (!doc || isToc(doc)) continue;
    for (const el of collectBlocks(doc)) {
      if ((el.localName || '').toLowerCase() !== 'p') continue;
      const t = cleanText(el.textContent);
      if (!t) continue;
      if (isMarkedSourceP(el)) marked++;
      else unmarked++;
      if (RE_KANA.test(t)) kanaP++;
      else plainP++;
    }
  }
  const total = marked + unmarked;
  if (!total) return 'all';
  if (marked >= 3 && unmarked >= 3 && marked / total >= 0.2 && marked / total <= 0.8) {
    return baseScript !== 'ja' ? 'kobo_or_opacity' : 'non_marked';
  }
  if (kanaP >= 3 && plainP >= 3 && kanaP / total >= 0.25 && kanaP / total <= 0.75) {
    return baseScript === 'zh' ? 'ja' : (baseScript === 'ja' ? 'zh' : 'all');
  }
  return 'all';
}

function matchFilter(el, text, filt) {
  if (filt === 'all') return true;
  if (filt === 'kobo_or_opacity') return isMarkedSourceP(el);
  if (filt === 'non_marked') return !isMarkedSourceP(el);
  if (filt === 'kobo') return isKoboJapaneseP(el);
  if (filt === 'opacity') return hasOpacityMarker(el);
  if (filt === 'ja') return isMarkedSourceP(el) || RE_KANA.test(text);
  if (filt === 'zh') return !isMarkedSourceP(el) && !RE_KANA.test(text);
  if (filt === 'en') {
    const lat = (text.match(/[A-Za-z]/g) || []).length;
    return lat >= Math.max(1, text.length * 0.35);
  }
  if (filt.startsWith('css:')) {
    const needle = filt.slice(4).trim().toLowerCase();
    const cls = (el.getAttribute('class') || '').toLowerCase();
    const st = (el.getAttribute('style') || '').replace(/\s+/g, '').toLowerCase();
    return cls.includes(needle) || st.includes(needle);
  }
  return true;
}

function extractItems(doc, filt, dropRe = DEFAULT_DROP_RE) {
  const out = [];
  for (const el of collectBlocks(doc)) {
    const t = cleanText(el.textContent);
    if (!t) continue;
    const isP = (el.localName || '').toLowerCase() === 'p';
    if (dropRe && isP && dropRe.test(t)) continue;
    if (matchFilter(el, t, filt)) out.push({ text: t, el, isHeading: !isP });
  }
  return out;
}

/**
 * Copy inline nodes from srcEl into dstEl (in dstDoc), preserving <ruby>/<rt> and stripping koboSpan/id/opacity.
 */
function appendCleanInline(srcEl, dstEl, dstDoc) {
  function walk(node, target) {
    for (const ch of node.childNodes) {
      if (ch.nodeType === Node.TEXT_NODE) {
        if (ch.nodeValue) target.appendChild(dstDoc.createTextNode(ch.nodeValue));
      } else if (ch.nodeType === Node.ELEMENT_NODE) {
        const local = (ch.localName || '').toLowerCase();
        if (INLINE_KEEP.has(local)) {
          const ne = dstDoc.createElementNS(XHTML_NS, local);
          if (local !== 'br') walk(ch, ne);
          target.appendChild(ne);
        } else {
          walk(ch, target);
        }
      }
    }
  }
  walk(srcEl, dstEl);
}

function addClass(el, cls) {
  const cur = (el.getAttribute('class') || '').split(/\s+/).filter(Boolean);
  if (!cur.includes(cls)) {
    cur.push(cls);
    el.setAttribute('class', cur.join(' '));
  }
}

function effectiveDisplay(cfg) {
  if (cfg.display === 'popup' || cfg.display === 'details') return cfg.display;
  if (cfg.foldTranslation) return 'details';
  return 'parallel';
}

function effectiveLabel(cfg, disp) {
  const lbl = (cfg.foldLabel || '').trim();
  if (lbl) return lbl;
  return disp === 'popup' ? '译' : '译文';
}

function ensureEpubNamespace(doc) {
  const html = doc.documentElement;
  if (html && !html.getAttribute('xmlns:epub')) {
    html.setAttributeNS('http://www.w3.org/2000/xmlns/', 'xmlns:epub', EPUB_NS);
  }
}

function ensureFootnotesSection(doc) {
  ensureEpubNamespace(doc);
  const body = getBody(doc);
  let sec = body.querySelector('section.bt-footnotes');
  if (!sec) {
    sec = doc.createElementNS(XHTML_NS, 'section');
    sec.setAttribute('class', 'bt-footnotes');
    sec.setAttributeNS(EPUB_NS, 'epub:type', 'footnotes');
    body.appendChild(sec);
  }
  return sec;
}

function moveToPopupFootnote(doc, srcEl, transElsOrEl, noteNum, label = '译') {
  const els = Array.isArray(transElsOrEl) ? transElsOrEl : [transElsOrEl];
  ensureEpubNamespace(doc);
  const fnId = `bt-fn-${noteNum}`;
  const refId = `bt-ref-${noteNum}`;

  const a = doc.createElementNS(XHTML_NS, 'a');
  a.setAttribute('class', 'bt-note-ref');
  a.setAttributeNS(EPUB_NS, 'epub:type', 'noteref');
  a.setAttribute('role', 'doc-noteref');
  a.setAttribute('id', refId);
  a.setAttribute('href', `#${fnId}`);
  a.textContent = label;
  srcEl.appendChild(a);

  const sec = ensureFootnotesSection(doc);
  const aside = doc.createElementNS(XHTML_NS, 'aside');
  aside.setAttribute('class', 'bt-footnote');
  aside.setAttributeNS(EPUB_NS, 'epub:type', 'footnote');
  aside.setAttribute('role', 'doc-footnote');
  aside.setAttribute('id', fnId);
  for (const el of els) {
    if (el.parentNode) el.parentNode.removeChild(el);
    aside.appendChild(el);
  }
  sec.appendChild(aside);
}

function wrapInFold(elsOrEl, doc, label = '译文') {
  const els = Array.isArray(elsOrEl) ? elsOrEl : [elsOrEl];
  const first = els[0];
  const parent = first?.parentNode;
  if (!parent) return first;
  const det = doc.createElementNS(XHTML_NS, 'details');
  det.setAttribute('class', 'bt-fold');
  const summ = doc.createElementNS(XHTML_NS, 'summary');
  summ.setAttribute('class', 'bt-fold-summary');
  summ.textContent = (label || '').trim() || '译文';
  parent.replaceChild(det, first);
  det.appendChild(summ);
  det.appendChild(first);
  for (let i = 1; i < els.length; i++) {
    const el = els[i];
    if (el.parentNode) el.parentNode.removeChild(el);
    det.appendChild(el);
  }
  return det;
}

function groupLogicalChapters(ep, docs, spine, filt, minParas, countPOnly = true) {
  const starts = ep.tocStarts();
  const useToc = starts.size >= 3;
  const groups = [];
  let curFiles = [];
  let curItems = [];

  const flush = () => {
    if (curItems.length) {
      groups.push({ files: curFiles, items: curItems });
      curFiles = [];
      curItems = [];
    }
  };

  for (const n of spine) {
    const doc = docs.get(n);
    if (!doc) continue;
    if (SKIP_FILE_RE.test(n) || isToc(doc)) {
      flush();
      continue;
    }
    const items = extractItems(doc, filt);
    if (!items.length) continue; // pure illustration page: keep logical chapter open
    if ((!useToc || starts.has(n)) && curItems.length) flush();
    curFiles.push(n);
    for (const it of items) curItems.push({ ...it, file: n });
  }
  flush();

  return groups
    .filter((g) => (countPOnly ? g.items.filter((i) => !i.isHeading).length : g.items.length) >= minParas)
    .map((g) => ({
      file: g.files[0],
      files: g.files,
      texts: g.items.map((i) => i.text),
      headings: new Set(),
    }));
}

function setTextPreservingIndent(p, newText, originalText, doc) {
  const indent = originalText.startsWith('\u3000') && !OPEN_BRACKETS.has(newText[0]);
  while (p.firstChild) p.removeChild(p.firstChild);
  p.appendChild(doc.createTextNode((indent ? '\u3000' : '') + newText));
}

function injectStylesheet(epub, docs, modifiedFiles) {
  if (!modifiedFiles.size) return;
  const opfPath = epub.opfPath;
  const opfDir = posixDirname(opfPath);
  const cssPath = posixJoin(opfDir, 'bilingual-studio.css');
  epub.files.set(cssPath, enc.encode(BILINGUAL_CSS));

  const opf = parseXml(epub.files.get(opfPath));
  const manifest = opf.getElementsByTagNameNS('*', 'manifest')[0];
  if (manifest) {
    const cssHref = posixRelpath(cssPath, opfDir);
    const items = [...manifest.getElementsByTagNameNS('*', 'item')];
    if (!items.some((i) => i.getAttribute('href') === cssHref)) {
      const item = opf.createElementNS(manifest.namespaceURI, 'item');
      item.setAttribute('id', 'bilingual-studio-css');
      item.setAttribute('href', cssHref);
      item.setAttribute('media-type', 'text/css');
      manifest.appendChild(item);
      epub.files.set(opfPath, serializeXml(opf));
    }
  }

  for (const n of modifiedFiles) {
    const doc = docs.get(n);
    if (!doc) continue;
    const head = doc.getElementsByTagNameNS(XHTML_NS, 'head')[0] || doc.getElementsByTagName('head')[0];
    if (!head) continue;
    const rel = posixRelpath(cssPath, posixDirname(n));
    const links = [...head.getElementsByTagNameNS('*', 'link')];
    if (!links.some((l) => l.getAttribute('href') === rel)) {
      const lnk = doc.createElementNS(XHTML_NS, 'link');
      lnk.setAttribute('rel', 'stylesheet');
      lnk.setAttribute('type', 'text/css');
      lnk.setAttribute('href', rel);
      head.appendChild(lnk);
    }
  }
}

export async function inspectEpub(arrayBuffer) {
  const ep = await Epub.read(arrayBuffer);
  const spine = ep.spinePaths().filter((n) => ep.files.has(n) && /\.(xhtml|html|htm)$/i.test(n));
  const docs = new Map();
  for (const n of spine) docs.set(n, parseXhtml(ep.files.get(n)).doc);
  const grouped = groupLogicalChapters(ep, docs, spine, 'all', 5, true);
  const chapters = grouped.map((g) => ({
    file: g.file,
    files: g.files,
    paragraphs: g.texts.length,
    preview: (g.texts[0] || '').slice(0, 60),
  }));
  return { spineCount: spine.length, chapters };
}

function buildDecisions(pairs, aTexts, bTexts, cfg, chIdx, resolvedPair = 'same-cjk') {
  const trusted = (k) => {
    const q = pairs[k];
    return q.a.length === 1 && q.b.length === 1 && q.sim >= cfg.anchorSim;
  };

  const decisions = [];
  let lastGoodB = 0;

  for (let k = 0; k < pairs.length; k++) {
    const pr = pairs[k];
    if (!pr.a.length) continue;

    if (pr.b.length) lastGoodB = pr.b[0];
    const approxB = pr.b.length
      ? pr.b[0]
      : Math.min(Math.max(0, bTexts.length - 1), Math.max(lastGoodB, Math.round(pr.a[0] * (bTexts.length / Math.max(1, aTexts.length)))));

    const anchored = (
      pr.a.length === 1 && pr.b.length === 1 &&
      k > 0 && k + 1 < pairs.length && trusted(k - 1) && trusted(k + 1)
    );

    const sim = Number(pr.sim.toFixed(3));
    const shape = `${pr.a.length}:${pr.b.length}`;

    if (!pr.b.length) {
      decisions.push({
        id: `c${chIdx}-d${k}`,
        a: [...pr.a],
        b: [],
        origB: [],
        approxB,
        sim: 0,
        shape,
        action: 'skip',
        flagged: true,
        flagReason: 'unmatched_base',
        status: 'pending',
      });
      continue;
    }

    if (pr.sim < cfg.minSim && !anchored) {
      decisions.push({
        id: `c${chIdx}-d${k}`,
        a: [...pr.a],
        b: [...pr.b],
        origB: [...pr.b],
        approxB,
        sim,
        shape,
        action: 'skip',
        flagged: true,
        flagReason: 'low_sim_skipped',
        status: 'pending',
      });
      continue;
    }

    // In cross-lingual modes (e.g. EN-ZH), 2:1 / 3:1 merges are common; only flag low-confidence merges
    const mergeThresh = resolvedPair === 'cross' ? 0.55 : 1.01;
    const isFlagged = pr.sim < (pr.a.length !== pr.b.length ? mergeThresh : cfg.lowSim);
    decisions.push({
      id: `c${chIdx}-d${k}`,
      a: [...pr.a],
      b: [...pr.b],
      origB: [...pr.b],
      approxB,
      sim,
      shape,
      action: 'apply',
      flagged: isFlagged,
      flagReason: pr.a.length !== pr.b.length ? 'shape' : (pr.sim < cfg.lowSim ? 'low_sim' : ''),
      status: isFlagged ? 'pending' : 'auto',
    });
  }
  return decisions;
}

/**
 * Stage 1: Parse, repair, align chapters & paragraphs, and return an editable review session.
 */
export async function analyzeMerge(baseBuf, secBuf, opts = {}, onProgress = () => {}) {
  const cfg = {
    mode: 'embed',            // 'embed' | 'swap'
    langPair: 'auto',         // 'auto' | 'ja-zh' | 'en-zh' | 'en-fr' | 'zh-zh' | 'cross'
    order: 'secondary-first', // 'secondary-first' | 'base-first'
    srcRole: 'secondary',     // which side is the Original language (gets opacity: 0.4 .bt-src)
    extractFilter: 'auto',    // 'auto' | 'all' | 'ja' | 'zh' | 'en' | 'opacity' | 'kobo' | 'css:...'
    display: 'parallel',      // 'parallel' | 'popup' | 'details'
    foldTranslation: false,   // legacy alias for display: 'details'
    foldLabel: '',
    extras: true,
    minSim: 0.25,
    lowSim: 0.45,
    anchorSim: 0.30,
    minChapterParagraphs: 5,
    manualAnchors: {},
    ...opts,
  };

  onProgress(8, '正在解压两本 EPUB…');
  const base = await Epub.read(baseBuf);
  const sec = await Epub.read(secBuf);

  onProgress(18, '正在解析并检测母版 XHTML…');
  const baseDocs = new Map();
  const normalisedFiles = [];
  for (const [name, data] of base.files.entries()) {
    if (/\.(xhtml|html|htm)$/i.test(name)) {
      const { doc, notes } = parseXhtml(data);
      baseDocs.set(name, doc);
      if (notes.length) normalisedFiles.push({ file: name, fixes: notes });
    }
  }
  await tick();

  onProgress(28, '正在解析对照 EPUB…');
  const secSpine = sec.spinePaths().filter((n) => sec.files.has(n) && /\.(xhtml|html|htm)$/i.test(n));
  const secDocs = new Map();
  for (const n of secSpine) secDocs.set(n, parseXhtml(sec.files.get(n)).doc);
  await tick();

  const baseSpine = base.spinePaths().filter((n) => baseDocs.has(n));
  const baseChs = [];
  const secChs = [];
  let effFilter = cfg.extractFilter;
  let resolvedPair = cfg.langPair;

  if (cfg.mode === 'swap') {
    for (const n of baseSpine) {
      const doc = baseDocs.get(n);
      if (isToc(doc)) continue;
      const ps = collectBlocks(doc).filter((el) =>
        (el.localName || '').toLowerCase() === 'p' && !isKoboJapaneseP(el) && cleanText(el.textContent)
      );
      if (ps.length >= cfg.minChapterParagraphs) {
        baseChs.push({ file: n, files: [n], texts: ps.map((p) => cleanText(p.textContent)), headings: new Set() });
      }
    }
    for (const n of secSpine) {
      const doc = secDocs.get(n);
      const items = extractItems(doc, 'all');
      if (items.filter((i) => !i.isHeading).length >= cfg.minChapterParagraphs) {
        secChs.push({
          file: n,
          files: [n],
          texts: items.map((i) => i.text),
          headings: new Set(items.map((it, idx) => (it.isHeading ? idx : -1)).filter((x) => x >= 0)),
        });
      }
    }
    effFilter = 'all';
    resolvedPair = 'same-cjk';
  } else {
    baseChs.push(...groupLogicalChapters(base, baseDocs, baseSpine, 'all', cfg.minChapterParagraphs, true));
    const baseSample = baseChs.slice(0, 3).flatMap((c) => c.texts.slice(0, 40));
    const baseScript = detectScript(baseSample);
    if (effFilter === 'auto') effFilter = detectBookFilter(secDocs, secSpine, baseScript);

    secChs.push(...groupLogicalChapters(sec, secDocs, secSpine, effFilter, cfg.minChapterParagraphs, false));
    const secSample = secChs.slice(0, 3).flatMap((c) => c.texts.slice(0, 40));
    resolvedPair = resolvePairMode(baseSample, secSample, cfg.langPair);
  }

  onProgress(38, `正在匹配章节（模式: ${resolvedPair}, 过滤: ${effFilter}）…`);
  const matches = alignChaptersMultilingual(
    baseChs.map((c) => c.texts),
    secChs.map((c) => c.texts),
    resolvedPair,
  );
  const matchedBase = new Set(matches.map((m) => m.ai));
  const matchedSec = new Set(matches.map((m) => m.bj));

  const chapterPlans = [];
  const unmatchedBaseFiles = baseChs.filter((_, i) => !matchedBase.has(i)).map((c) => c.file);
  const extraSecFiles = secChs.filter((_, j) => !matchedSec.has(j)).map((c) => c.file);

  for (let mIdx = 0; mIdx < matches.length; mIdx++) {
    const { ai, bj, sim: csim } = matches[mIdx];
    const bCh = baseChs[ai], sCh = secChs[bj];
    const pct = 40 + Math.round((mIdx / Math.max(1, matches.length)) * 55);
    onProgress(pct, `正在对齐章节 ${mIdx + 1}/${matches.length}: ${posixBasename(bCh.file)}`);
    await tick();

    const anchors = cfg.manualAnchors[bCh.file] || null;
    const pairs = alignMultilingual(bCh.texts, sCh.texts, {
      mode: resolvedPair,
      bNomerge: cfg.mode === 'swap' ? sCh.headings : new Set(),
      anchors,
    });
    const decisions = buildDecisions(pairs, bCh.texts, sCh.texts, cfg, mIdx, resolvedPair);
    chapterPlans.push({
      baseFile: bCh.file,
      baseFiles: bCh.files || [bCh.file],
      secFile: sCh.file,
      secFiles: sCh.files || [sCh.file],
      chapterSimilarity: Number(csim.toFixed(3)),
      aTexts: bCh.texts,
      bTexts: sCh.texts,
      decisions,
    });
  }

  onProgress(100, '对齐分析完成，可校对待复查段落或直接导出 EPUB');

  return {
    cfg,
    baseBuf,
    secBuf,
    extractFilter: effFilter,
    resolvedPair,
    normalisedFiles,
    unmatchedBaseFiles,
    extraSecFiles,
    chapterPlans,
  };
}

/**
 * Compute live stats from a session (updates automatically as user edits decisions).
 */
export function getSessionStats(session) {
  let applied = 0, flagged = 0, resolved = 0, skipped = 0;
  for (const plan of session.chapterPlans) {
    for (const d of plan.decisions) {
      if (d.action === 'apply' && d.b.length) applied++;
      else skipped++;
      if (d.flagged) {
        flagged++;
        if (d.status !== 'pending') resolved++;
      }
    }
  }
  return {
    applied,
    flagged,
    resolved,
    skipped,
    matchedChapters: session.chapterPlans.length,
    repairedFiles: session.normalisedFiles.length,
  };
}

/**
 * Stage 2: Apply all decisions from `session` (including manual review edits) onto fresh EPUB DOMs,
 * validate XML strictly, and pack the final EPUB.
 */
export async function buildFromSession(session, onProgress = () => {}) {
  const { cfg } = session;
  onProgress(10, '正在准备最终电子书容器…');
  const base = await Epub.read(session.baseBuf);
  const sec = await Epub.read(session.secBuf);

  const baseDocs = new Map();
  const normalisedFiles = [];
  for (const [name, data] of base.files.entries()) {
    if (/\.(xhtml|html|htm)$/i.test(name)) {
      const { doc, notes } = parseXhtml(data);
      baseDocs.set(name, doc);
      if (notes.length) normalisedFiles.push({ file: name, fixes: notes });
    }
  }
  const secSpine = sec.spinePaths().filter((n) => sec.files.has(n) && /\.(xhtml|html|htm)$/i.test(n));
  const secDocs = new Map();
  for (const n of secSpine) secDocs.set(n, parseXhtml(sec.files.get(n)).doc);
  await tick();

  const effDisplay = effectiveDisplay(cfg);
  const effLabel = effectiveLabel(cfg, effDisplay);
  const isHiddenTrans = effDisplay === 'popup' || effDisplay === 'details';

  const report = {
    mode: cfg.mode,
    order: cfg.order,
    display: effDisplay,
    fold_translation: effDisplay === 'details',
    extract_filter: session.extractFilter,
    lang_pair_resolved: session.resolvedPair,
    chapters: [],
    normalised_files: normalisedFiles,
    extras: [],
  };

  for (const uf of session.unmatchedBaseFiles) {
    report.chapters.push(
      cfg.mode === 'swap'
        ? { bilingual_file: uf, status: 'unmatched' }
        : { base_file: uf, status: 'kept_base_only' }
    );
  }

  let totalApplied = 0, totalFlagged = 0;
  const modifiedFiles = new Set();
  const noteCounters = new Map();

  for (let pIdx = 0; pIdx < session.chapterPlans.length; pIdx++) {
    const plan = session.chapterPlans[pIdx];
    const pct = 20 + Math.round((pIdx / Math.max(1, session.chapterPlans.length)) * 55);
    onProgress(pct, `正在写入章节 ${pIdx + 1}/${session.chapterPlans.length}: ${posixBasename(plan.baseFile)}`);
    await tick();

    if (cfg.mode === 'embed') {
      const baseFiles = plan.baseFiles || [plan.baseFile];
      const secFiles = plan.secFiles || [plan.secFile];
      const baseItems = [];
      for (const f of baseFiles) {
        const d = baseDocs.get(f);
        if (d) for (const it of extractItems(d, 'all')) baseItems.push({ ...it, file: f });
      }
      const secItems = [];
      for (const f of secFiles) {
        const d = secDocs.get(f);
        if (d) for (const it of extractItems(d, session.extractFilter)) secItems.push({ ...it, file: f });
      }

      const chRep = {
        base_file: plan.baseFile,
        base_files: baseFiles,
        secondary_file: plan.secFile,
        secondary_files: secFiles,
        chapter_similarity: plan.chapterSimilarity,
        base_paragraphs: baseItems.length,
        secondary_paragraphs: secItems.length,
        embedded: 0,
        skipped: [],
        review: [],
      };

      const secIsSrc = cfg.srcRole === 'secondary';

      for (const d of plan.decisions) {
        if (d.action !== 'apply' || !d.b.length) {
          chRep.skipped.push({
            sim: d.sim,
            status: d.status,
            base: d.a.map((i) => plan.aTexts[i] || '').join(' | ').slice(0, 120),
            secondary: d.b.map((j) => plan.bTexts[j] || '').join(' | ').slice(0, 120),
          });
          continue;
        }
        const anchorItem = baseItems[d.a[0]];
        if (!anchorItem) continue;
        const anchorFile = anchorItem.file;
        const anchorDoc = baseDocs.get(anchorFile);
        const anchorEl = anchorItem.el;
        const parent = anchorEl.parentNode;
        if (!parent || !anchorDoc) continue;

        const secP = anchorDoc.createElementNS(XHTML_NS, 'p');
        secP.setAttribute('class', secIsSrc ? (isHiddenTrans ? 'bt-src bt-src-primary' : 'bt-src') : 'bt-trans');
        d.b.forEach((j, idxB) => {
          const sItem = secItems[j];
          if (!sItem) return;
          if (idxB > 0) secP.appendChild(anchorDoc.createTextNode(' '));
          appendCleanInline(sItem.el, secP, anchorDoc);
        });

        const sameFileAEls = d.a
          .map((i) => baseItems[i])
          .filter((it) => it && it.file === anchorFile)
          .map((it) => it.el);

        for (const el of sameFileAEls) {
          addClass(el, secIsSrc ? 'bt-trans' : 'bt-src');
          if (!secIsSrc && isHiddenTrans) addClass(el, 'bt-src-primary');
        }

        const lastAEl = sameFileAEls[sameFileAEls.length - 1] || anchorEl;
        if (cfg.order === 'secondary-first') {
          parent.insertBefore(secP, anchorEl);
        } else if (lastAEl.parentNode) {
          lastAEl.parentNode.insertBefore(secP, lastAEl.nextSibling);
        } else {
          parent.insertBefore(secP, anchorEl.nextSibling);
        }

        if (effDisplay === 'details') {
          if (secIsSrc) {
            const pTransEls = sameFileAEls.filter((el) => (el.localName || '').toLowerCase() === 'p');
            if (pTransEls.length) wrapInFold(pTransEls, anchorDoc, effLabel);
          } else {
            wrapInFold(secP, anchorDoc, effLabel);
          }
        } else if (effDisplay === 'popup') {
          if (secIsSrc) {
            const pTransEls = sameFileAEls.filter((el) => (el.localName || '').toLowerCase() === 'p');
            if (pTransEls.length) {
              const nc = (noteCounters.get(anchorFile) || 0) + 1;
              noteCounters.set(anchorFile, nc);
              moveToPopupFootnote(anchorDoc, secP, pTransEls, nc, effLabel);
            }
          } else {
            const nc = (noteCounters.get(anchorFile) || 0) + 1;
            noteCounters.set(anchorFile, nc);
            moveToPopupFootnote(anchorDoc, lastAEl, secP, nc, effLabel);
          }
        }

        modifiedFiles.add(anchorFile);
        chRep.embedded++;
        if (d.flagged) {
          chRep.review.push({
            sim: d.sim,
            shape: d.shape,
            status: d.status,
            base: d.a.map((i) => plan.aTexts[i] || '').join(' | ').slice(0, 120),
            secondary: d.b.map((j) => plan.bTexts[j] || '').join(' | ').slice(0, 120),
          });
        }
      }
      totalApplied += chRep.embedded;
      totalFlagged += chRep.review.length + chRep.skipped.length;
      report.chapters.push(chRep);
    } else {
      // swap mode
      const baseDoc = baseDocs.get(plan.baseFile);
      const secDoc = secDocs.get(plan.secFile);
      if (!baseDoc || !secDoc) continue;
      const biPs = collectBlocks(baseDoc).filter((el) =>
        (el.localName || '').toLowerCase() === 'p' && !isKoboJapaneseP(el) && cleanText(el.textContent)
      );
      const zhItems = extractItems(secDoc, 'all');

      const chRep = {
        bilingual_file: plan.baseFile,
        good_file: plan.secFile,
        chapter_similarity: plan.chapterSimilarity,
        bilingual_paragraphs: biPs.length,
        good_paragraphs: zhItems.length,
        replaced: 0,
        kept_original: [],
        review: [],
      };

      let noteCounter = 0;
      for (const d of plan.decisions) {
        if (d.action !== 'apply' || !d.b.length) {
          chRep.kept_original.push({
            sim: d.sim,
            status: d.status,
            bilingual: d.a.map((i) => plan.aTexts[i] || '').join(' | ').slice(0, 120),
            good: d.b.map((j) => plan.bTexts[j] || '').join(' | ').slice(0, 120),
          });
          continue;
        }
        const first = biPs[d.a[0]];
        if (!first) continue;
        const newText = d.b.map((j) => zhItems[j]?.text || '').join('');
        setTextPreservingIndent(first, newText, first.textContent || '', baseDoc);
        if (effDisplay === 'details') {
          addClass(first, 'bt-trans');
          wrapInFold(first, baseDoc, effLabel);
          modifiedFiles.add(plan.baseFile);
        } else if (effDisplay === 'popup') {
          const prev = first.previousElementSibling;
          if (prev && (prev.localName || '').toLowerCase() === 'p' && isKoboJapaneseP(prev)) {
            const st = prev.getAttribute('style') || '';
            if (/opacity/i.test(st)) {
              const newSt = st.replace(/opacity\s*:\s*[^;]+;?/gi, '').trim();
              if (newSt) prev.setAttribute('style', newSt);
              else prev.removeAttribute('style');
            }
            addClass(first, 'bt-trans');
            noteCounter++;
            moveToPopupFootnote(baseDoc, prev, first, noteCounter, effLabel);
            modifiedFiles.add(plan.baseFile);
          }
        }
        for (const i of d.a.slice(1)) {
          const extraP = biPs[i];
          if (extraP) while (extraP.firstChild) extraP.removeChild(extraP.firstChild);
        }
        chRep.replaced++;
        if (d.flagged) {
          chRep.review.push({
            sim: d.sim,
            shape: d.shape,
            status: d.status,
            old: d.a.map((i) => plan.aTexts[i] || '').join(' | ').slice(0, 120),
            new: newText.slice(0, 120),
          });
        }
      }
      totalApplied += chRep.replaced;
      totalFlagged += chRep.review.length + chRep.kept_original.length;
      report.chapters.push(chRep);
    }
  }

  report.summary = {
    paragraphs_embedded: totalApplied,
    paragraphs_replaced: totalApplied,
    flagged: totalFlagged,
  };

  if (cfg.mode === 'embed') {
    onProgress(80, isHiddenTrans ? '正在注入双语与交互样式…' : '正在注入双语样式（opacity: 0.4 原文配色）…');
    injectStylesheet(base, baseDocs, modifiedFiles);
  } else {
    if (isHiddenTrans && modifiedFiles.size) {
      onProgress(80, '正在注入译文展示样式…');
      injectStylesheet(base, baseDocs, modifiedFiles);
    }
    // TOC title swap + extras append in swap mode
    const allHeadings = [];
    for (const doc of secDocs.values()) {
      for (const el of collectBlocks(doc)) {
        if (HEADINGS.has((el.localName || '').toLowerCase())) {
          const t = cleanText(el.textContent);
          if (t) allHeadings.push({ text: t, grams: new Grams(t) });
        }
      }
    }
    for (const doc of baseDocs.values()) {
      if (!isToc(doc)) continue;
      const ps = collectBlocks(doc).filter((el) => (el.localName || '').toLowerCase() === 'p' && isKoboJapaneseP(el));
      for (const jp of ps) {
        const zp = jp.nextElementSibling;
        if (!zp || (zp.localName || '').toLowerCase() !== 'p' || isKoboJapaneseP(zp) || !cleanText(zp.textContent)) continue;
        const g = new Grams(zp.textContent);
        let best = null, bestS = 0;
        for (const h of allHeadings) {
          const s = similarity(g, h.grams);
          if (s > bestS) { bestS = s; best = h; }
        }
        if (best && bestS >= 0.45) setTextPreservingIndent(zp, best.text, zp.textContent || '', doc);
      }
    }
    if (cfg.extras && session.chapterPlans.length && session.extraSecFiles.length) {
      const lastBi = session.chapterPlans[session.chapterPlans.length - 1].baseFile;
      const extras = session.extraSecFiles.map((f) => ({
        file: f,
        items: extractItems(secDocs.get(f), 'all'),
      }));
      appendExtras(base, baseDocs, lastBi, extras, report);
    }
  }

  onProgress(86, '正在序列化 XHTML…');
  for (const [n, doc] of baseDocs.entries()) {
    base.files.set(n, serializeXhtml(doc));
  }
  await tick();

  onProgress(92, '正在执行严格 XML 校验…');
  const errors = validateEpub(base);
  report.validation_errors = errors;

  onProgress(96, '正在打包 EPUB…');
  const bytes = await base.toBytes();
  onProgress(100, '导出完成！');
  return { bytes, report, errors };
}

export async function mergeEpubs(baseBuf, secBuf, opts = {}, onProgress = () => {}) {
  const session = await analyzeMerge(baseBuf, secBuf, opts, (p, m) => onProgress(Math.round(p * 0.55), m));
  return buildFromSession(session, (p, m) => onProgress(55 + Math.round(p * 0.45), m));
}

function appendExtras(bi, docs, afterFile, extras, report) {
  if (!extras.length) return;
  const opfPath = bi.opfPath;
  const opfDir = posixDirname(opfPath);
  const opf = parseXml(bi.files.get(opfPath));
  const manifest = opf.getElementsByTagNameNS('*', 'manifest')[0];
  const spine = opf.getElementsByTagNameNS('*', 'spine')[0];
  const afterHref = posixRelpath(afterFile, opfDir);
  const items = [...manifest.getElementsByTagNameNS('*', 'item')];
  const afterItem = items.find((i) => i.getAttribute('href') === afterHref);
  if (!afterItem) return;
  const afterId = afterItem.getAttribute('id');
  const refs = [...spine.getElementsByTagNameNS('*', 'itemref')];
  const spineRef = refs.find((r) => r.getAttribute('idref') === afterId);
  if (!spineRef) return;

  const folder = posixDirname(afterFile);
  const insertBeforeNode = spineRef.nextSibling;
  const added = [];

  extras.forEach((ex, idx) => {
    const k = idx + 1;
    const title = ex.items.find((i) => i.isHeading)?.text || `Extra ${k}`;
    const path = posixJoin(folder, `x-${String(k).padStart(3, '0')}.xhtml`);
    const anchor = `extra-${String(k).padStart(3, '0')}`;
    const tpl = `<html xmlns="${XHTML_NS}" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="zh" class="vrtl">` +
      '<head><meta charset="UTF-8"/><title></title>' +
      '<link rel="stylesheet" type="text/css" href="../style/book-style.css"/></head>' +
      '<body class="p-text"><div class="main"><p><br/></p><div class="start-3em"><p class="font-1em30"></p></div>' +
      '<p><br/></p><p><br/></p></div></body></html>';
    const doc = parseXhtml(tpl).doc;
    doc.getElementsByTagNameNS(XHTML_NS, 'title')[0].textContent = title;
    const tp = doc.querySelector('.start-3em p') || doc.getElementsByTagNameNS(XHTML_NS, 'p')[1];
    tp.setAttribute('id', anchor);
    tp.textContent = title;
    const main = doc.querySelector('.main') || getBody(doc);
    let headingSeen = false;
    for (const it of ex.items) {
      if (it.isHeading && !headingSeen) { headingSeen = true; continue; }
      const p = doc.createElementNS(XHTML_NS, 'p');
      p.textContent = (OPEN_BRACKETS.has(it.text[0]) ? '' : '\u3000') + it.text;
      main.appendChild(p);
    }
    docs.set(path, doc);
    bi.files.set(path, new Uint8Array());

    const item = opf.createElementNS(manifest.namespaceURI, 'item');
    item.setAttribute('id', `x-${String(k).padStart(3, '0')}`);
    item.setAttribute('href', posixRelpath(path, opfDir));
    item.setAttribute('media-type', 'application/xhtml+xml');
    manifest.appendChild(item);

    const itemref = opf.createElementNS(spine.namespaceURI, 'itemref');
    itemref.setAttribute('idref', item.getAttribute('id'));
    itemref.setAttribute('linear', 'yes');
    spine.insertBefore(itemref, insertBeforeNode);

    added.push({ path, title, anchor });
    report.extras.push({ title, source: ex.file, file: path, paragraphs: ex.items.length });
  });
  bi.files.set(opfPath, serializeXml(opf));

  const navItem = [...manifest.getElementsByTagNameNS('*', 'item')]
    .find((i) => (i.getAttribute('properties') || '').split(/\s+/).includes('nav'));
  if (navItem) {
    const npath = posixJoin(opfDir, navItem.getAttribute('href'));
    const ndoc = docs.get(npath);
    if (ndoc) {
      const nav = [...ndoc.getElementsByTagNameNS(XHTML_NS, 'nav')]
        .find((el) => (el.getAttributeNS('http://www.idpf.org/2007/ops', 'type') || el.getAttribute('epub:type') || '').includes('toc'));
      if (nav) {
        const lis = [...nav.getElementsByTagNameNS(XHTML_NS, 'li')];
        const ref = lis.find((li) => {
          const a = li.getElementsByTagNameNS(XHTML_NS, 'a')[0];
          return a && (a.getAttribute('href') || '').includes(posixBasename(afterFile));
        });
        if (ref && ref.parentNode) {
          const afterNode = ref.nextSibling;
          for (const { path, title, anchor } of added) {
            const li = ndoc.createElementNS(XHTML_NS, 'li');
            const a = ndoc.createElementNS(XHTML_NS, 'a');
            a.setAttribute('href', `${posixRelpath(path, posixDirname(npath))}#${anchor}`);
            a.textContent = title;
            li.appendChild(a);
            ref.parentNode.insertBefore(li, afterNode);
          }
        }
      }
    }
  }
}
