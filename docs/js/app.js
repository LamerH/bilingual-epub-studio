import { analyzeMerge, buildFromSession, getSessionStats, inspectEpub } from './merge.js';
import { posixBasename } from './epub.js';

const state = {
  mode: 'embed',   // 'embed' | 'swap'
  fileA: null,     // { name, buf }
  fileB: null,     // { name, buf }
  session: null,   // returned by analyzeMerge()
  baseFileName: 'bilingual.epub',
  filter: 'all',   // 'all' | 'pending' | 'adjusted' | 'skipped'
  outputBytes: null,
  outputName: 'bilingual_output.epub',
  report: null,
};

const $ = (id) => document.getElementById(id);

function escapeHtml(s) {
  return String(s || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function updateModeUI() {
  const isEmbed = state.mode === 'embed';
  $('tab-embed').classList.toggle('active', isEmbed);
  $('tab-swap').classList.toggle('active', !isEmbed);

  $('field-base').classList.toggle('hidden', !isEmbed);
  $('field-order').classList.toggle('hidden', !isEmbed);
  $('field-lang').classList.toggle('hidden', !isEmbed);
  $('field-filter').classList.toggle('hidden', !isEmbed);
  $('adv-anchors').classList.toggle('hidden', !isEmbed);
  $('field-extras').classList.toggle('hidden', isEmbed);

  $('role-a').textContent = isEmbed ? '书籍 A · 原文 / 来源' : '双语底本 EPUB';
  $('role-b').textContent = isEmbed ? '书籍 B · 译文 / 目标' : '目标译文 EPUB';
  if (!state.fileA) {
    $('title-a').textContent = isEmbed ? '点击或拖拽原文 EPUB 到此处' : '点击或拖拽双语底本 EPUB 到此处';
  }
  if (!state.fileB) {
    $('title-b').textContent = isEmbed ? '点击或拖拽译文 EPUB 到此处' : '点击或拖拽目标译文 EPUB 到此处';
  }
  updatePreviewOrder();
}

function updatePreviewOrder() {
  const orderChoice = document.querySelector('input[name="orderChoice"]:checked')?.value || 'source-first';
  const disp = $('opt-display').value;
  const rawLbl = ($('opt-fold-label').value || '').trim();
  const label = rawLbl || (disp === 'popup' ? '译' : '译文');
  $('fold-label-row').classList.toggle('hidden', disp === 'parallel');

  const box = $('preview-lines');
  if (disp === 'popup') {
    $('preview-label').innerHTML = 'EPUB3 弹窗译文预览（Koodo / Apple Books 原生弹窗：试着点击段尾的 <code>[' + escapeHtml(label) + ']</code>！）';
    box.innerHTML = `
      <p class="preview-src primary">別に、<ruby>仙台<rt>せんだい</rt></ruby>さんでなければならないという理由はない。<button type="button" class="preview-noteref" id="preview-popup-btn">${escapeHtml(label)}</button></p>
      <div class="preview-popup-bubble hidden" id="preview-popup-bubble">其实也没有非要仙台同学不可的理由。（再次点击关闭）</div>`;
    const btn = $('preview-popup-btn');
    const bub = $('preview-popup-bubble');
    if (btn && bub) btn.addEventListener('click', () => bub.classList.toggle('hidden'));
    return;
  }

  if (disp === 'details') {
    $('preview-label').innerHTML = '原生 <code>&lt;details&gt;</code> 折叠预览（原文清晰展示，点击下方展开译文）';
    const srcHtml = '<p class="preview-src primary">別に、<ruby>仙台<rt>せんだい</rt></ruby>さんでなければならないという理由はない。</p>';
    const transHtml = `<details class="preview-fold"><summary>${escapeHtml(label)}</summary><p class="preview-trans">其实也没有非要仙台同学不可的理由。</p></details>`;
    box.innerHTML = (state.mode === 'swap' || orderChoice === 'source-first')
      ? srcHtml + transHtml
      : transHtml + srcHtml;
    return;
  }

  $('preview-label').innerHTML = '双语视觉效果预览（原文 <code>opacity: 0.4</code> 柔和淡色，译文正常高对比度）';
  const srcHtml = '<p class="preview-src">別に、<ruby>仙台<rt>せんだい</rt></ruby>さんでなければならないという理由はない。</p>';
  const transHtml = '<p class="preview-trans">其实也没有非要仙台同学不可的理由。</p>';
  box.innerHTML = (state.mode === 'swap' || orderChoice === 'source-first')
    ? srcHtml + transHtml
    : transHtml + srcHtml;
}

function updateReadyState() {
  const ready = !!(state.fileA && state.fileB);
  $('btn-analyze').disabled = !ready;
  $('ready-hint').textContent = ready
    ? '两本 EPUB 已就绪，点击开始对齐分析'
    : '请先选择两本 EPUB 文件';
}

async function handleFile(slot, file) {
  if (!file) return;
  const buf = await file.arrayBuffer();
  const dz = $(slot === 'a' ? 'dz-a' : 'dz-b');
  const titleEl = $(slot === 'a' ? 'title-a' : 'title-b');
  const metaEl = $(slot === 'a' ? 'meta-a' : 'meta-b');

  if (slot === 'a') state.fileA = { name: file.name, buf };
  else state.fileB = { name: file.name, buf };

  dz.classList.add('loaded');
  titleEl.textContent = file.name;
  metaEl.textContent = `${(file.size / 1024 / 1024).toFixed(2)} MB · 正在扫描章节…`;
  updateReadyState();

  try {
    const info = await inspectEpub(buf);
    metaEl.textContent = `${(file.size / 1024 / 1024).toFixed(2)} MB · ${info.spineCount} 个页面 / ${info.chapters.length} 个正文章节`;
  } catch (err) {
    metaEl.textContent = `解析提示: ${err.message}`;
  }
}

function bindDropzone(slot, dzId, inputId) {
  const dz = $(dzId);
  const input = $(inputId);
  input.addEventListener('change', (e) => handleFile(slot, e.target.files[0]));
  dz.addEventListener('dragover', (e) => { e.preventDefault(); dz.classList.add('dragover'); });
  dz.addEventListener('dragleave', () => dz.classList.remove('dragover'));
  dz.addEventListener('drop', (e) => {
    e.preventDefault();
    dz.classList.remove('dragover');
    if (e.dataTransfer.files[0]) handleFile(slot, e.dataTransfer.files[0]);
  });
}

function parseManualAnchors(text) {
  const out = {};
  for (const rawLine of text.split(/\r?\n/)) {
    const line = rawLine.trim();
    if (!line || !line.includes(':')) continue;
    const idx = line.indexOf(':');
    const file = line.slice(0, idx).trim();
    const pairs = [];
    for (const tok of line.slice(idx + 1).split(/[,\s]+/)) {
      const m = tok.match(/^(\d+)=(\d+)$/);
      if (m) pairs.push([Number(m[1]), Number(m[2])]);
    }
    if (file && pairs.length) out[file] = pairs;
  }
  return out;
}

function setProgress(pct, msg) {
  $('progress-wrap').classList.add('show');
  $('progress-fill').style.width = `${pct}%`;
  $('progress-text').textContent = `${pct}% — ${msg}`;
}

function updateStatsBar() {
  if (!state.session) return;
  const st = getSessionStats(state.session);
  $('st-applied').textContent = st.applied;
  $('st-applied-lbl').textContent = state.session.cfg.mode === 'embed' ? '将嵌入段落' : '将替换段落';
  $('st-chapters').textContent = st.matchedChapters;
  $('st-flagged').textContent = st.flagged;
  $('st-resolved').textContent = `${st.resolved} / ${st.flagged}`;
}

function statusBadgeInfo(d) {
  if (d.status === 'confirmed') return { cls: 'badge-confirmed', text: '✓ 已确认采用' };
  if (d.status === 'adjusted') return { cls: 'badge-adjusted', text: '✎ 已调整匹配' };
  if (d.status === 'skipped') return { cls: 'badge-skipped', text: '✕ 已跳过（保留母版）' };
  if (d.flagReason === 'unmatched_base') return { cls: 'badge-pending', text: '待处理 · 未匹配' };
  if (d.flagReason === 'low_sim_skipped') return { cls: 'badge-pending', text: '待处理 · 低相似度已暂跳' };
  return { cls: 'badge-pending', text: '待复查' };
}

function charLen(text) {
  return (text || '').replace(/\s+/g, '').length;
}

function buildDropdownOptions(plan, d) {
  const opts = [];
  const seen = new Set();
  const addOpt = (indices, labelPrefix) => {
    const val = indices.join(',');
    if (seen.has(val)) return;
    seen.add(val);
    const preview = indices.map((j) => plan.bTexts[j] || '').join(' | ');
    const short = preview.length > 52 ? preview.slice(0, 52) + '…' : preview;
    const idxTag = indices.map((j) => `#${j}`).join('+');
    opts.push({ val, label: `${labelPrefix}${idxTag}: ${short}` });
  };

  if (d.origB.length > 1) {
    addOpt(d.origB, '[原自动合并] ');
  }
  if (d.b.length > 1) {
    addOpt(d.b, `[当前已并 ${d.b.length} 段] `);
  }

  const center = d.b.length ? d.b[0] : d.approxB;
  const lo = Math.max(0, center - 8);
  const hi = Math.min(plan.bTexts.length - 1, center + 8);
  for (let j = lo; j <= hi; j++) {
    const delta = j - center;
    const tag = delta === 0 ? '[当前起点] ' : (delta > 0 ? `[+${delta}] ` : `[${delta}] `);
    addOpt([j], tag);
  }
  return opts;
}

function renderRightColBody(plan, d, isSkipped) {
  const snippet = (idx) => {
    const t = plan.bTexts[idx] || '';
    return t.length > 68 ? t.slice(0, 68) + '…' : t;
  };

  if (isSkipped || !d.b.length) {
    const mainText = d.b.length
      ? `<div class="rv-text muted-strike">${escapeHtml(d.b.map((j) => plan.bTexts[j] || '').join('\n'))}</div>`
      : '<div class="rv-text muted-strike">（当前无对照段落，可点下方选用或通过下拉框选择）</div>';
    const approx = d.approxB;
    const ghostHint = (approx >= 0 && approx < plan.bTexts.length)
      ? `<div class="rv-ghost rv-ghost-bottom">
           <span class="rv-ghost-text">参考 #${approx}: ${escapeHtml(snippet(approx))}</span>
           <button type="button" class="rv-mini-btn" data-act="pick-approx" data-idx="${approx}">+ 选用 #${approx}</button>
         </div>`
      : '';
    return mainText + ghostHint;
  }

  const bs = [...d.b].sort((x, y) => x - y);
  const firstB = bs[0];
  const lastB = bs[bs.length - 1];

  const topGhost = firstB > 0
    ? `<div class="rv-ghost rv-ghost-top">
         <span class="rv-ghost-text">#${firstB - 1}: ${escapeHtml(snippet(firstB - 1))}</span>
         <button type="button" class="rv-mini-btn" data-act="add-prev">▲ 并入上一段</button>
       </div>`
    : '';

  const segsHtml = bs.map((j, pos) => {
    const canRemove = bs.length > 1 && (pos === 0 || pos === bs.length - 1);
    const delBtn = canRemove
      ? `<button type="button" class="rv-seg-del" data-act="remove-b" data-idx="${j}" title="移除该段">移除</button>`
      : '';
    return `
      <div class="rv-seg">
        <div class="rv-seg-hdr"><span>#${j}</span>${delBtn}</div>
        <div class="rv-text">${escapeHtml(plan.bTexts[j] || '')}</div>
      </div>`;
  }).join('');

  const bottomGhost = lastB + 1 < plan.bTexts.length
    ? `<div class="rv-ghost rv-ghost-bottom">
         <span class="rv-ghost-text">#${lastB + 1}: ${escapeHtml(snippet(lastB + 1))}</span>
         <button type="button" class="rv-mini-btn" data-act="add-next">▼ 并入下一段</button>
       </div>`
    : '';

  return topGhost + `<div class="rv-seg-list">${segsHtml}</div>` + bottomGhost;
}

function renderSingleItemHtml(plan, d, planIdx, decIdx) {
  const badge = statusBadgeInfo(d);
  const stCls = d.status === 'confirmed' ? 'st-confirmed'
    : d.status === 'adjusted' ? 'st-adjusted'
      : d.status === 'skipped' ? 'st-skipped' : '';

  const baseIdxLabel = d.a.map((i) => `#${i}`).join(' + ');
  const baseText = d.a.map((i) => plan.aTexts[i] || '').join('\n');
  const baseChars = charLen(baseText);

  const isSkipped = d.action === 'skip' || !d.b.length;
  const sortedB = [...d.b].sort((x, y) => x - y);
  const secIdxLabel = sortedB.length ? sortedB.map((j) => `#${j}`).join(' + ') : '无匹配';
  const secChars = isSkipped ? 0 : charLen(sortedB.map((j) => plan.bTexts[j] || '').join(''));
  const liveShape = `${d.a.length}:${isSkipped ? 0 : sortedB.length}`;

  const curVal = sortedB.join(',');
  const optionsHtml = [
    '<option value="">— 快速跳转起点（前后 ±8 段）—</option>',
    ...buildDropdownOptions(plan, d).map((o) =>
      `<option value="${o.val}" ${!isSkipped && o.val === curVal ? 'selected' : ''}>${escapeHtml(o.label)}</option>`
    ),
  ].join('');

  const leftTitle = state.session.cfg.mode === 'swap' ? `旧双语母版段落 (${baseIdxLabel})` : `母版段落 (${baseIdxLabel})`;
  const rightTitle = state.session.cfg.mode === 'swap' ? `目标译文对照段落 (${secIdxLabel})` : `提取的对照段落 (${secIdxLabel})`;
  const canReset = d.status === 'adjusted' && sortedB.join(',') !== d.origB.join(',');

  return `
    <div class="rv-item ${stCls}" data-plan="${planIdx}" data-dec="${decIdx}">
      <div class="rv-meta">
        <span class="badge ${badge.cls}">${badge.text}</span>
        <span class="badge badge-neutral">相似度 ${d.sim}</span>
        <span class="badge badge-neutral">比例 ${liveShape}</span>
        <span class="badge badge-neutral">长度：左 ${baseChars} ↔ 右 ${secChars}</span>
      </div>
      <div class="rv-cols">
        <div class="rv-col">
          <div class="rv-col-hdr">${escapeHtml(leftTitle)}</div>
          <div class="rv-text">${escapeHtml(baseText)}</div>
        </div>
        <div class="rv-col">
          <div class="rv-col-hdr">${escapeHtml(rightTitle)}</div>
          ${renderRightColBody(plan, d, isSkipped)}
        </div>
      </div>
      <div class="rv-controls">
        <button type="button" class="rv-btn btn-ok ${d.status === 'confirmed' ? 'active' : ''}" data-act="confirm" ${d.b.length ? '' : 'disabled'}>✓ 确认采用当前配对</button>
        <select class="rv-select" data-act="adjust" aria-label="快速跳转起点段落">${optionsHtml}</select>
        ${canReset ? '<button type="button" class="rv-btn" data-act="reset">↺ 恢复自动</button>' : ''}
        <button type="button" class="rv-btn btn-skip ${d.status === 'skipped' ? 'active' : ''}" data-act="skip">✕ 跳过（仅保留母版）</button>
      </div>
    </div>`;
}

function matchesFilter(d) {
  if (state.filter === 'all') return true;
  if (state.filter === 'pending') return d.status === 'pending';
  if (state.filter === 'adjusted') return d.status === 'adjusted';
  if (state.filter === 'skipped') return d.status === 'skipped' || d.action === 'skip';
  return true;
}

function renderReviewPanel() {
  if (!state.session) return;
  updateStatsBar();
  const listEl = $('rv-list');
  const htmlParts = [];
  let shownCount = 0;

  state.session.chapterPlans.forEach((plan, planIdx) => {
    const flaggedItems = [];
    plan.decisions.forEach((d, decIdx) => {
      if (d.flagged && matchesFilter(d)) flaggedItems.push({ d, decIdx });
    });
    if (!flaggedItems.length) return;
    shownCount += flaggedItems.length;

    const itemsHtml = flaggedItems
      .map(({ d, decIdx }) => renderSingleItemHtml(plan, d, planIdx, decIdx))
      .join('');

    const baseLbl = plan.baseFiles && plan.baseFiles.length > 1
      ? `${posixBasename(plan.baseFile)} (+${plan.baseFiles.length - 1})`
      : posixBasename(plan.baseFile);
    const secLbl = plan.secFiles && plan.secFiles.length > 1
      ? `${posixBasename(plan.secFile)} (+${plan.secFiles.length - 1})`
      : posixBasename(plan.secFile);

    htmlParts.push(`
      <details class="rv-chapter" open>
        <summary>
          <span>${escapeHtml(baseLbl)} ← ${escapeHtml(secLbl)}</span>
          <span class="badge badge-neutral">${flaggedItems.length} 条 · 章节相似度 ${plan.chapterSimilarity}</span>
        </summary>
        <div class="rv-ch-body">${itemsHtml}</div>
      </details>`);
  });

  if (!shownCount) {
    listEl.innerHTML = state.filter === 'all'
      ? '<p class="dz-meta" style="padding:12px 0;">🎉 太棒了！所有段落对齐置信度都很高，没有待复查段落，可直接点击「导出 EPUB」。</p>'
      : '<p class="dz-meta" style="padding:12px 0;">当前筛选条件下没有条目。</p>';
  } else {
    listEl.innerHTML = htmlParts.join('');
  }
}

function renderChapterSummaryTable() {
  if (!state.session) return;
  const rows = state.session.chapterPlans.map((plan) => {
    const applied = plan.decisions.filter((d) => d.action === 'apply' && d.b.length).length;
    const flagged = plan.decisions.filter((d) => d.flagged).length;
    const bLabel = (plan.baseFiles || [plan.baseFile]).join(' + ');
    const sLabel = (plan.secFiles || [plan.secFile]).join(' + ');
    return `<tr><td>${escapeHtml(bLabel)}</td><td>${escapeHtml(sLabel)}</td><td>${plan.chapterSimilarity}</td><td>${applied}</td><td>${flagged}</td></tr>`;
  }).join('');
  const extraRows = state.session.unmatchedBaseFiles.map((f) =>
    `<tr><td>${escapeHtml(f)}</td><td><em>仅保留母版（如特典/版权页）</em></td><td>-</td><td>0</td><td>0</td></tr>`
  ).join('');
  $('chapter-table-wrap').innerHTML = `
    <table class="rep-table">
      <thead><tr><th>母版章节</th><th>对照章节</th><th>章节相似度</th><th>对齐段数</th><th>待复查</th></tr></thead>
      <tbody>${rows}${extraRows}</tbody>
    </table>`;
}

async function runAnalyze() {
  if (!state.fileA || !state.fileB) return;
  $('btn-analyze').disabled = true;
  $('review-card').classList.remove('show');
  $('export-status').classList.remove('show');
  setProgress(2, '开始分析…');

  try {
    let baseFile = state.fileA;
    let secFile = state.fileB;
    let order = 'secondary-first';
    let srcRole = 'secondary';

    if (state.mode === 'embed') {
      const baseChoice = document.querySelector('input[name="baseChoice"]:checked').value;
      const orderChoice = document.querySelector('input[name="orderChoice"]:checked').value;
      if (baseChoice === 'b') {
        baseFile = state.fileB;
        secFile = state.fileA;
        srcRole = 'secondary'; // Book A (secondary) is Original -> opacity: 0.4
        order = orderChoice === 'source-first' ? 'secondary-first' : 'base-first';
      } else {
        baseFile = state.fileA;
        secFile = state.fileB;
        srcRole = 'base';      // Book A (base) is Original -> opacity: 0.4
        order = orderChoice === 'source-first' ? 'base-first' : 'secondary-first';
      }
    }

    const opts = {
      mode: state.mode,
      langPair: $('opt-lang').value,
      order,
      srcRole,
      extractFilter: $('opt-filter').value,
      display: $('opt-display').value,
      foldLabel: ($('opt-fold-label').value || '').trim(),
      extras: $('opt-extras').checked,
      manualAnchors: parseManualAnchors($('opt-anchors').value),
    };

    const session = await analyzeMerge(baseFile.buf, secFile.buf, opts, setProgress);
    state.session = session;
    state.baseFileName = baseFile.name;
    state.outputBytes = null;
    state.report = null;
    state.filter = 'all';
    $('btn-download-report').disabled = true;

    // Reset filter pills
    document.querySelectorAll('#rv-filters .pill-btn').forEach((b) => {
      b.classList.toggle('active', b.dataset.filter === 'all');
    });

    renderReviewPanel();
    renderChapterSummaryTable();
    $('review-card').classList.add('show');
    $('review-card').scrollIntoView({ behavior: 'smooth', block: 'start' });
  } catch (err) {
    setProgress(0, `分析出错：${err.message}`);
    console.error(err);
  } finally {
    $('btn-analyze').disabled = false;
  }
}

async function runExport() {
  if (!state.session) return;
  $('btn-export-top').disabled = true;
  $('btn-export-bottom').disabled = true;
  setProgress(5, '正在根据校对结果生成 EPUB…');

  try {
    // Allow switching display mode (parallel / popup / details) before export without losing manual review edits
    const disp = $('opt-display').value;
    state.session.cfg.display = disp;
    state.session.cfg.foldTranslation = disp === 'details';
    state.session.cfg.foldLabel = ($('opt-fold-label').value || '').trim();

    const { bytes, report, errors } = await buildFromSession(state.session, setProgress);
    state.outputBytes = bytes;
    state.report = report;
    const stem = state.baseFileName.replace(/\.epub$/i, '');
    const suffix = disp === 'popup' ? '_bilingual_popup.epub' : (disp === 'details' ? '_bilingual_fold.epub' : '_bilingual.epub');
    state.outputName = `${stem}${suffix}`;

    $('btn-download-report').disabled = false;
    const stBox = $('export-status');
    stBox.classList.add('show');
    stBox.classList.toggle('has-err', errors.length > 0);
    const count = report.summary?.paragraphs_replaced ?? 0;
    $('export-status-text').textContent = errors.length
      ? `已导出 ${state.outputName}（写入 ${count} 段），但检测到 ${errors.length} 个 XML 错误`
      : `✓ 已导出 ${state.outputName} · 写入 ${count} 段 · 严格 XML 校验 0 错误`;

    downloadBlob(new Blob([bytes], { type: 'application/epub+zip' }), state.outputName);
  } catch (err) {
    setProgress(0, `导出出错：${err.message}`);
    console.error(err);
  } finally {
    $('btn-export-top').disabled = false;
    $('btn-export-bottom').disabled = false;
  }
}

function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}

// Event delegation for review cards (fast, smooth, preserves scroll position)
$('rv-list').addEventListener('click', (e) => {
  const btn = e.target.closest('button[data-act]');
  if (!btn || !state.session) return;
  const card = btn.closest('.rv-item');
  const planIdx = Number(card.dataset.plan);
  const decIdx = Number(card.dataset.dec);
  const plan = state.session.chapterPlans[planIdx];
  const d = plan.decisions[decIdx];

  const act = btn.dataset.act;
  if (act === 'confirm') {
    if (!d.b.length) return;
    d.action = 'apply';
    d.status = 'confirmed';
  } else if (act === 'skip') {
    d.action = 'skip';
    d.status = 'skipped';
  } else if (act === 'add-prev') {
    const bs = [...d.b].sort((x, y) => x - y);
    if (bs.length && bs[0] > 0) {
      d.b = [bs[0] - 1, ...bs];
      d.action = 'apply';
      d.status = 'adjusted';
    }
  } else if (act === 'add-next') {
    const bs = [...d.b].sort((x, y) => x - y);
    if (bs.length && bs[bs.length - 1] + 1 < plan.bTexts.length) {
      d.b = [...bs, bs[bs.length - 1] + 1];
      d.action = 'apply';
      d.status = 'adjusted';
    }
  } else if (act === 'remove-b') {
    const remIdx = Number(btn.dataset.idx);
    if (d.b.length > 1) {
      d.b = d.b.filter((x) => x !== remIdx);
      d.action = 'apply';
      d.status = 'adjusted';
    }
  } else if (act === 'pick-approx') {
    const idx = Number(btn.dataset.idx);
    if (idx >= 0 && idx < plan.bTexts.length) {
      d.b = [idx];
      d.action = 'apply';
      d.status = 'adjusted';
    }
  } else if (act === 'reset') {
    d.b = [...d.origB];
    d.action = d.b.length ? 'apply' : 'skip';
    d.status = 'pending';
  }

  // Re-render only this single card in place so scroll doesn't jump
  if (matchesFilter(d)) {
    card.outerHTML = renderSingleItemHtml(plan, d, planIdx, decIdx);
  } else {
    card.remove();
  }
  updateStatsBar();
});

$('rv-list').addEventListener('change', (e) => {
  const sel = e.target.closest('select[data-act="adjust"]');
  if (!sel || !state.session || !sel.value) return;
  const card = sel.closest('.rv-item');
  const planIdx = Number(card.dataset.plan);
  const decIdx = Number(card.dataset.dec);
  const plan = state.session.chapterPlans[planIdx];
  const d = plan.decisions[decIdx];

  d.b = sel.value.split(',').map(Number);
  d.action = 'apply';
  d.status = 'adjusted';

  card.outerHTML = renderSingleItemHtml(plan, d, planIdx, decIdx);
  updateStatsBar();
});

$('rv-filters').addEventListener('click', (e) => {
  const btn = e.target.closest('.pill-btn');
  if (!btn) return;
  state.filter = btn.dataset.filter;
  document.querySelectorAll('#rv-filters .pill-btn').forEach((b) => b.classList.toggle('active', b === btn));
  renderReviewPanel();
});

$('btn-confirm-all').addEventListener('click', () => {
  if (!state.session) return;
  for (const plan of state.session.chapterPlans) {
    for (const d of plan.decisions) {
      if (d.flagged && d.status === 'pending' && d.b.length) {
        d.action = 'apply';
        d.status = 'confirmed';
      }
    }
  }
  renderReviewPanel();
});

$('tab-embed').addEventListener('click', () => { state.mode = 'embed'; updateModeUI(); });
$('tab-swap').addEventListener('click', () => { state.mode = 'swap'; updateModeUI(); });
document.querySelectorAll('input[name="orderChoice"]').forEach((r) => r.addEventListener('change', updatePreviewOrder));
$('opt-display').addEventListener('change', updatePreviewOrder);
$('opt-fold-label').addEventListener('input', updatePreviewOrder);
$('btn-analyze').addEventListener('click', runAnalyze);
$('btn-export-top').addEventListener('click', runExport);
$('btn-export-bottom').addEventListener('click', runExport);
$('btn-redownload').addEventListener('click', () => {
  if (state.outputBytes) downloadBlob(new Blob([state.outputBytes], { type: 'application/epub+zip' }), state.outputName);
});
$('btn-download-report').addEventListener('click', () => {
  if (!state.report) return;
  const json = JSON.stringify(state.report, null, 2);
  downloadBlob(new Blob([json], { type: 'application/json;charset=utf-8' }), state.outputName.replace(/\.epub$/i, '.report.json'));
});

bindDropzone('a', 'dz-a', 'file-a');
bindDropzone('b', 'dz-b', 'file-b');
updateModeUI();
updateReadyState();
