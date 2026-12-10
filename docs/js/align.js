/**
 * Multilingual paragraph & chapter sequence aligner.
 * Mirrors src/bilingual_epub_studio/align.py (Needleman-Wunsch with 1-2 / 2-1 merges + manual anchors).
 */

const VARIANTS = new Map([
  ['圆', '元'], ['圓', '元'], ['姊', '姐'], ['著', '着'], ['裡', '里'], ['裏', '里'],
  ['話', '话'], ['買', '买'], ['売', '卖'], ['時', '时'], ['間', '间'], ['見', '见'],
  ['語', '语'], ['電', '电'], ['気', '气'], ['實', '实'], ['実', '实'], ['際', '际'],
  ['發', '发'], ['発', '发'], ['變', '变'], ['変', '变'], ['經', '经'], ['経', '经'],
  ['驗', '验'], ['験', '验'], ['對', '对'], ['対', '对'], ['關', '关'], ['関', '关'],
  ['係', '系'], ['決', '决'], ['題', '题'], ['記', '记'], ['讀', '读'], ['読', '读'],
  ['書', '书'], ['開', '开'], ['閉', '闭'], ['聞', '闻'], ['歸', '归'], ['帰', '归'],
  ['駅', '站'], ['車', '车'], ['圖', '图'], ['図', '图'], ['館', '馆'], ['場', '场'],
  ['惡', '恶'], ['悪', '恶'], ['優', '优'], ['難', '难'], ['違', '违'], ['遠', '远'],
  ['選', '选'], ['連', '连'], ['進', '进'], ['過', '过'], ['遲', '迟'], ['遅', '迟'],
  ['運', '运'], ['動', '动'], ['働', '动'], ['頭', '头'], ['顔', '脸'], ['臉', '脸'],
  ['樂', '乐'], ['楽', '乐'], ['樣', '样'], ['様', '样'], ['機', '机'], ['權', '权'],
  ['権', '权'], ['線', '线'], ['終', '终'], ['續', '续'], ['続', '续'], ['繪', '绘'],
  ['絵', '绘'], ['絕', '绝'], ['絶', '绝'], ['綠', '绿'], ['緑', '绿'], ['總', '总'],
  ['総', '总'], ['練', '练'], ['習', '习'], ['聽', '听'], ['聴', '听'], ['視', '视'],
  ['覺', '觉'], ['覚', '觉'], ['親', '亲'], ['觀', '观'], ['観', '观'], ['計', '计'],
  ['譯', '译'], ['訳', '译'], ['證', '证'], ['証', '证'], ['試', '试'], ['認', '认'],
  ['調', '调'], ['談', '谈'], ['論', '论'], ['議', '议'], ['讓', '让'], ['譲', '让'],
  ['貸', '贷'], ['質', '质'], ['轉', '转'], ['転', '转'], ['輕', '轻'], ['軽', '轻'],
  ['輪', '轮'], ['邊', '边'], ['辺', '边'], ['達', '达'], ['鐵', '铁'], ['鉄', '铁'],
  ['銀', '银'], ['錢', '钱'], ['銭', '钱'], ['鏡', '镜'], ['長', '长'], ['門', '门'],
  ['問', '问'], ['雜', '杂'], ['雑', '杂'], ['離', '离'], ['響', '响'], ['願', '愿'],
  ['類', '类'], ['風', '风'], ['飛', '飞'], ['飯', '饭'], ['飲', '饮'], ['馬', '马'],
  ['驚', '惊'], ['髮', '发'], ['髪', '发'], ['齊', '齐'], ['斉', '齐'], ['齒', '齿'],
  ['歯', '齿'], ['齡', '龄'], ['齢', '龄'], ['龍', '龙'], ['龜', '龟'], ['亀', '龟'],
  ['週', '周'], ['價', '价'], ['価', '价'], ['値', '值'], ['滿', '满'], ['満', '满'],
  ['濟', '济'], ['済', '济'], ['單', '单'], ['単', '单'], ['純', '纯'], ['獨', '独'],
  ['独', '独'], ['戰', '战'], ['戦', '战'], ['勝', '胜'], ['負', '负'], ['夢', '梦'],
  ['愛', '爱'], ['淚', '泪'], ['涙', '泪'], ['約', '约'], ['規', '规'], ['則', '则'],
  ['績', '绩'], ['階', '阶'], ['層', '层'], ['現', '现'], ['製', '制'], ['飾', '饰'],
  ['隱', '隐'], ['隠', '隐'], ['傷', '伤'], ['熱', '热'], ['窗', '窗'], ['窓', '窗'],
  ['鍵', '键'], ['円', '元'], ['払', '付'], ['燒', '烧'], ['焼', '烧'],
  ['這', '这'], ['個', '个'], ['們', '们'], ['來', '来'], ['為', '为'], ['說', '说'],
  ['時', '时'], ['會', '会'], ['沒', '没'], ['還', '还'], ['點', '点'], ['應', '应'],
  ['該', '该'], ['樣', '样'], ['麼', '么'], ['什', '什'], ['讓', '让'], ['給', '给'],
  ['從', '从'], ['對', '对'], ['過', '过'], ['進', '进'], ['後', '后'], ['裡', '里'],
]);

const CJK_DIGITS = new Map([
  ['一', '1'], ['二', '2'], ['三', '3'], ['四', '4'], ['五', '5'],
  ['六', '6'], ['七', '7'], ['八', '8'], ['九', '9'], ['〇', '0'], ['零', '0'],
]);

const DIALOGUE_START = new Set(['「', '『', '“', '"', '‘', "'", '—', '–', '-', '―']);
const RE_HANZI = /[\u3400-\u4dbf\u4e00-\u9fff]/g;
const RE_KANA = /[\u3040-\u309f\u30a0-\u30ff]/g;
const RE_LATIN_WORD = /[a-zA-Z]{2,}/g;
const RE_NUM = /\d+/g;
const RE_NON_WORD = /[^\p{L}\p{N}]/gu;

function mapChars(s, table) {
  let out = '';
  for (const ch of s) out += table.get(ch) || ch;
  return out;
}

export function normalize(s) {
  const nfkc = s.normalize('NFKC');
  return mapChars(nfkc, VARIANTS).replace(RE_NON_WORD, '');
}

export function normalizeHanzi(s) {
  const mapped = mapChars(s.normalize('NFKC'), VARIANTS);
  const m = mapped.match(RE_HANZI);
  return new Set(m || []);
}

export class Grams {
  constructor(text) {
    const n = normalize(text);
    this.norm = n;
    this.uni = new Set(n);
    this.bi = new Set();
    for (let i = 0; i < n.length - 1; i++) this.bi.add(n.slice(i, i + 2));
  }
}

export function dice(a, b) {
  if (!a.size || !b.size) return 0.0;
  let inter = 0;
  const [small, big] = a.size <= b.size ? [a, b] : [b, a];
  for (const x of small) if (big.has(x)) inter++;
  return (2 * inter) / (a.size + b.size);
}

export function similarity(a, b) {
  if (!a.norm && !b.norm) return 1.0;
  if (a.norm.length <= 3 || b.norm.length <= 3) {
    const la = a.norm.length, lb = b.norm.length;
    if (!la || !lb) return 0.0;
    return dice(a.uni, b.uni) * Math.min(la, lb) / Math.max(la, lb);
  }
  return 0.7 * dice(a.bi, b.bi) + 0.3 * dice(a.uni, b.uni);
}

function unionSets(sets) {
  const out = new Set();
  for (const s of sets) for (const x of s) out.add(x);
  return out;
}

function concatGrams(gs) {
  const g = Object.create(Grams.prototype);
  g.norm = gs.map((x) => x.norm).join('');
  g.uni = unionSets(gs.map((x) => x.uni));
  g.bi = unionSets(gs.map((x) => x.bi));
  return g;
}

export function detectScript(texts) {
  const sample = texts.slice(0, 80).join('');
  const clean = sample.replace(/\s+/g, '');
  if (!clean.length) return 'other';
  const kana = (sample.match(RE_KANA) || []).length;
  const hanzi = (sample.match(RE_HANZI) || []).length;
  const latin = (sample.match(/[A-Za-z]/g) || []).length;
  if (kana / clean.length >= 0.12) return 'ja';
  if (hanzi / clean.length >= 0.25) return 'zh';
  if (latin / clean.length >= 0.40) return 'latin';
  return 'other';
}

export function resolvePairMode(aTexts, bTexts, langPair = 'auto') {
  if (langPair === 'zh-zh' || langPair === 'same-cjk') return 'same-cjk';
  if (langPair === 'ja-zh' || langPair === 'zh-ja') return 'ja-zh';
  if (langPair === 'en-fr' || langPair === 'fr-en' || langPair === 'same-latin') return 'same-latin';
  if (langPair === 'en-zh' || langPair === 'zh-en' || langPair === 'cross' || langPair === 'other') return 'cross';
  const sa = detectScript(aTexts), sb = detectScript(bTexts);
  if (sa === 'zh' && sb === 'zh') return 'same-cjk';
  if ((sa === 'ja' && sb === 'zh') || (sa === 'zh' && sb === 'ja')) return 'ja-zh';
  if (sa === 'latin' && sb === 'latin') return 'same-latin';
  return 'cross';
}

class ParaFeat {
  constructor(text, needGrams = false, needTri = false) {
    const stripped = text.trim();
    const nfkc = stripped.normalize('NFKC');
    this.length = nfkc.replace(/\s+/g, '').length;
    this.hanzi = normalizeHanzi(nfkc);
    const numStr = mapChars(nfkc, CJK_DIGITS);
    this.nums = new Set(numStr.match(RE_NUM) || []);
    this.latin = new Set((nfkc.match(RE_LATIN_WORD) || []).map((w) => w.toLowerCase()));
    this.isDialogue = stripped.length > 0 && DIALOGUE_START.has(stripped[0]);
    if (/[?？][」"”]?$/.test(stripped)) this.endPunct = 'q';
    else if (/[!！][」"”]?$/.test(stripped)) this.endPunct = 'e';
    else if (/(…|\.\.\.)[」"”]?$/.test(stripped)) this.endPunct = 'ell';
    else this.endPunct = '';
    this.grams = needGrams ? new Grams(text) : null;
    this.tri = new Set();
    if (needTri) {
      const low = nfkc.toLowerCase().replace(/\s+/g, ' ');
      for (let i = 0; i < low.length - 2; i++) this.tri.add(low.slice(i, i + 3));
    }
  }
}

function concatFeat(fs) {
  const f = Object.create(ParaFeat.prototype);
  f.length = fs.reduce((acc, x) => acc + x.length, 0);
  f.hanzi = unionSets(fs.map((x) => x.hanzi));
  f.nums = unionSets(fs.map((x) => x.nums));
  f.latin = unionSets(fs.map((x) => x.latin));
  f.isDialogue = fs[0].isDialogue;
  f.endPunct = fs[fs.length - 1].endPunct;
  f.grams = fs[0].grams ? concatGrams(fs.map((x) => x.grams)) : null;
  f.tri = fs[0].tri.size ? unionSets(fs.map((x) => x.tri)) : new Set();
  return f;
}

function lengthScore(la, lb, ratio) {
  if (la === 0 && lb === 0) return 1.0;
  if (la === 0 || lb === 0) return 0.0;
  const c = 6.0;
  const diff = Math.log((la * ratio + c) / (lb + c));
  return Math.exp(-(diff * diff) / (2.0 * 0.48 * 0.48));
}

function punctScore(fa, fb) {
  let s = 0.5 + (fa.isDialogue === fb.isDialogue ? 0.35 : -0.35);
  if (fa.endPunct && fb.endPunct) s += fa.endPunct === fb.endPunct ? 0.15 : -0.1;
  return Math.max(0.0, Math.min(1.0, s));
}

function multilingualSimilarity(fa, fb, ratio, mode) {
  if (mode === 'same-cjk' && fa.grams && fb.grams) return similarity(fa.grams, fb.grams);
  const ls = lengthScore(fa.length, fb.length, ratio);
  const ps = punctScore(fa, fb);
  const hasNL = (fa.nums.size || fa.latin.size) && (fb.nums.size || fb.latin.size);
  const nl = hasNL ? dice(unionSets([fa.nums, fa.latin]), unionSets([fb.nums, fb.latin])) : 0.0;

  if (mode === 'ja-zh') {
    const hasH = fa.hanzi.size > 0 && fb.hanzi.size > 0;
    const hd = hasH ? dice(fa.hanzi, fb.hanzi) : 0.0;
    if (hasH && hasNL) return 0.38 * ls + 0.37 * hd + 0.15 * ps + 0.10 * nl;
    if (hasH) return 0.42 * ls + 0.42 * hd + 0.16 * ps;
    if (hasNL) return 0.55 * ls + 0.25 * ps + 0.20 * nl;
    return 0.68 * ls + 0.32 * ps;
  }
  if (mode === 'same-latin') {
    const td = dice(fa.tri, fb.tri);
    if (hasNL) return 0.40 * ls + 0.30 * td + 0.15 * ps + 0.15 * nl;
    return 0.48 * ls + 0.34 * td + 0.18 * ps;
  }
  if (hasNL) return 0.56 * ls + 0.24 * ps + 0.20 * nl;
  return 0.70 * ls + 0.30 * ps;
}

function alignSegment(A, B, ratio, mode, gap, mergePenalty, band, bNomerge, aOff = 0, bOff = 0) {
  const n = A.length, m = B.length;
  if (n === 0 && m === 0) return [];
  if (n === 0) return Array.from({ length: m }, (_, j) => ({ a: [], b: [bOff + j], sim: 0 }));
  if (m === 0) return Array.from({ length: n }, (_, i) => ({ a: [aOff + i], b: [], sim: 0 }));

  const NEG = -1e18;
  const w = Math.abs(n - m) + band;
  const simCache = new Map();
  const sim = (ai, bj) => {
    const key = `${ai.join(',')}|${bj.join(',')}`;
    let v = simCache.get(key);
    if (v === undefined) {
      const fa = ai.length === 1 ? A[ai[0]] : concatFeat(ai.map((i) => A[i]));
      const fb = bj.length === 1 ? B[bj[0]] : concatFeat(bj.map((j) => B[j]));
      v = multilingualSimilarity(fa, fb, ratio, mode);
      simCache.set(key, v);
    }
    return v;
  };

  const baseOffset = mode === 'same-cjk' ? 0.7 : 0.85;
  const allowTriple = mode === 'cross';
  const merge3Penalty = mergePenalty * 2.0;
  const cols = m + 1;
  const score = new Float64Array((n + 1) * cols).fill(NEG);
  const backI = new Int32Array((n + 1) * cols).fill(-1);
  const backJ = new Int32Array((n + 1) * cols).fill(-1);
  score[0] = 0.0;

  for (let i = 0; i <= n; i++) {
    const jMin = Math.max(0, i - w);
    const jMax = Math.min(m, i + w);
    for (let j = jMin; j <= jMax; j++) {
      const cur = score[i * cols + j];
      if (cur <= NEG / 2) continue;

      const relax = (ni, nj, d) => {
        const idx = ni * cols + nj;
        if (score[idx] < cur + d) {
          score[idx] = cur + d;
          backI[idx] = i;
          backJ[idx] = j;
        }
      };

      if (i < n) relax(i + 1, j, gap);
      if (j < m) relax(i, j + 1, gap);
      if (i < n && j < m) {
        const s = sim([i], [j]);
        relax(i + 1, j + 1, 2 * s - baseOffset);
      }
      if (i + 1 < n && j < m) {
        const s = sim([i, i + 1], [j]);
        relax(i + 2, j + 1, 2 * s - baseOffset - mergePenalty);
      }
      if (i < n && j + 1 < m && !bNomerge.has(bOff + j) && !bNomerge.has(bOff + j + 1)) {
        const s = sim([i], [j, j + 1]);
        relax(i + 1, j + 2, 2 * s - baseOffset - mergePenalty);
      }
      if (allowTriple) {
        if (i + 2 < n && j < m) {
          const s = sim([i, i + 1, i + 2], [j]);
          relax(i + 3, j + 1, 2 * s - baseOffset - merge3Penalty);
        }
        if (i < n && j + 2 < m && !bNomerge.has(bOff + j) && !bNomerge.has(bOff + j + 1) && !bNomerge.has(bOff + j + 2)) {
          const s = sim([i], [j, j + 1, j + 2]);
          relax(i + 1, j + 3, 2 * s - baseOffset - merge3Penalty);
        }
      }
    }
  }

  const pairs = [];
  let i = n, j = m;
  while (i !== 0 || j !== 0) {
    const idx = i * cols + j;
    const pi = backI[idx], pj = backJ[idx];
    const ai = [];
    for (let x = pi; x < i; x++) ai.push(x);
    const bj = [];
    for (let y = pj; y < j; y++) bj.push(y);
    const s = (ai.length && bj.length) ? sim(ai, bj) : 0.0;
    pairs.push({ a: ai.map((x) => aOff + x), b: bj.map((y) => bOff + y), sim: s });
    i = pi; j = pj;
  }
  pairs.reverse();
  return pairs;
}

export function alignMultilingual(aTexts, bTexts, opts = {}) {
  const {
    mode = 'auto',
    gap = null,
    mergePenalty = null,
    band = null,
    bNomerge = new Set(),
    anchors = null,
  } = opts;

  const resolved = resolvePairMode(aTexts, bTexts, mode);
  const effGap = gap === null ? (resolved === 'cross' ? -0.55 : -0.4) : gap;
  const effMerge = mergePenalty === null ? (resolved === 'cross' ? 0.08 : 0.15) : mergePenalty;
  const effBand = band === null ? (resolved === 'cross' ? 45 : 40) : band;
  const needGrams = resolved === 'same-cjk';
  const needTri = resolved === 'same-latin';
  const A = aTexts.map((t) => new ParaFeat(t, needGrams, needTri));
  const B = bTexts.map((t) => new ParaFeat(t, needGrams, needTri));
  const totA = A.reduce((acc, f) => acc + f.length, 0);
  const totB = B.reduce((acc, f) => acc + f.length, 0);
  const ratio = (totA > 0 && totB > 0) ? totB / totA : 1.0;

  if (!anchors || !anchors.length) {
    return alignSegment(A, B, ratio, resolved, effGap, effMerge, effBand, bNomerge);
  }
  const clean = [...anchors]
    .filter(([a, b]) => a >= 0 && a < A.length && b >= 0 && b < B.length)
    .sort((x, y) => x[0] - y[0] || x[1] - y[1]);

  const out = [];
  let pa = 0, pb = 0;
  for (const [aa, bb] of clean) {
    if (aa < pa || bb < pb) continue;
    out.push(...alignSegment(A.slice(pa, aa), B.slice(pb, bb), ratio, resolved, effGap, effMerge, effBand, bNomerge, pa, pb));
    out.push({ a: [aa], b: [bb], sim: 1.0 });
    pa = aa + 1; pb = bb + 1;
  }
  out.push(...alignSegment(A.slice(pa), B.slice(pb), ratio, resolved, effGap, effMerge, effBand, bNomerge, pa, pb));
  return out;
}

function chapterSimMultilingual(aTexts, bTexts, mode, globalRatio) {
  if (mode === 'same-cjk') {
    const ga = new Grams(aTexts.join(''));
    const gb = new Grams(bTexts.join(''));
    return dice(ga.bi, gb.bi);
  }
  const na = aTexts.length, nb = bTexts.length;
  const countSim = (na && nb) ? Math.min(na, nb) / Math.max(na, nb) : 0.0;
  const la = aTexts.reduce((acc, t) => acc + t.length, 0);
  const lb = bTexts.reduce((acc, t) => acc + t.length, 0);
  const lenSim = lengthScore(la, lb, globalRatio);

  if (mode === 'ja-zh') {
    const ha = normalizeHanzi(aTexts.join(''));
    const hb = normalizeHanzi(bTexts.join(''));
    return 0.50 * dice(ha, hb) + 0.30 * countSim + 0.20 * lenSim;
  }
  if (mode === 'same-latin') {
    const sa = aTexts.join(' ').toLowerCase().replace(/\s+/g, ' ');
    const sb = bTexts.join(' ').toLowerCase().replace(/\s+/g, ' ');
    const ta = new Set(), tb = new Set();
    for (let i = 0; i < sa.length - 2; i++) ta.add(sa.slice(i, i + 3));
    for (let i = 0; i < sb.length - 2; i++) tb.add(sb.slice(i, i + 3));
    return 0.40 * dice(ta, tb) + 0.35 * countSim + 0.25 * lenSim;
  }
  const numa = new Set(mapChars(aTexts.join(' '), CJK_DIGITS).match(RE_NUM) || []);
  const numb = new Set(mapChars(bTexts.join(' '), CJK_DIGITS).match(RE_NUM) || []);
  const nd = (numa.size && numb.size) ? dice(numa, numb) : countSim;
  return 0.50 * countSim + 0.35 * lenSim + 0.15 * nd;
}

export function alignChaptersMultilingual(aChs, bChs, mode = 'auto', minSim = 0.2) {
  if (!aChs.length || !bChs.length) return [];
  const sampleA = aChs.slice(0, 3).flatMap((c) => c.slice(0, 30));
  const sampleB = bChs.slice(0, 3).flatMap((c) => c.slice(0, 30));
  const resolved = resolvePairMode(sampleA, sampleB, mode);
  const totA = aChs.reduce((acc, c) => acc + c.reduce((s, t) => s + t.length, 0), 0);
  const totB = bChs.reduce((acc, c) => acc + c.reduce((s, t) => s + t.length, 0), 0);
  const globalRatio = (totA && totB) ? totB / totA : 1.0;

  const n = aChs.length, m = bChs.length;
  const S = Array.from({ length: n }, (_, i) =>
    Array.from({ length: m }, (_, j) => chapterSimMultilingual(aChs[i], bChs[j], resolved, globalRatio))
  );
  const effMin = resolved === 'same-cjk' ? minSim : Math.max(0.25, minSim);

  const dp = Array.from({ length: n + 1 }, () => new Float64Array(m + 1));
  const bk = Array.from({ length: n + 1 }, () => new Array(m + 1).fill(null));
  for (let i = 1; i <= n; i++) {
    for (let j = 1; j <= m; j++) {
      let best = dp[i - 1][j], how = 'a';
      if (dp[i][j - 1] > best) { best = dp[i][j - 1]; how = 'b'; }
      if (S[i - 1][j - 1] >= effMin && dp[i - 1][j - 1] + S[i - 1][j - 1] > best) {
        best = dp[i - 1][j - 1] + S[i - 1][j - 1];
        how = 'm';
      }
      dp[i][j] = best;
      bk[i][j] = how;
    }
  }
  const res = [];
  let i = n, j = m;
  while (i > 0 && j > 0) {
    const how = bk[i][j];
    if (how === 'm') {
      res.push({ ai: i - 1, bj: j - 1, sim: S[i - 1][j - 1] });
      i--; j--;
    } else if (how === 'a') i--;
    else j--;
  }
  res.reverse();
  return res;
}
