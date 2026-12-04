/* Data Workbench studio — browser interface. Talks only to the local server. */
'use strict';

const ROW = 30, HEAD = 51, GUTTER = 58, BLOCK = 200;
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const clone = v => JSON.parse(JSON.stringify(v));
const fmt = n => Number(n || 0).toLocaleString();
const plural = (n, word, many) => `${fmt(n)} ${n === 1 ? word : (many || word + 's')}`;
const clip = (s, n) => { s = String(s); return s.length > n ? s.slice(0, n - 1) + '…' : s; };
const debounce = (fn, ms) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };

const S = {
  boot: null, docs: [], active: null, meta: null,
  cache: { rev: -1, doc: null, blocks: new Map(), pending: new Set(), total: 0 },
  widths: {}, sel: { cols: [], rows: new Set(), anchor: null, cell: null },
  tool: null, form: null, preview: null, previewBusy: false, overlay: {}, ghost: [],
  steps: [], panel: 'insights', scope: 'all', advanced: false, drawer: null,
  rail: 'tools', railQuery: '', closed: new Set(), files: null, editing: null,
  frozen: {}, cleanup: null,
};

/* Public demo (python -m workbench.demo): only the built-in sample data, nothing from the visitor's computer. */
const DEMO_REPO = 'https://github.com/King3000-data/data-workbench';
const DEMO_OFF = 'Uploads and your own files are turned off in this public demo, which runs only on made-up sample data. Download Data Workbench to use it with your own files.';
const isDemo = () => !!(S.boot && S.boot.demo);
/* Downloads a file the server made (a table or a report) through a plain link, so the browser saves it. */
function download(url) {
  const a = document.createElement('a');
  a.href = url + (url.includes('?') ? '&' : '?') + 'token=' + encodeURIComponent(window.DW_TOKEN);
  a.download = '';
  document.body.appendChild(a); a.click(); a.remove();
}
function downloadTable(format) { if (S.meta) download(`/api/download?doc=${S.active}&format=${format}`); }
function demoEnded() {
  if ($('#engineGone')) return;
  S.stopped = true;
  const bar = document.createElement('div');
  bar.id = 'engineGone'; bar.className = 'engine-gone';
  bar.innerHTML = '<b>This demo session has ended.</b> Sessions close after a while without use. <button class="btn small" id="demoReload">Start a fresh one</button>';
  document.body.prepend(bar);
  $('#demoReload').onclick = () => location.reload();
}
/* The demo's guided path: four steps that show what the app does, ticked off as the visitor goes. */
const GUIDE = [
  ['clean', 'Clean everything', () => cleanEverything(false)],
  ['insights', 'Read the Insights briefing', () => setMode('insights')],
  ['predict', 'Predict who is at risk', () => setMode('predict')],
  ['sql', 'Ask it in SQL', () => setMode('sql')],
];
function guideDone(step) {
  if (!isDemo()) return;
  S.guide = S.guide || new Set();
  S.guide.add(step);
  renderGuide();
}
function renderGuide() {
  const el = $('#demoGuide');
  if (!el) return;
  el.hidden = !isDemo() || !S.meta || S.guideClosed;
  if (el.hidden) return;
  const done = S.guide || new Set();
  const next = GUIDE.find(g => !done.has(g[0]));
  el.innerHTML = `<span class="guide-title">${next ? 'Try it' : 'You have seen the main tour'}</span>
    <ol>${GUIDE.map(([id, label], i) => `<li class="${done.has(id) ? 'done' : next && next[0] === id ? 'next' : ''}"><button data-guide="${id}"><span class="n">${done.has(id) ? '✓' : i + 1}</span>${esc(label)}</button></li>`).join('')}</ol>
    ${next ? '' : '<span class="guide-more">Next: <button class="link" data-guide-more="analyze">charts and forecasts</button> · <button class="link" data-guide-more="sample">another dataset</button></span>'}
    <button class="icon-btn guide-x" aria-label="Hide these steps" title="Hide these steps"><svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6 6 18"/></svg></button>`;
  $$('[data-guide]', el).forEach(b => b.onclick = () => GUIDE.find(g => g[0] === b.dataset.guide)[2]());
  $$('[data-guide-more]', el).forEach(b => b.onclick = () => b.dataset.guideMore === 'sample' ? loadSample() : setMode('analyze'));
  $('.guide-x', el).onclick = () => { S.guideClosed = true; renderGuide(); };
  const cur = $('li.next', el);
  if (cur && phone()) el.scrollLeft = Math.max(0, cur.offsetLeft - 8);
}
function demoBanner() {
  const bar = document.createElement('div');
  bar.className = 'demo-banner';
  bar.innerHTML = `<span class="demo-pill">Live demo</span><span class="demo-short">Made-up sample data only</span><span class="demo-text">Runs only on made-up sample data. Uploads are off, and nothing you do is kept.</span>
    <button class="link" id="demoSamples">Load a sample dataset</button><a href="${DEMO_REPO}" target="_blank" rel="noopener">Source code</a>`;
  document.body.prepend(bar);
  document.documentElement.classList.add('demo');
  $('#demoSamples').onclick = () => loadSample();
}

/* ================================================================ server */
async function api(name, payload = {}) {
  let res;
  try {
    res = await fetch('/api/' + name, {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-DW-Token': window.DW_TOKEN },
      body: JSON.stringify(payload),
    });
  } catch {
    throw new Error("Data Workbench isn't responding. If this keeps happening, close this window and open Data Workbench again.");
  }
  let data;
  try { data = await res.json(); } catch { data = { error: 'The studio stopped responding. Start Data Workbench again.' }; }
  if (data.expired) demoEnded();
  if (!res.ok || data.error) throw new Error(data.error || res.statusText);
  return data;
}
async function attempt(fn, quiet) {
  try { return await fn(); } catch (err) { S.lastError = err.message; if (!quiet) toast(err.message, 'error'); return null; }
}
/* When a screen can't load: say why and offer to try again (never an endless spinner). */
function failCard(host, what, retry) {
  host.innerHTML = `<div class="chart-card fail-card"><h3>${esc(what)} didn't load</h3><p class="sub">${esc(S.lastError || 'The request did not finish.')}</p><button class="btn primary" id="failRetry">Try again</button></div>`;
  $('#failRetry', host).onclick = retry;
}
/* A spinner that shows it's alive: "Still working… 6s" after a few seconds. */
function busy(host, text = 'Loading') {
  const t0 = Date.now();
  host.innerHTML = `<div class="chart-card busy-card"><span class="spin"></span> <span class="busy-text">${esc(text)}…</span></div>`;
  const tick = setInterval(() => {
    const el = $('.busy-text', host);
    if (!el) return clearInterval(tick);
    const s = Math.round((Date.now() - t0) / 1000);
    if (s >= 4) el.textContent = `Still working… ${s}s`;
  }, 1000);
}
function engineGone() {
  if (isDemo()) return demoEnded();
  if ($('#engineGone')) return;
  const bar = document.createElement('div');
  bar.id = 'engineGone'; bar.className = 'engine-gone';
  bar.innerHTML = '<b>Data Workbench has stopped.</b> Open it again from its icon and this window reconnects by itself (or just close it). Tables opened from files come back from the Files panel or your saved project.';
  document.body.prepend(bar);
  // any answer from this address means it's running again (with a new key): reload to pick it up
  const poll = setInterval(async () => {
    try { await fetch('/api/ping', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }); clearInterval(poll); location.reload(); } catch { /* still stopped */ }
  }, 3000);
}
function reportClientError(message, where) {
  try { fetch('/api/client_error', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-DW-Token': window.DW_TOKEN }, body: JSON.stringify({ message, where }) }); } catch { /* ignore */ }
}
window.addEventListener('error', e => reportClientError(e.message, `${(e.filename || '').split('/').pop()}:${e.lineno}`));
window.addEventListener('unhandledrejection', e => reportClientError(String(e.reason && e.reason.message || e.reason), 'promise'));

/* ================================================================ basics */
function toast(message, kind = '', action) {
  const el = document.createElement('div');
  el.className = 'toast ' + kind;
  el.innerHTML = `<span>${esc(message)}</span>`;
  if (action) {
    const b = document.createElement('button');
    b.textContent = action.label;
    b.onclick = () => { action.run(); el.remove(); };
    el.appendChild(b);
  }
  $('#toasts').appendChild(el);
  setTimeout(() => el.remove(), kind === 'error' ? 9000 : 5200);
}
function status(text) { $('#statusText').textContent = text; }
function tools() { return S.boot.catalog.tools; }
function toolById(id) { return tools().find(t => t.id === id); }
/* How to talk about the open table: W().n 'patients', W().one 'patient', W().p 'month' (from its ID and time columns). */
function W() { const m = S.meta || {}; return { n: m.noun || 'records', one: m.noun_one || 'record', p: m.period || 'period' }; }
function cols() { return S.meta ? S.meta.columns.map(c => c.name) : []; }
function doc(id) { return S.docs.find(d => d.id === id); }

function applyTheme() {
  const pref = S.boot.settings.studio.theme;
  const dark = pref === 'dark' || (pref === 'auto' && matchMedia('(prefers-color-scheme: dark)').matches);
  document.documentElement.dataset.theme = dark ? 'dark' : 'light';
  document.documentElement.dataset.motion = S.boot.settings.studio.motion === false ? 'off' : 'on';
  const tc = document.querySelector('meta[name=theme-color]'); if (tc) tc.content = dark ? '#0A1A4A' : '#DCE4FF';  // the window's title bar matches
}

/* ================================================================ phones */
/* On a narrow screen the rail (Tools, Files) and the side panel open one at a time as sheets over the page. */
const phone = () => matchMedia('(max-width: 900px)').matches;
function phoneSheet(name) {
  const app = document.querySelector('.app');
  S.sheet = name || null;
  app.classList.toggle('sheet-rail', S.sheet === 'rail');
  app.classList.toggle('sheet-inspector', S.sheet === 'inspector');
  document.documentElement.classList.toggle('sheet-open', !!S.sheet);
  const top = document.querySelector('.topbar').getBoundingClientRect().bottom;
  document.documentElement.style.setProperty('--sheet-top', Math.max(0, Math.round(top)) + 'px');
  const nav = $('#phoneNav').getBoundingClientRect();
  if (nav.height) document.documentElement.style.setProperty('--sheet-bottom', Math.max(0, Math.round(innerHeight - nav.top)) + 'px');
  $$('#phoneNav [data-sheet]').forEach(b => b.classList.toggle('on',
    (b.dataset.sheet === 'inspector' && S.sheet === 'inspector') || (S.sheet === 'rail' && b.dataset.sheet === S.rail) || (!S.sheet && b.dataset.sheet === 'home' && !S.active)));
  if (S.sheet === 'rail') renderRail();
  else if (S.sheet === 'inspector') renderInspector();
  if (!S.sheet && S.mode === 'table') setTimeout(() => paintRows(), 30);
}
function bindPhone() {
  $$('#phoneNav [data-sheet]').forEach(b => b.onclick = () => {
    const want = b.dataset.sheet;
    if (want === 'home') { phoneSheet(null); return goHome(); }
    if (want === 'inspector') {
      if (!S.meta && !(S.panel === 'tool' && S.tool)) return toast(isDemo() ? 'Load a sample dataset first; then this shows what each column holds.' : 'Open a table first.', '', isDemo() ? { label: 'Try sample data', run: loadSample } : undefined);
      return phoneSheet(S.sheet === 'inspector' ? null : 'inspector');
    }
    if (S.sheet === 'rail' && S.rail === want) return phoneSheet(null);
    S.rail = want;
    $$('.rail-switch button').forEach(x => x.classList.toggle('on', x.dataset.rail === want));
    phoneSheet('rail');
  });
  $('#sheetClose').onclick = () => phoneSheet(null);
  matchMedia('(max-width: 900px)').addEventListener('change', e => { if (!e.matches) phoneSheet(null); });
}

/* ================================================================== boot */
async function boot() {
  S.boot = await api('bootstrap');
  S.docs = S.boot.docs;
  if (isDemo()) {
    demoBanner();
    $('#saveBtn').textContent = 'Download';
    $('#saveBtn').title = 'Download this table as an Excel workbook';
  }
  applyTheme();
  matchMedia('(prefers-color-scheme: dark)').addEventListener('change', applyTheme);
  const wanted = new URLSearchParams(location.search).get('doc');
  S.active = (wanted && doc(wanted)) ? wanted : (S.docs[0] || {}).id || null;
  try {
    const saved = localStorage.getItem('dw.closedGroups');
    S.closed = new Set(saved ? JSON.parse(saved) : S.boot.catalog.groups.map(g => g.id));
  } catch { S.closed = new Set(S.boot.catalog.groups.map(g => g.id)); }
  bindChrome();
  bindPhone();
  renderRail();
  await activate(S.active);
  setInterval(poll, 2500);
  const errs = Object.entries(S.boot.plugin_errors || {});
  if (errs.length) toast(`${plural(errs.length, 'plugin')} could not load. See Settings › Plugins.`, 'error');
}


async function refreshDocs() {
  const r = await api('docs');
  S.docs = r.docs;
  if (S.active && !doc(S.active)) S.active = (S.docs[0] || {}).id || null;
  renderTabs();
}

async function activate(id) {
  S.active = id || null;
  if (S.sheet === 'rail') phoneSheet(null);
  S.sel = { cols: [], rows: new Set(), anchor: null, cell: null };
  clearPreview();
  if (S.active) {
    S.meta = await api('doc', { doc: S.active });
    const i = S.docs.findIndex(d => d.id === S.active);
    if (i >= 0) S.docs[i] = S.meta;
  } else S.meta = null;
  resetCache();
  renderTabs();
  renderView();
  renderGrid(true);
  renderGuide();
  syncInspectorSpace();
  if (S.tool && S.meta) { S.form.columns = S.form.columns.filter(c => cols().includes(c)); renderInspector(); schedulePreview(); }
  else { S.tool = null; S.panel = S.steps.length ? 'steps' : 'insights'; renderInspector(); }
  if (S.drawer) renderDrawer();
  if (S.mode === 'analyze') renderAnalyze(true);
  if (S.mode === 'predict') renderPredict(true);
  if (S.mode === 'sql') renderSql(true);
  if (S.mode === 'insights') renderBriefing(true);
  if (S.pending && S.meta) { const run = S.pending; S.pending = null; setTimeout(run, 0); }
  history.replaceState(null, '', S.active ? '?doc=' + S.active : '/');
}

async function reloadMeta(keepCache) {
  if (!S.active) return;
  S.meta = await api('doc', { doc: S.active });
  const i = S.docs.findIndex(d => d.id === S.active);
  if (i >= 0) S.docs[i] = S.meta;
  const names = cols();
  S.sel.cols = S.sel.cols.filter(c => names.includes(c));
  if (!keepCache) resetCache();
  renderTabs();
  renderView();
  renderGrid(true);
  if (S.drawer) renderDrawer();
  if (S.mode === 'analyze' && typeof renderAnalyze === 'function') renderAnalyze(!keepCache);
  if (S.mode === 'predict' && typeof renderPredict === 'function' && !keepCache) renderPredict(true);
  if (S.mode === 'sql' && typeof renderSql === 'function' && !keepCache) renderSql(true);
  if (S.mode === 'insights' && typeof renderBriefing === 'function' && !keepCache) renderBriefing(true);
}

/* Data Workbench was stopped: close this window (or say so when the browser won't let a page close itself). */
function stoppedHere() {
  S.stopped = true;
  try { window.close(); } catch { /* not allowed in a normal browser tab */ }
  document.body.innerHTML = '<div class="empty"><div><h1>Data Workbench has stopped</h1><p>You can close this window. Start it again from the Data Workbench icon.</p></div></div>';
}

async function poll() {
  if (S.stopped) return;
  const r = await attempt(() => api('ping'), true);  // also while minimized, so the engine knows the window is still open
  if (!r) { S.missedPings = (S.missedPings || 0) + 1; if (S.missedPings >= 3) engineGone(); return; }
  S.missedPings = 0;
  if (r.closing) return stoppedHere();
  if (document.hidden) return;
  const ids = Object.keys(r.docs);
  if (ids.length !== S.docs.length || ids.some(id => !doc(id))) { await refreshDocs(); if (!S.active && ids.length) activate(ids[0]); }
  if (S.active && r.docs[S.active] !== undefined && S.meta && r.docs[S.active] !== S.meta.revision) {
    await reloadMeta();
    if (S.panel === 'insights') renderInspector();
  }
}

/* ================================================================== tabs */
function renderTabs() {
  const el = $('#tabs');
  el.innerHTML = S.docs.map(d => `
    <div class="tab ${d.id === S.active ? 'on' : ''}" data-id="${d.id}" title="${esc(d.path || d.uploaded || d.label)}">
      ${d.dirty ? '<span class="dot" title="Changes not saved yet"></span>' : ''}
      <span class="name">${esc(d.label)}</span>
      <button class="x" data-close="${d.id}" aria-label="Close ${esc(d.label)}"><svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6 6 18"/></svg></button>
    </div>`).join('') + `<button class="icon-btn tab-add" id="tabAdd" title="Open a file" aria-label="Open a file"><svg viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></svg></button>`;
  $$('.tab', el).forEach(t => {
    t.onclick = e => { if (!e.target.closest('[data-close]')) activate(t.dataset.id); };
    t.ondblclick = () => renameDoc(t.dataset.id);
    t.oncontextmenu = e => { e.preventDefault(); tabMenu(t.dataset.id, e.clientX, e.clientY); };
  });
  $$('[data-close]', el).forEach(b => b.onclick = () => closeDoc(b.dataset.close));
  $('#tabAdd').onclick = () => { setRail('files'); };
  $('#undoBtn').disabled = !(S.meta && S.meta.can_undo);
  $('#redoBtn').disabled = !(S.meta && S.meta.can_redo);
  $('#saveBtn').disabled = !S.meta;
}

async function closeDoc(id) {
  const d = doc(id);
  if (d && d.dirty && !confirm(`"${d.label}" has changes that are not saved. Close it anyway?`)) return;
  await attempt(() => api('close', { doc: id }));
  await refreshDocs();
  if (S.active === id || !S.active) await activate((S.docs[0] || {}).id);
}
async function renameDoc(id) {
  const d = doc(id);
  const name = prompt('Table name (also used when other tools refer to this table):', d.label);
  if (!name || name === d.label) return;
  await attempt(async () => { await api('rename_doc', { doc: id, label: name }); await refreshDocs(); if (id === S.active) await reloadMeta(true); });
}
function tabMenu(id, x, y) {
  menu(x, y, [
    ['Rename', () => renameDoc(id)],
    ['Open in a new window', () => window.open('/?doc=' + id, '_blank')],
    ['Duplicate', async () => { const r = await attempt(() => api('duplicate', { doc: id })); if (r) { await refreshDocs(); activate(r.opened[0]); } }],
    ...((doc(id) || {}).source ? [['Refresh from source', () => refreshDoc(id)]] : []),
    '-',
    ['Close', () => closeDoc(id), 'danger'],
  ]);
}

/* ============================================================= view bar */
function renderView() {
  const m = S.meta;
  $('#viewbar').style.visibility = m ? 'visible' : 'hidden';
  if ($('#cleanupBtn')) $('#cleanupBtn').classList.toggle('on', S.panel === 'cleanup');
  if ($('#connectBtn')) $('#connectBtn').classList.toggle('on', S.panel === 'connect');
  if ($('#refreshBtn')) { $('#refreshBtn').hidden = !(m && m.source); if (m && m.source) $('#refreshBtn').title = m.source.kind === 'folder' ? `Re-read every file in ${m.source.folder} and re-run ${plural(m.replayable, 'step')}` : m.source.kind === 'sql' ? `Re-run the SQL query on the open tables and re-run ${plural(m.replayable, 'step')}` : `Re-read ${m.source.path} and re-run ${plural(m.replayable, 'step')}`; }
  if (!m) { $('#statusText').textContent = isDemo() ? 'Load a sample dataset to begin.' : 'Open a file to begin.'; return; }
  const search = $('#searchInput');
  if (document.activeElement !== search) search.value = m.query || '';
  const chips = Object.entries(m.filters || {}).map(([c, f]) => `<span class="chip" data-col="${esc(c)}"><span><b>${esc(c)}</b> ${esc(describeFilter(f))}</span><button class="x" data-unfilter="${esc(c)}" aria-label="Remove filter">×</button></span>`);
  $('#filterChips').innerHTML = chips.join('') + (chips.length > 1 ? '<button class="link" id="clearFilters">Clear all</button>' : '');
  $$('[data-unfilter]').forEach(b => b.onclick = e => { e.stopPropagation(); setFilter(b.dataset.unfilter, null); });
  $$('.chip').forEach(c => c.onclick = () => { const h = $(`.hcol[data-col="${CSS.escape(c.dataset.col)}"]`); filterPopover(c.dataset.col, h || c); });
  if ($('#clearFilters')) $('#clearFilters').onclick = () => api('view', { doc: S.active, filters: {} }).then(() => reloadMeta());
  updateSelectionInfo();
  status(`${plural(m.rows, 'row')} · ${plural(m.columns.length, 'column')}${m.visible !== m.rows ? ` · ${fmt(m.visible)} shown` : ''}${m.saved_to ? ' · last saved to ' + m.saved_to : ''}`);
  const q = Object.keys(m.review_columns || []).length;
  $('#qualityLink').textContent = m.review_columns.length ? `Quality report (${plural(m.review_columns.length, 'check')})` : 'Quality report';
}
function describeFilter(f) {
  const dates = { date_year: 'year is', date_month: 'month is', date_after: 'after', date_before: 'before' };
  if (dates[f.mode]) return `${dates[f.mode]} ${f.value}`;
  if (f.mode === 'date_between') return `between ${f.value} and ${f.end}`;
  if (f.mode === 'values') return f.values.length === 1 ? `= ${f.values[0] || '(blank)'}` : `is one of ${f.values.length}`;
  if (f.mode === 'blank' || f.mode === 'not blank') return 'is ' + f.mode;
  return `${f.mode} ${f.value}`;
}
function updateSelectionInfo() {
  const parts = [];
  if (S.sel.rows.size) parts.push(plural(S.sel.rows.size, 'row') + ' selected');
  if (S.sel.cols.length) parts.push(plural(S.sel.cols.length, 'column') + ' selected');
  $('#selectionInfo').textContent = parts.join(' · ');
}
async function setFilter(col, spec) {
  const filters = clone(S.meta.filters || {});
  if (spec) filters[col] = spec; else delete filters[col];
  await attempt(async () => { await api('view', { doc: S.active, filters }); await reloadMeta(); });
}

/* ================================================================== grid */
function resetCache() { S.cache = { rev: S.meta ? S.meta.revision : -1, doc: S.active, blocks: new Map(), pending: new Set(), total: S.meta ? S.meta.visible : 0 }; }
function colWidth(name) {
  const key = S.active + '|' + name;
  if (!S.widths[key]) S.widths[key] = Math.min(320, Math.max(92, name.length * 8 + 42));
  return S.widths[key];
}
function fitWidths(rows) {
  // Size each column once from its heading and the first rows of data (until you resize it).
  const names = cols();
  names.forEach((name, c) => {
    const key = S.active + '|' + name;
    if (S.widths['fit|' + key]) return;
    const lens = rows.map(r => (r.v[c] || '').length).sort((a, b) => a - b);
    const p90 = lens.length ? lens[Math.floor(lens.length * 0.9)] : 0;
    S.widths[key] = Math.round(Math.min(360, Math.max(80, name.length * 8 + 42, p90 * 7.4 + 22)));
    S.widths['fit|' + key] = true;
  });
}
function gridColumns() { return [...cols(), ...S.ghost]; }
function frozenCount() { return Math.min(S.frozen[S.active] || 0, cols().length); }

function renderGrid(full) {
  const grid = $('#grid'), empty = $('#empty');
  if (!S.meta) { grid.innerHTML = ''; empty.hidden = false; renderEmpty(); return; }
  empty.hidden = true;
  const names = gridColumns();
  const widths = names.map(colWidth);
  const total = GUTTER + widths.reduce((a, b) => a + b, 0);
  const frozen = frozenCount();
  const lefts = []; let acc = GUTTER; widths.forEach(w => { lefts.push(acc); acc += w; });
  if (full || !$('.grid-inner', grid)) {
    const letters = S.meta.columns;
    grid.innerHTML = `<div class="grid-inner" style="width:${total}px;height:${HEAD + S.meta.visible * ROW}px">
      <div class="ghead" style="width:${total}px">
        <div class="corner" style="width:${GUTTER}px" title="Select all rows"></div>
        ${names.map((n, i) => {
          const ghost = i >= letters.length;
          const filtered = S.meta.filters && S.meta.filters[n];
          const fz = i < frozen ? ` frozen${i === frozen - 1 ? ' frozen-edge' : ''}` : '';
          return `<div class="hcol ${S.sel.cols.includes(n) ? 'sel' : ''} ${ghost ? 'ghost' : ''}${fz}" data-col="${esc(n)}" style="width:${widths[i]}px${i < frozen ? `;left:${lefts[i]}px` : ''}" ${ghost ? 'title="New column (preview)"' : ''}>
            <div class="letter">${ghost ? 'new' : letters[i].letter}</div>
            <div class="hname"><span title="${esc(n)}">${esc(n)}</span>${ghost ? '' : `<button class="menu ${filtered ? 'active' : ''}" data-menu="${esc(n)}" aria-label="Column options for ${esc(n)}"><svg viewBox="0 0 24 24">${filtered ? '<path d="M4 5h16l-6 7v6l-4 2v-8z"/>' : '<path d="m6 9 6 6 6-6"/>'}</svg></button>`}</div>
            ${ghost ? '' : '<div class="grip"></div>'}
          </div>`;
        }).join('')}
      </div>
      <div class="rows"></div>
    </div>`;
    bindHeader();
  }
  paintRows();
}

function paintRows() {
  const grid = $('#grid');
  const host = $('.rows', grid);
  if (!host || !S.meta) return;
  const first = Math.max(0, Math.floor((grid.scrollTop) / ROW) - 8);
  const count = Math.ceil(grid.clientHeight / ROW) + 16;
  const last = Math.min(S.meta.visible, first + count);
  ensureRows(first, last);
  const names = gridColumns();
  const real = cols().length;
  const widths = names.map(colWidth);
  const numeric = new Set(S.meta.columns.filter(c => c.numeric).map(c => c.name));
  const frozen = frozenCount();
  const lefts = []; let acc = GUTTER; widths.forEach(w => { lefts.push(acc); acc += w; });
  let html = '';
  for (let p = first; p < last; p++) {
    const row = rowAt(p);
    const top = HEAD + p * ROW;
    if (!row) { html += `<div class="grow" style="top:${top}px"><div class="gcell num" style="width:${GUTTER}px">…</div></div>`; continue; }
    const over = S.overlay[row.i] || {};
    const selRow = S.sel.rows.has(row.i);
    let cells = `<div class="gcell num" data-row="${row.i}" style="width:${GUTTER}px">${row.n}</div>`;
    for (let c = 0; c < names.length; c++) {
      const name = names[c];
      const ghost = c >= real;
      const changed = Object.prototype.hasOwnProperty.call(over, name);
      const value = changed ? over[name] : (ghost ? '' : row.v[c]);
      const flag = row.f && row.f[name];
      const cls = ['gcell'];
      if (numeric.has(name)) cls.push('right');
      if (S.sel.cols.includes(name)) cls.push('csel');
      if (changed) cls.push('changed');
      if (ghost) cls.push('ghost');
      if (flag && !changed) cls.push('flag');
      if (value === '' && !changed) cls.push('blank');
      if (S.sel.cell && S.sel.cell.i === row.i && S.sel.cell.c === name) cls.push('active');
      if (c < frozen) cls.push(c === frozen - 1 ? 'frozen frozen-edge' : 'frozen');
      const title = changed ? `was: ${ghost ? '(new column)' : (row.v[c] === '' ? '(blank)' : row.v[c])}` : (flag || (value.length > 30 ? value : ''));
      cells += `<div class="${cls.join(' ')}" data-i="${row.i}" data-c="${c}" style="width:${widths[c]}px${c < frozen ? `;left:${lefts[c]}px` : ''}"${title ? ` title="${esc(title)}"` : ''}>${esc(value)}</div>`;
    }
    html += `<div class="grow ${selRow ? 'rsel' : ''}" style="top:${top}px" data-pos="${p}">${cells}</div>`;
  }
  host.innerHTML = html;
}

function rowAt(p) {
  const b = S.cache.blocks.get(Math.floor(p / BLOCK));
  return b ? b[p % BLOCK] : null;
}
function ensureRows(first, last) {
  if (!S.active || !S.meta) return;  // between tables (e.g. going Home): nothing to fetch
  if (S.cache.doc !== S.active || S.cache.rev !== S.meta.revision) resetCache();
  for (let b = Math.floor(first / BLOCK); b <= Math.floor(Math.max(first, last - 1) / BLOCK); b++) {
    if (S.cache.blocks.has(b) || S.cache.pending.has(b)) continue;
    S.cache.pending.add(b);
    const docId = S.active, rev = S.meta.revision;
    api('rows', { doc: docId, start: b * BLOCK, count: BLOCK }).then(r => {
      if (docId !== S.active || rev !== S.cache.rev) return;
      S.cache.blocks.set(b, r.rows);
      S.cache.pending.delete(b);
      if (b === 0 && cols().some(n => !S.widths['fit|' + S.active + '|' + n])) { fitWidths(r.rows); renderGrid(true); return; }
      paintRows();
      if (S.tool && !Object.keys(S.overlay).length) schedulePreview();
    }).catch(() => S.cache.pending.delete(b));
  }
}
function renderedIndices() {
  return $$('.grow[data-pos]').map(r => rowAt(+r.dataset.pos)).filter(Boolean).map(r => r.i);
}

function renderEmpty() {
  if (typeof renderHome === 'function') return renderHome();
  if (isDemo()) { $('#empty').innerHTML = '<div><h1>Pick a sample dataset to start</h1><div class="actions"><button class="btn primary" id="emptySample">Try sample data</button></div></div>'; $('#emptySample').onclick = loadSample; return; }
  const recent = (S.boot.settings.studio.recent || []).slice(0, 5);
  $('#empty').innerHTML = `<div>
    <div class="demo-sheet" aria-hidden="true"><span class="h">Name</span><span class="h">Phone</span><span class="h">Email</span>
      <span class="m">Jane Smith</span><span class="m">(555) 555-0142</span><span>jane@example.edu</span>
      <span>Joe King</span><span class="m">(555) 555-0187</span><span class="m">joe@example.edu</span></div>
    <h1>Open a table to start cleaning</h1>
    <p>Drop a CSV or Excel file anywhere in this window, or pick one from your folders. Every change is previewed in yellow before you apply it, and your original files are never changed.</p>
    <div class="actions">
      <button class="btn primary" id="emptyFiles">Browse files</button>
      <button class="btn" id="emptyUpload">Upload a file</button>
      <button class="btn" id="emptyPaste">Paste from Excel</button>
    </div>
    ${recent.length ? `<div class="recent"><div class="section-title">Recent</div>${recent.map(p => `<button class="file-row" data-open="${esc(p)}">${fileIcon()}<span>${esc(p.split(/[\\/]/).pop())}<span class="meta">${esc(p)}</span></span></button>`).join('')}</div>` : ''}
  </div>`;
  $('#emptyFiles').onclick = () => setRail('files');
  $('#emptyUpload').onclick = () => $('#fileInput').click();
  $('#emptyPaste').onclick = pasteTable;
  $$('[data-open]', $('#empty')).forEach(b => b.onclick = () => openPath(b.dataset.open));
}

/* -------------------------------------------------------- grid behaviour */
function bindHeader() {
  const grid = $('#grid');
  $('.corner', grid).onclick = () => { selectAllRows(); };
  $$('.hcol:not(.ghost)', grid).forEach(h => {
    const name = h.dataset.col;
    h.addEventListener('mousedown', e => {
      if (e.button !== 0 || e.target.closest('.menu') || e.target.classList.contains('grip')) return;
      startColumnDrag(e, name);
    });
    h.ondblclick = e => { if (!e.target.closest('.menu')) renameColumn(name); };
    h.oncontextmenu = e => { e.preventDefault(); if (!S.sel.cols.includes(name)) selectColumn(name, {}); columnMenu(name, e.clientX, e.clientY); };
    const m = $('.menu', h);
    if (m) m.onclick = e => { e.stopPropagation(); const r = m.getBoundingClientRect(); columnMenu(name, r.left, r.bottom + 4); };
    const g = $('.grip', h);
    if (g) g.addEventListener('mousedown', e => startResize(e, name, h));
  });
}
function startResize(e, name, h) {
  e.preventDefault(); e.stopPropagation();
  const x0 = e.clientX, w0 = colWidth(name), key = S.active + '|' + name;
  S.widths['fit|' + key] = true;
  const move = ev => { S.widths[key] = Math.max(48, w0 + ev.clientX - x0); h.style.width = S.widths[key] + 'px'; };
  const up = () => { document.removeEventListener('mousemove', move); document.removeEventListener('mouseup', up); renderGrid(true); };
  document.addEventListener('mousemove', move); document.addEventListener('mouseup', up);
}
function startColumnDrag(e, name) {
  // Drag a column (or the selected columns) to a new place. Near either edge of the table, or past it, the table
  // scrolls sideways on its own, faster the further out the pointer goes, so a column can travel the whole width in
  // one drag; the mouse wheel scrolls sideways too while dragging. Esc cancels.
  const grid = $('#grid');
  const x0 = e.clientX, y0 = e.clientY;
  let dragging = false, target = null, atEnd = false, lastX = x0, lastY = y0, raf = 0, ghost = null, line = null;
  const moving = () => (S.sel.cols.includes(name) ? cols().filter(c => S.sel.cols.includes(c)) : [name]);
  const heads = () => $$('.hcol:not(.ghost)', grid);
  const frozenRight = () => { const f = $$('.hcol.frozen', grid); return f.length ? f[f.length - 1].getBoundingClientRect().right : grid.getBoundingClientRect().left; };
  const begin = () => {
    dragging = true;
    document.body.classList.add('col-dragging');
    const names = moving();
    names.forEach(n => { const h = $(`.hcol[data-col="${CSS.escape(n)}"]`, grid); if (h) h.classList.add('drag-src'); });
    ghost = document.createElement('div');
    ghost.className = 'col-drag-ghost';
    ghost.textContent = names.length > 1 ? `${names.length} columns` : names[0];
    line = document.createElement('div');
    line.className = 'col-drop-line';
    document.body.append(ghost, line);
  };
  const place = () => {
    const g = grid.getBoundingClientRect();
    ghost.style.left = `${lastX + 12}px`; ghost.style.top = `${lastY + 10}px`;
    const fr = frozenRight();
    // headers hidden under the frozen columns can't be dropped on: only what the eye can see counts
    const seen = heads().filter(h => h.classList.contains('frozen') || h.getBoundingClientRect().right > fr + 4);
    target = seen.find(h => { const r = h.getBoundingClientRect(); return lastX < r.left + r.width / 2 && r.right > g.left; }) || null;
    atEnd = !target;
    let x;
    if (target) x = Math.max(target.getBoundingClientRect().left, target.classList.contains('frozen') ? g.left : fr);
    else { const lastHead = heads().pop(); x = lastHead ? lastHead.getBoundingClientRect().right : g.right; }
    x = Math.min(Math.max(x, g.left), g.right - 2);
    line.style.left = `${x - 1}px`; line.style.top = `${g.top}px`; line.style.height = `${grid.clientHeight}px`;
  };
  const tick = () => {   // the edge scroll: up to about 3,000 px a second when the pointer is well past the edge
    raf = 0;
    if (!dragging) return;
    const g = grid.getBoundingClientRect(), edge = 70, fr = frozenRight();
    const leftEdge = Math.max(g.left, fr);
    let v = 0;
    if (lastX < leftEdge + edge) v = -Math.min(60, Math.pow((leftEdge + edge - lastX) / edge, 1.6) * 14);
    else if (lastX > g.right - edge) v = Math.min(60, Math.pow((lastX - (g.right - edge)) / edge, 1.6) * 14);
    if (v) {
      const before = grid.scrollLeft;
      grid.scrollLeft = Math.max(0, Math.min(grid.scrollWidth - grid.clientWidth, before + v));
      if (grid.scrollLeft !== before) place();
      raf = requestAnimationFrame(tick);
    }
  };
  const move = ev => {
    lastX = ev.clientX; lastY = ev.clientY;
    if (!dragging && Math.abs(lastX - x0) < 6 && Math.abs(lastY - y0) < 6) return;
    if (!dragging) begin();
    ev.preventDefault();
    place();
    if (!raf) raf = requestAnimationFrame(tick);
  };
  const wheel = ev => {   // scroll sideways while dragging, whichever way the wheel turns
    if (!dragging) return;
    ev.preventDefault();
    grid.scrollLeft += (Math.abs(ev.deltaX) > Math.abs(ev.deltaY) ? ev.deltaX : ev.deltaY) * (ev.deltaMode === 1 ? 40 : 1.5);
    place();
  };
  const finish = () => {
    document.removeEventListener('mousemove', move); document.removeEventListener('mouseup', up);
    document.removeEventListener('keydown', key, true); grid.removeEventListener('wheel', wheel);
    if (raf) cancelAnimationFrame(raf);
    document.body.classList.remove('col-dragging');
    $$('.hcol.drag-src', grid).forEach(h => h.classList.remove('drag-src'));
    if (ghost) ghost.remove();
    if (line) line.remove();
  };
  const key = ev => { if (ev.key === 'Escape' && dragging) { ev.preventDefault(); ev.stopPropagation(); dragging = false; finish(); } };
  const up = ev => {
    const was = dragging;
    finish();
    if (!was) { if (Math.abs(ev.clientX - x0) < 6) selectColumn(name, ev); return; }
    moveColumnsTo(moving(), atEnd ? null : target.dataset.col);   // nothing happens when dropped where it already is
  };
  document.addEventListener('mousemove', move); document.addEventListener('mouseup', up);
  document.addEventListener('keydown', key, true); grid.addEventListener('wheel', wheel, { passive: false });
}

function selectColumn(name, e) {
  const all = cols();
  let next;
  if (e.shiftKey && S.sel.cols.length) {
    const a = all.indexOf(S.sel.cols[S.sel.cols.length - 1]), b = all.indexOf(name);
    next = [...new Set([...S.sel.cols, ...all.slice(Math.min(a, b), Math.max(a, b) + 1)])];
  } else if (e.ctrlKey || e.metaKey) {
    next = S.sel.cols.includes(name) ? S.sel.cols.filter(c => c !== name) : [...S.sel.cols, name];
  } else next = (S.sel.cols.length === 1 && S.sel.cols[0] === name) ? [] : [name];
  S.sel.cols = next;
  S.sel.rows.clear();
  afterSelection();
}
function selectAllRows() {
  S.sel.rows = new Set();
  for (const b of S.cache.blocks.values()) b.forEach(r => S.sel.rows.add(r.i));
  if (S.sel.rows.size < S.meta.visible) toast('Selected the loaded rows. To work on every row shown, choose "Filtered rows" in the tool settings.');
  afterSelection();
}
function afterSelection() {
  $$('.hcol').forEach(h => h.classList.toggle('sel', S.sel.cols.includes(h.dataset.col)));
  paintRows();
  updateSelectionInfo();
  if (S.panel === 'insights') renderInspector();
  else if (S.tool) renderScope();
}

function bindGrid() {
  const grid = $('#grid');
  grid.addEventListener('scroll', () => { requestAnimationFrame(paintRows); if (S.tool) scheduleOverlay(); });
  grid.addEventListener('mousedown', e => {
    const num = e.target.closest('.gcell.num[data-row]');
    if (num) { selectRow(+num.dataset.row, e); return; }
    const cell = e.target.closest('.gcell[data-i]');
    if (cell) {
      const name = gridColumns()[+cell.dataset.c];
      if (S.ghost.includes(name)) return;
      S.sel.cell = { i: +cell.dataset.i, c: name };
      if (!e.shiftKey && !e.ctrlKey) { if (S.sel.rows.size) S.sel.rows.clear(); }
      paintRows(); grid.focus({ preventScroll: true });
    }
  });
  grid.addEventListener('dblclick', e => { const cell = e.target.closest('.gcell[data-i]'); if (cell) startEdit(); });
  grid.addEventListener('contextmenu', e => {
    const num = e.target.closest('.gcell.num[data-row]');
    const cell = e.target.closest('.gcell[data-i]');
    if (!num && !cell) return;
    e.preventDefault();
    if (num && !S.sel.rows.has(+num.dataset.row)) selectRow(+num.dataset.row, {});
    rowMenu(e.clientX, e.clientY, cell);
  });
  grid.addEventListener('keydown', gridKeys);
}
function selectRow(i, e) {
  const positions = [...S.cache.blocks.entries()].flatMap(([b, rows]) => rows.map((r, k) => [b * BLOCK + k, r.i]));
  if (e.shiftKey && S.sel.anchor != null) {
    const a = positions.find(p => p[1] === S.sel.anchor), b = positions.find(p => p[1] === i);
    if (a && b) for (const [p, idx] of positions) if (p >= Math.min(a[0], b[0]) && p <= Math.max(a[0], b[0])) S.sel.rows.add(idx);
  } else if (e.ctrlKey || e.metaKey) {
    S.sel.rows.has(i) ? S.sel.rows.delete(i) : S.sel.rows.add(i);
    S.sel.anchor = i;
  } else { S.sel.rows = new Set([i]); S.sel.anchor = i; }
  afterSelection();
}
function gridKeys(e) {
  if (S.editing) return;
  const c = S.sel.cell;
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'c') { copySelection(); e.preventDefault(); return; }
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'v' && c) { pasteIntoCell(); e.preventDefault(); return; }
  if (e.altKey && (e.key === 'ArrowLeft' || e.key === 'ArrowRight') && S.sel.cols.length) {   // nudge the selected columns
    nudgeColumns(S.sel.cols, e.key === 'ArrowLeft' ? -1 : 1); e.preventDefault(); return;
  }
  if (!c) return;
  const names = cols();
  let ci = names.indexOf(c.c);
  const pos = findPos(c.i);
  if (e.key === 'Enter' || e.key === 'F2') { startEdit(); e.preventDefault(); return; }
  if (e.key === 'Delete' || e.key === 'Backspace') {
    if (S.sel.rows.size && S.sel.cols.length) edit({ op: 'fill_cells', rows: [...S.sel.rows], columns: S.sel.cols, value: '' });
    else edit({ op: 'set_cell', row: c.i, column: c.c, value: '' });
    e.preventDefault(); return;
  }
  const moves = { ArrowLeft: [0, -1], ArrowRight: [0, 1], ArrowUp: [-1, 0], ArrowDown: [1, 0], Tab: [0, e.shiftKey ? -1 : 1] };
  if (moves[e.key] && pos != null) {
    const [dr, dc] = moves[e.key];
    ci = Math.max(0, Math.min(names.length - 1, ci + dc));
    const np = Math.max(0, Math.min(S.meta.visible - 1, pos + dr));
    const r = rowAt(np);
    if (r) { S.sel.cell = { i: r.i, c: names[ci] }; scrollToPos(np, ci); paintRows(); }
    e.preventDefault(); return;
  }
  if (e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey) { startEdit(e.key); e.preventDefault(); }
}
function findPos(i) {
  for (const [b, rows] of S.cache.blocks) { const k = rows.findIndex(r => r.i === i); if (k >= 0) return b * BLOCK + k; }
  return null;
}
function scrollToPos(p, ci) {
  const grid = $('#grid');
  const top = HEAD + p * ROW;
  if (top < grid.scrollTop + HEAD) grid.scrollTop = top - HEAD;
  else if (top + ROW > grid.scrollTop + grid.clientHeight) grid.scrollTop = top + ROW - grid.clientHeight;
  if (ci != null) {
    const names = cols();
    let left = GUTTER; for (let k = 0; k < ci; k++) left += colWidth(names[k]);
    const w = colWidth(names[ci]);
    if (left < grid.scrollLeft + GUTTER) grid.scrollLeft = left - GUTTER;
    else if (left + w > grid.scrollLeft + grid.clientWidth) grid.scrollLeft = left + w - grid.clientWidth;
  }
}
function startEdit(initial) {
  const c = S.sel.cell; if (!c) return;
  const el = $(`.gcell[data-i="${c.i}"][data-c="${cols().indexOf(c.c)}"]`);
  if (!el) return;
  const row = rowAt(findPos(c.i));
  const input = document.createElement('input');
  input.className = 'cell-editor';
  input.value = initial != null ? initial : row.v[cols().indexOf(c.c)];
  const gr = $('#grid').getBoundingClientRect(), r = el.getBoundingClientRect();
  Object.assign(input.style, { left: (r.left - gr.left + $('#grid').scrollLeft) + 'px', top: (r.top - gr.top + $('#grid').scrollTop) + 'px', width: Math.max(r.width, 160) + 'px' });
  $('.grid-inner').appendChild(input);
  S.editing = input; input.focus();
  if (initial == null) input.select();
  let done = false;
  const finish = async save => {
    if (done) return; done = true;
    S.editing = null; input.remove(); $('#grid').focus({ preventScroll: true });
    if (save && input.value !== row.v[cols().indexOf(c.c)]) await edit({ op: 'set_cell', row: c.i, column: c.c, value: input.value });
  };
  input.onkeydown = e => {
    if (e.key === 'Enter') { finish(true).then(() => gridKeys({ key: 'ArrowDown', preventDefault() {}, shiftKey: false })); e.preventDefault(); }
    else if (e.key === 'Escape') finish(false);
    else if (e.key === 'Tab') { e.preventDefault(); finish(true).then(() => gridKeys({ key: 'Tab', shiftKey: e.shiftKey, preventDefault() {} })); }
  };
  input.onblur = () => finish(true);
}
async function edit(payload) {
  const r = await attempt(() => api('edit', { doc: S.active, ...payload }));
  if (r) { await reloadMeta(); if (S.panel === 'insights') renderInspector(); if (S.tool) schedulePreview(); }
  return r;
}
function selectedValuesTSV() {
  const names = S.sel.cols.length ? S.sel.cols : cols();
  const idx = names.map(n => cols().indexOf(n));
  const lines = [names.join('\t')];
  for (const b of [...S.cache.blocks.keys()].sort((a, b) => a - b)) for (const r of S.cache.blocks.get(b)) if (S.sel.rows.has(r.i)) lines.push(idx.map(k => r.v[k]).join('\t'));
  return lines.join('\n');
}
async function copySelection() {
  let text;
  if (S.sel.rows.size) text = selectedValuesTSV();
  else if (S.sel.cell) { const r = rowAt(findPos(S.sel.cell.i)); text = r.v[cols().indexOf(S.sel.cell.c)]; }
  else return;
  try { await navigator.clipboard.writeText(text); toast('Copied'); } catch { toast('The browser blocked clipboard access.', 'error'); }
}
async function pasteIntoCell() {
  try {
    const text = await navigator.clipboard.readText();
    edit({ op: 'set_cell', row: S.sel.cell.i, column: S.sel.cell.c, value: text.replace(/\r?\n$/, '') });
  } catch { toast('The browser blocked clipboard access. Double-click the cell and paste with Ctrl+V.', 'error'); }
}
async function renameColumn(name) {
  const next = prompt('Rename column', name);
  if (!next || next === name) return;
  if (await edit({ op: 'rename', old: name, new: next })) S.sel.cols = S.sel.cols.map(c => c === name ? next.trim() : c);
}

/* ================================================================ menus */
function closeMenus() { $$('.menu-pop').forEach(m => m.remove()); }
function menu(x, y, items) {
  closeMenus();
  const el = document.createElement('div');
  el.className = 'menu-pop';
  el.innerHTML = items.map((it, k) => it === '-' ? '<hr>' : `<button class="mi ${it[2] || ''}" data-k="${k}"><span>${esc(it[0])}</span>${it[3] ? `<kbd>${esc(it[3])}</kbd>` : ''}</button>`).join('');
  document.body.appendChild(el);
  place(el, x, y);
  $$('button.mi', el).forEach(b => b.onclick = () => { closeMenus(); items[+b.dataset.k][1](); });
  return el;
}
function place(el, x, y) {
  const r = el.getBoundingClientRect();
  el.style.left = Math.max(6, Math.min(x, innerWidth - r.width - 8)) + 'px';
  el.style.top = Math.max(6, Math.min(y, innerHeight - r.height - 8)) + 'px';
}
function columnMenu(name, x, y) {
  const selected = S.sel.cols.includes(name) && S.sel.cols.length > 1 ? S.sel.cols : [name];
  menu(x, y, [
    ['Sort A to Z', () => quickApply({ operation: 'sort', columns: selected, params: { descending: false } })],
    ['Sort Z to A', () => quickApply({ operation: 'sort', columns: selected, params: { descending: true } })],
    ['Filter…', () => filterPopover(name, $(`.hcol[data-col="${CSS.escape(name)}"]`))],
    ['Column insights', () => { S.sel.cols = [name]; S.tool = null; S.panel = 'insights'; afterSelection(); renderInspector(); }],
    '-',
    ['Rename…', () => renameColumn(name)],
    ['Insert column to the right', async () => { const n = prompt('New column name', 'New column'); if (n) edit({ op: 'insert_column', name: n, after: name }); }],
    ['Copy to another table…', () => copyColumnsDialog(selected)],
    ['Move to the start', () => moveColumnsTo(selected, cols().find(c => !selected.includes(c)) || null)],
    ['Move to the end', () => moveColumnsTo(selected, null)],
    ['Move next to…', () => moveNextTo(selected, x, y), '', 'Alt ← →'],
    [frozenCount() && cols().indexOf(name) === frozenCount() - 1 ? 'Unfreeze columns' : 'Freeze columns up to here', () => {
      const k = cols().indexOf(name) + 1;
      S.frozen[S.active] = frozenCount() === k ? 0 : k; renderGrid(true);
    }],
    '-',
    [selected.length > 1 ? `Delete ${selected.length} columns` : 'Delete column', () => { if (confirm(`Delete ${selected.join(', ')}? You can undo this.`)) edit({ op: 'delete_columns', columns: selected }); }, 'danger'],
  ]);
}
function moveColumnsTo(names, before) {
  const ordered = cols().filter(c => names.includes(c));
  if (before && ordered.includes(before)) return;
  const all = cols(), rest = all.filter(c => !ordered.includes(c));
  const at = before ? rest.indexOf(before) : rest.length;
  const result = [...rest.slice(0, at), ...ordered, ...rest.slice(at)];
  if (result.every((c, i) => c === all[i])) return;
  edit({ op: 'move_columns', columns: ordered, before });
}
function nudgeColumns(names, step) {   // Alt+← / Alt+→: one place left or right, the selection kept together
  const all = cols(), ordered = all.filter(c => names.includes(c));
  if (!ordered.length) return;
  const rest = all.filter(c => !ordered.includes(c));
  const firstAt = all.indexOf(ordered[0]);
  const restBefore = all.slice(0, firstAt).filter(c => !ordered.includes(c)).length;   // rest columns left of the block
  const at = Math.max(0, Math.min(rest.length, restBefore + step));
  moveColumnsTo(ordered, at < rest.length ? rest[at] : null);
}
function moveNextTo(names, x, y) {   // pick a column by typing part of its name; the moved ones go just after it
  closeMenus();
  const el = document.createElement('div');
  el.className = 'menu-pop col-pick';
  el.innerHTML = `<input class="input" placeholder="Move after which column? Type to find…" style="width:260px;margin:4px"><div class="col-pick-list"></div>`;
  document.body.appendChild(el);
  place(el, x, y);
  const input = $('input', el), list = $('.col-pick-list', el);
  const draw = () => {
    const q = input.value.trim().toLowerCase();
    const opts = cols().filter(c => !names.includes(c) && (!q || c.toLowerCase().includes(q))).slice(0, 40);
    list.innerHTML = opts.map(c => `<button class="mi" data-c="${esc(c)}"><span>${esc(c)}</span></button>`).join('') || '<p class="muted small" style="margin:6px 10px">No column matches.</p>';
    $$('button.mi', list).forEach(b => b.onclick = () => {
      closeMenus();
      const all = cols(), rest = all.filter(c => !names.includes(c));
      const next = rest[rest.indexOf(b.dataset.c) + 1];
      moveColumnsTo(names, next || null);
    });
  };
  input.oninput = draw;
  input.onkeydown = e => { if (e.key === 'Enter') { const b = $('button.mi', list); if (b) b.click(); } if (e.key === 'Escape') closeMenus(); };
  draw(); input.focus();
}
function rowMenu(x, y, cell) {
  const rows = [...S.sel.rows];
  const items = [];
  if (cell) items.push(['Edit cell', () => startEdit(), '', 'Enter']);
  if (rows.length) {
    items.push(['Copy selected rows', copySelection, '', 'Ctrl C']);
    items.push(['Copy rows to a new table', async () => { const r = await attempt(() => api('duplicate', { doc: S.active, rows, label: S.meta.label + ' selection' })); if (r) { await refreshDocs(); activate(r.opened[0]); } }]);
  }
  items.push(['Insert row', () => { const p = rows.length ? findPos(rows[0]) : 0; edit({ op: 'insert_row', at: p }); }]);
  if (rows.length) items.push('-', [`Delete ${plural(rows.length, 'row')}`, () => { edit({ op: 'delete_rows', rows }); S.sel.rows.clear(); }, 'danger']);
  menu(x, y, items);
}

async function filterPopover(col, anchor) {
  closeMenus();
  const current = (S.meta.filters || {})[col];
  const el = document.createElement('div');
  el.className = 'menu-pop filter-pop';
  el.innerHTML = `<div class="field"><label>Show rows where <b>${esc(col)}</b></label>
    <select id="fMode">
      <option value="values">is one of the checked values</option><option value="contains">contains</option><option value="does not contain">does not contain</option>
      <option value="equals">equals</option><option value="blank">is blank</option><option value="not blank">is not blank</option>
      <option value=">">is greater than</option><option value=">=">is at least</option><option value="<">is less than</option><option value="<=">is at most</option>
      <option value="date_year">date is in year</option><option value="date_month">date is in month (1–12)</option>
      <option value="date_after">date is after</option><option value="date_before">date is before</option><option value="date_between">date is between</option>
    </select></div>
    <div id="fBody"><span class="spin"></span></div>
    <div class="row2"><button class="btn" id="fClear">Clear</button><button class="btn primary" id="fApply">Filter</button></div>`;
  document.body.appendChild(el);
  const r = (anchor || document.body).getBoundingClientRect();
  place(el, r.left, r.bottom + 4);
  const mode = $('#fMode', el);
  mode.value = current ? current.mode : 'values';
  let values = null;
  const draw = async () => {
    const body = $('#fBody', el);
    if (mode.value === 'values') {
      if (!values) values = await attempt(() => api('distinct', { doc: S.active, column: col, limit: 1000 }));
      if (!values) return;
      const checked = new Set(current && current.mode === 'values' ? current.values : values.values.map(v => v[0]));
      body.innerHTML = `<input type="search" id="fFind" placeholder="Find a value"><div class="vals">${values.values.map(([v, c]) => `<label><input type="checkbox" value="${esc(v)}" ${checked.has(v) ? 'checked' : ''}><span>${esc(v === '' ? '(blank)' : v)}</span><em>${fmt(c)}</em></label>`).join('')}</div>
        <div class="field inline"><button class="link" id="fAll">Select all</button><button class="link" id="fNone">Select none</button>${values.more ? `<span class="muted">+${fmt(values.more)} more</span>` : ''}</div>`;
      $('#fFind', el).oninput = e => { const q = e.target.value.toLowerCase(); $$('.vals label', el).forEach(l => l.hidden = !l.textContent.toLowerCase().includes(q)); };
      $('#fAll', el).onclick = () => $$('.vals input', el).forEach(i => { if (!i.closest('label').hidden) i.checked = true; });
      $('#fNone', el).onclick = () => $$('.vals input', el).forEach(i => { if (!i.closest('label').hidden) i.checked = false; });
      place(el, r.left, r.bottom + 4);
    } else if (mode.value === 'blank' || mode.value === 'not blank') body.innerHTML = '';
    else if (mode.value === 'date_between') body.innerHTML = `<div class="field filter-dates"><input type="text" id="fValue" value="${esc(current && current.value || '')}" placeholder="From, e.g. 2025-08-01"><input type="text" id="fEnd" value="${esc(current && current.end || '')}" placeholder="To, e.g. 2025-12-31"></div>`;
    else body.innerHTML = `<div class="field"><input type="text" id="fValue" value="${esc(current && current.value || '')}" placeholder="${mode.value === 'date_year' ? 'Year, e.g. 2025' : mode.value === 'date_month' ? 'Month number, e.g. 9' : mode.value.startsWith('date') ? 'Date, e.g. 2025-08-25' : 'Value'}"></div>`;
    const v = $('#fValue', el); if (v) { v.focus(); v.onkeydown = e => { if (e.key === 'Enter') $('#fApply', el).click(); }; }
  };
  mode.onchange = draw;
  await draw();
  $('#fClear', el).onclick = () => { el.remove(); setFilter(col, null); };
  $('#fApply', el).onclick = () => {
    let spec;
    if (mode.value === 'values') {
      const boxes = $$('.vals input', el);
      const on = boxes.filter(b => b.checked).map(b => b.value);
      if (on.length === boxes.length && !values.more) spec = null; else spec = { mode: 'values', values: on };
    } else if (mode.value === 'blank' || mode.value === 'not blank') spec = { mode: mode.value };
    else spec = { mode: mode.value, value: $('#fValue', el).value };
    if (mode.value === 'date_between') spec.end = $('#fEnd', el).value;
    el.remove();
    setFilter(col, spec);
  };
}

/* ================================================================== rail */
function setRail(name) {
  S.rail = name;
  $$('.rail-switch button').forEach(b => b.classList.toggle('on', b.dataset.rail === name));
  if (document.querySelector('.app').classList.contains('focus')) toggleFocus(false);
  renderRail();
}
function renderRail() {
  if (S.rail === 'tools') renderToolRail();
  else if (S.rail === 'files') renderFilesRail();
  else renderWorkflowRail();
}
function toolMatches(t, q) {
  if (!q) return true;
  const hay = (t.label + ' ' + t.description + ' ' + (S.boot.keywords[t.id] || '')).toLowerCase();
  return q.toLowerCase().split(/\s+/).every(w => hay.includes(w));
}
function renderToolRail() {
  const body = $('#railBody');
  const q = S.railQuery;
  const favs = S.boot.settings.studio.favorites || [];
  const groups = S.boot.catalog.groups;
  const item = t => `<li><div class="tool-item ${S.tool && S.tool.id === t.id ? 'on' : ''}" role="button" tabindex="0" data-tool="${t.id}" title="${esc(t.description)}">
      <span class="ic">${esc(t.icon || '•')}</span><span>${esc(t.label)}</span>
      <button class="star ${favs.includes(t.id) ? 'on' : ''}" data-star="${t.id}" aria-label="Pin ${esc(t.label)}">${favs.includes(t.id) ? '★' : '☆'}</button></div></li>`;
  const favTools = favs.map(toolById).filter(t => t && toolMatches(t, q));
  let html = `<div class="rail-search"><input type="search" id="toolSearch" placeholder="Search tools" value="${esc(q)}" aria-label="Search tools"></div>`;
  if (!q && typeof HOME_ICONS !== 'undefined') {
    const acts = [['insights', 'Insights briefing', 'What changed, who to watch', () => setMode('insights'), 1], ['clean', 'Clean everything', 'One click; undo anytime', () => cleanEverything(false), 1], ['connect', 'One row per person', 'Link records by ID', () => oneRowPerPerson(), 1],
      ['combine', 'Combine a folder', 'Stack monthly or term files', () => combineFolderDialog(), 0], ['insights', 'Explain this table', 'Each column, odd values', () => explainTable(), 1], ['connect', 'Connect tables', 'Match by ID', () => openConnect(), 2],
      ['predict', 'Predict', 'Who is at risk; next value', () => setMode('predict'), 1], ['sql', 'SQL', 'Query and join', () => setMode('sql'), 1], ['report', 'Export report', 'Excel and PDF', () => openReport(), 1]];
    if (isDemo()) acts.splice(acts.findIndex(a => a[1] === 'Combine a folder'), 1);
    S.railActions = acts;
    html += `<div class="rail-actions">${acts.map((a, i) => `<button class="rail-act a-${a[0]}" data-act="${i}" title="${esc(a[2])}"><span class="ic">${homeIcon(a[0])}</span><span><b>${esc(a[1])}</b><small>${esc(a[2])}</small></span></button>`).join('')}</div>
      <div class="rail-sub">Tools <button class="link" id="railToggleAll">${groups.every(g => S.closed.has(g.id)) ? 'Show all' : 'Collapse all'}</button></div>`;
  }
  if (favTools.length) html += `<div class="group"><button disabled>Pinned <span class="count">${favTools.length}</span></button><ul class="tool-list">${favTools.map(item).join('')}</ul></div>`;
  for (const g of groups) {
    const list = tools().filter(t => t.group === g.id && toolMatches(t, q));
    if (!list.length) continue;
    const closed = S.closed.has(g.id) && !q;
    html += `<div class="group ${closed ? 'closed' : ''}"><button data-group="${g.id}" title="${esc(g.description)}"><span class="chev">${closed ? '▸' : '▾'}</span><span class="gl">${esc(g.label)}</span> <span class="count">${list.length}</span></button><ul class="tool-list">${list.map(item).join('')}</ul></div>`;
  }
  if (q && !tools().some(t => toolMatches(t, q))) html += `<p class="rail-hint">No tool matches "${esc(q)}". Try a simpler word, like phone, date or duplicate.</p>`;
  body.innerHTML = html;
  const search = $('#toolSearch');
  search.oninput = debounce(e => { S.railQuery = e.target.value; renderToolRail(); const s = $('#toolSearch'); s.focus(); s.setSelectionRange(s.value.length, s.value.length); }, 120);
  search.onkeydown = e => { if (e.key === 'Enter') { const first = $('[data-tool]', body); if (first) chooseTool(first.dataset.tool); } };
  const keepClosed = () => { try { localStorage.setItem('dw.closedGroups', JSON.stringify([...S.closed])); } catch { /* storage unavailable */ } };
  $$('[data-group]', body).forEach(b => b.onclick = () => { S.closed.has(b.dataset.group) ? S.closed.delete(b.dataset.group) : S.closed.add(b.dataset.group); keepClosed(); renderToolRail(); });
  $$('[data-act]', body).forEach(b => b.onclick = async () => {
    const a = S.railActions[+b.dataset.act];
    if (a[4] > S.docs.length) {
      if (isDemo()) { S.pending = a[3]; return loadSample(); }
      return toast(a[4] === 2 ? 'Open two tables first (Files panel), then connect them.' : 'Open a file first, or try the sample data from Home.', 'error');
    }
    if (a[4] && !S.meta) await activate(S.docs[0].id);
    a[3]();
  });
  if ($('#railToggleAll')) $('#railToggleAll').onclick = () => { const all = groups.every(g => S.closed.has(g.id)); S.closed = new Set(all ? [] : groups.map(g => g.id)); keepClosed(); renderToolRail(); };
  $$('[data-tool]', body).forEach(b => {
    b.onclick = e => { if (!e.target.closest('[data-star]')) chooseTool(b.dataset.tool); };
    b.onkeydown = e => { if (e.key === 'Enter') chooseTool(b.dataset.tool); };
  });
  $$('[data-star]', body).forEach(b => b.onclick = async e => {
    e.stopPropagation();
    const s = clone(S.boot.settings);
    const f = s.studio.favorites;
    s.studio.favorites = f.includes(b.dataset.star) ? f.filter(x => x !== b.dataset.star) : [...f, b.dataset.star];
    const r = await attempt(() => api('settings', { settings: s }));
    if (r) { S.boot.settings = r.settings; renderToolRail(); }
  });
}
function fileIcon(dir) {
  return dir ? '<svg viewBox="0 0 24 24"><path d="M3 7h6l2 2h10v10H3z"/></svg>' : '<svg viewBox="0 0 24 24"><path d="M6 3h8l4 4v14H6z"/><path d="M9 12h6M9 16h6"/></svg>';
}
async function renderDemoFilesRail() {
  const body = $('#railBody');
  const list = S.samples || (S.samples = await attempt(() => api('samples')));
  if (!list) return;
  body.innerHTML = `<p class="rail-hint">This public demo runs only on made-up sample data. Each set is messy like a real export, with patterns for Insights and Predict to find.</p>
    <div class="section-title">Sample datasets</div>
    ${list.industries.map(i => `<button class="file-row" data-sample="${esc(i.id)}"><span class="sample-ic small">${SAMPLE_ICONS[i.id] || '📄'}</span><span>${esc(i.title)}<span class="meta">${esc(i.text)}</span></span></button>`).join('')}
    ${S.docs.length ? `<div class="section-title">Open now</div>${S.docs.map(d => `<button class="file-row" data-doc="${d.id}">${fileIcon()}<span>${esc(d.label)}<span class="meta">${fmt(d.rows)} rows</span></span></button>`).join('')}` : ''}
    <p class="rail-hint">Uploads are turned off here. <a href="${DEMO_REPO}" target="_blank" rel="noopener">Download Data Workbench</a> to use your own files; it runs on your computer and nothing is uploaded.</p>`;
  $$('[data-sample]', body).forEach(b => b.onclick = () => openSample(b.dataset.sample, b));
  $$('[data-doc]', body).forEach(b => b.onclick = () => activate(b.dataset.doc));
}
async function renderFilesRail(folder) {
  if (isDemo()) return renderDemoFilesRail();
  const body = $('#railBody');
  if (!S.files || folder) body.innerHTML = '<p class="rail-hint"><span class="spin"></span> Loading…</p>';
  const r = await attempt(() => api('files', { folder: folder || (S.files && S.files.folder) || '' }));
  if (!r) return;
  S.files = r;
  const ws = S.boot.settings.studio.workspace;
  body.innerHTML = `
    <div class="rail-search"><input type="text" id="folderInput" value="${esc(r.folder)}" aria-label="Folder" title="Type a folder path and press Enter"></div>
    <div class="field inline">${r.parent ? '<button class="btn small" id="upBtn">Up a folder</button>' : ''}
      <button class="btn small" id="homeBtn" title="Make this the folder Data Workbench opens first">${ws === r.folder ? 'Start folder ✓' : 'Set as start folder'}</button></div>
    ${r.recent.length && r.folder === (ws || r.folder) ? `<div class="section-title">Recent</div>${r.recent.slice(0, 6).map(p => `<button class="file-row" data-open="${esc(p)}">${fileIcon()}<span>${esc(p.split(/[\\/]/).pop())}<span class="meta">${esc(p.replace(/[\\/][^\\/]*$/, ''))}</span></span></button>`).join('')}` : ''}
    <div class="section-title">${esc(r.folder.split(/[\\/]/).pop() || r.folder)}</div>
    ${r.entries.map(e => `<button class="file-row" ${e.dir ? `data-dir="${esc(e.path)}"` : `data-open="${esc(e.path)}"`}>${fileIcon(e.dir)}<span>${esc(e.name)}${e.dir ? '' : `<span class="meta">${esc(e.modified)} · ${sizeText(e.size)}</span>`}</span></button>`).join('') || '<p class="rail-hint">No CSV or Excel files here.</p>'}
    <div class="section-title">Other ways in</div>
    <button class="file-row" id="combineRow">${fileIcon(true)}<span>Combine a folder…<span class="meta">Stack every file in a folder into one table you can refresh</span></span></button>
    <button class="file-row" id="uploadRow">${fileIcon()}<span>Upload a file<span class="meta">Or drop files anywhere in this window</span></span></button>
    <button class="file-row" id="pasteRow">${fileIcon()}<span>Paste from Excel<span class="meta">Make a table from copied cells</span></span></button>`;
  $('#folderInput').onkeydown = e => { if (e.key === 'Enter') renderFilesRail(e.target.value); };
  if ($('#upBtn')) $('#upBtn').onclick = () => renderFilesRail(r.parent);
  $('#homeBtn').onclick = async () => { const s = clone(S.boot.settings); s.studio.workspace = r.folder; const x = await attempt(() => api('settings', { settings: s })); if (x) { S.boot.settings = x.settings; renderFilesRail(); } };
  $$('[data-dir]', body).forEach(b => b.onclick = () => renderFilesRail(b.dataset.dir));
  $$('[data-open]', body).forEach(b => b.onclick = () => openPath(b.dataset.open));
  $('#uploadRow').onclick = () => $('#fileInput').click();
  $('#combineRow').onclick = () => combineFolderDialog(r.folder);
  $('#pasteRow').onclick = pasteTable;
}
function sizeText(n) { return n > 1048576 ? (n / 1048576).toFixed(1) + ' MB' : Math.max(1, Math.round(n / 1024)) + ' KB'; }

async function openPath(path, sheet, all) {
  status('Opening ' + path + '…');
  const r = await attempt(() => api('open', { path, sheet, all_sheets: all }));
  if (!r) return;
  if (r.choose_sheet) return chooseSheet(r.choose_sheet, (s, everything) => openPath(path, s, everything), r.about);
  if (r.problems && r.problems.length) toast('Opened the project, with problems: ' + r.problems.join('; '), 'error');
  if (r.notes && r.notes.length) toast(r.notes.join(' '));
  if (!r.opened.length) return;
  await refreshDocs();
  await activate(r.opened[r.opened.length - 1]);
  toast(r.opened.length > 1 ? `Opened ${r.opened.length} sheets` : `Opened ${doc(S.active).label}`);
}
function chooseSheet(sheets, done, about) {
  const info = Object.fromEntries(((about || {}).sheets || []).map(x => [x.name, x]));
  modal(`<header><h2>Choose a sheet</h2><p>This workbook has ${sheets.length} sheets. Each opens as its own table, so they are never mixed together.</p></header>
    <div class="body">
    ${sheets.map((s, k) => { const x = info[s] || {};
      return `<button class="file-row" data-sheet="${k}">${fileIcon()}<span><b>${esc(s)}</b>${x.rows != null ? ` <small class="muted">${fmt(x.rows)} rows · ${fmt(x.columns)} columns</small>` : ''}${x.what ? `<small class="sheet-what">${esc(x.what)}</small>` : ''}</span></button>`; }).join('')}</div>
    <footer><button class="btn" data-close>Cancel</button><button class="btn primary" id="allSheets">Open all as tabs</button></footer>`, m => {
    $$('[data-sheet]', m).forEach(b => b.onclick = () => { closeModal(); done(sheets[+b.dataset.sheet], false); });
    $('#allSheets', m).onclick = () => { closeModal(); done(null, true); };
  });
}
async function uploadFiles(files) {
  if (isDemo()) return toast(DEMO_OFF, 'error', { label: 'Try sample data', run: loadSample });
  for (const file of files) {
    status('Uploading ' + file.name + '…');
    const url = `/api/upload?name=${encodeURIComponent(file.name)}&token=${encodeURIComponent(window.DW_TOKEN)}`;
    const send = async extra => {
      const res = await fetch(url + (extra || ''), { method: 'POST', body: file, headers: { 'X-DW-Token': window.DW_TOKEN } });
      const data = await res.json();
      if (!res.ok || data.error) throw new Error(data.error || 'Upload failed');
      return data;
    };
    const r = await attempt(() => send());
    if (!r) continue;
    if (r.choose_sheet) {
      await new Promise(resolve => chooseSheet(r.choose_sheet, async (s, all) => {
        const x = await attempt(() => send(all ? '&all=1' : '&sheet=' + encodeURIComponent(s)));
        if (x) { await refreshDocs(); await activate(x.opened[x.opened.length - 1]); }
        resolve();
      }, r.about));
    } else { await refreshDocs(); await activate(r.opened[r.opened.length - 1]); }
  }
  status('Ready');
}
function pasteTable() {
  if (isDemo()) return toast(DEMO_OFF, 'error', { label: 'Try sample data', run: loadSample });
  modal(`<header><h2>Paste from Excel</h2><p>Copy cells in Excel (headings in the first row), then paste below.</p></header>
    <div class="body"><textarea id="pasteBox" rows="10" placeholder="Paste here (Ctrl+V)"></textarea>
    <div class="field"><label for="pasteName">Table name</label><input type="text" id="pasteName" value="Pasted table"></div></div>
    <footer><button class="btn" data-close>Cancel</button><button class="btn primary" id="pasteGo">Make table</button></footer>`, m => {
    $('#pasteBox', m).focus();
    $('#pasteGo', m).onclick = async () => {
      const text = $('#pasteBox', m).value;
      if (!text.trim()) return toast('Paste some cells first.', 'error');
      const r = await attempt(() => api('new_table', { text, label: $('#pasteName', m).value }));
      if (r) { closeModal(); await refreshDocs(); activate(r.opened[0]); }
    };
  });
}

function renderWorkflowRail() {
  const body = $('#railBody');
  api('recipes').then(store => {
    S.boot.recipes = store.recipes;
    const byCat = {};
    store.recipes.forEach(r => (byCat[r.category || 'My tools'] = byCat[r.category || 'My tools'] || []).push(r));
    body.innerHTML = `<p class="rail-hint">Saved workflows replay a series of steps on any table. Build one in the Steps panel, or save a table's history.</p>
      <div class="field inline"><button class="btn small" id="newFlow">New from steps</button><button class="btn small" id="importFlow">Import…</button></div>
      ${Object.entries(byCat).map(([cat, list]) => `<div class="section-title">${esc(cat)}</div>${list.map(r => `
        <div class="recipe"><b>${esc(r.name)}</b><span>${plural(r.steps.length, 'step')}${r.description ? ' · ' + esc(r.description) : ''}</span>
        <div class="ctl"><button class="btn small primary" data-run="${esc(r.name)}" ${S.meta ? '' : 'disabled'}>Run…</button><button class="btn small" data-edit="${esc(r.name)}">Edit steps</button>
        <button class="btn small" data-export="${esc(r.name)}">Export</button><button class="btn small danger" data-del="${esc(r.name)}">Delete</button></div></div>`).join('')}`).join('') || '<p class="rail-hint">No saved workflows yet.</p>'}`;
    $('#newFlow').onclick = () => { S.tool = null; S.panel = 'steps'; renderInspector(); };
    $('#importFlow').onclick = () => $('#recipeInput').click();
    $$('[data-run]', body).forEach(b => b.onclick = () => runRecipe(b.dataset.run));
    $$('[data-edit]', body).forEach(b => b.onclick = () => { const r = store.recipes.find(x => x.name === b.dataset.edit); S.steps = clone(r.steps); S.editingRecipe = r; S.tool = null; S.panel = 'steps'; renderInspector(); });
    $$('[data-export]', body).forEach(b => b.onclick = () => { location.href = `/api/download?recipe=${encodeURIComponent(b.dataset.export)}&token=${encodeURIComponent(window.DW_TOKEN)}`; });
    $$('[data-del]', body).forEach(b => b.onclick = async () => { if (confirm(`Delete the workflow "${b.dataset.del}"?`)) { await attempt(() => api('recipe_delete', { name: b.dataset.del })); renderWorkflowRail(); } });
  }).catch(e => toast(e.message, 'error'));
}
async function runRecipe(name) {
  if (!S.meta) return toast('Open a table first.', 'error');
  const info = await attempt(() => api('recipe_fields', { name, doc: S.active }));
  if (!info) return;
  const opts = cols().map(c => `<option>${esc(c)}</option>`).join('');
  modal(`<header><h2>Run "${esc(name)}"</h2><p>${plural(info.steps.length, 'step')} on ${esc(S.meta.label)}. Match any columns the workflow expects but this table names differently.</p></header>
    <div class="body">
      ${info.fields.length ? `<fieldset><legend>Columns</legend>${info.fields.map(f => `<div class="role-row"><span>${esc(f)}</span><select data-field="${esc(f)}"><option value="">${info.missing.includes(f) ? '— choose —' : esc(f)}</option>${opts}</select></div>`).join('')}</fieldset>` : ''}
      ${info.references.length ? `<fieldset><legend>Other tables</legend>${info.references.map(a => `<div class="role-row"><span>${esc(a)}</span><select data-ref="${esc(a)}">${info.open_tables.map(t => `<option ${t === a ? 'selected' : ''}>${esc(t)}</option>`).join('')}</select></div>`).join('')}</fieldset>` : ''}
      <div id="recipePreview"></div>
    </div>
    <footer><button class="btn" data-close>Cancel</button><button class="btn" id="rPrev">Preview</button><button class="btn primary" id="rRun">Run workflow</button></footer>`, m => {
    $$('[data-field]', m).forEach(s => { if (!info.missing.includes(s.dataset.field)) s.value = ''; });
    const payload = () => {
      const mapping = {}; $$('[data-field]', m).forEach(s => { if (s.value) mapping[s.dataset.field] = s.value; });
      const references = {}; $$('[data-ref]', m).forEach(s => references[s.dataset.ref] = s.value);
      return { name, doc: S.active, mapping, references };
    };
    $('#rPrev', m).onclick = async () => {
      const box = $('#recipePreview', m); box.innerHTML = '<span class="spin"></span>';
      try { const r = await api('recipe_run', { ...payload(), preview: true }); box.innerHTML = previewHTML(r); }
      catch (e) { box.innerHTML = `<div class="preview"><div class="error">${esc(e.message)}</div></div>`; }
    };
    $('#rRun', m).onclick = async () => {
      const r = await attempt(() => api('recipe_run', payload()));
      if (r) { closeModal(); await afterApply(r, name); }
    };
  });
}

/* ============================================================ inspector */
/* The side panel describes the table and holds tools; the other views (Insights, Analyze, Predict, SQL) get its width. */
function syncInspectorSpace() {
  const wide = S.mode && S.mode !== 'table' && !(S.panel === 'tool' && S.tool) && !['cleanup', 'connect', 'steps'].includes(S.panel);
  document.querySelector('.app').classList.toggle('no-inspector', !S.meta && !(S.panel === 'tool' && S.tool) || !!wide);
}
function renderInspector() {
  const el = $('#inspector');
  const key = S.panel === 'tool' && S.tool ? 'tool:' + S.tool.id : S.panel;
  if (phone() && key !== S.lastPanel && S.boot) {
    const was = S.lastPanel;
    S.lastPanel = key;
    if (key !== 'insights' && S.sheet !== 'inspector') { setTimeout(() => phoneSheet('inspector'), 0); return; }
    if (key === 'insights' && was && was !== 'insights' && S.sheet === 'inspector') { setTimeout(() => phoneSheet(null), 0); return; }
  }
  S.lastPanel = key;
  // on Home, with nothing open, the side panel would only say "open a table": give the space to Home instead
  syncInspectorSpace();
  if (S.panel === 'tool' && S.tool) return renderToolPanel(el);
  if (S.panel === 'steps') return renderStepsPanel(el);
  if (S.panel === 'cleanup') return renderCleanupPanel(el);
  if (S.panel === 'connect') return renderConnectPanel(el);
  return renderInsights(el);
}

/* ---------------------------------------------------------- insights */
async function renderInsights(el) {
  if (!S.meta) {
    el.innerHTML = `<div class="insp-head"><h2>Insights</h2><p>Open a table and this panel shows what's in it and what needs fixing.</p></div>`;
    return;
  }
  const col = S.sel.cols.length === 1 ? S.sel.cols[0] : null;
  el.innerHTML = `<div class="insp-head"><div class="row"><h2>${col ? esc(col) : esc(S.meta.label)}</h2><span class="spacer"></span>${S.steps.length ? `<button class="btn small" id="toSteps">Steps (${S.steps.length})</button>` : ''}</div><p>${col ? 'Column insights' : 'Select a column heading to inspect it.'}</p></div><div class="insp-body"><span class="spin"></span></div>`;
  if ($('#toSteps')) $('#toSteps').onclick = () => { S.panel = 'steps'; renderInspector(); };
  const key = `${S.active}|${S.meta.revision}|${col || ''}`;
  S.insightsKey = key;
  // one request per table version: re-drawing the panel (switching tabs, selecting) reuses the answer
  S.insCache = S.insCache || new Map();
  if (!S.insCache.has(key)) {
    const p = attempt(() => api(col ? 'column_insights' : 'table_insights', { doc: S.active, column: col }), true);
    S.insCache.set(key, p);
    p.then(d => { if (!d) S.insCache.delete(key); });
    if (S.insCache.size > 40) S.insCache.delete(S.insCache.keys().next().value);
  }
  const data = await S.insCache.get(key);
  if (!data || S.insightsKey !== key || S.panel !== 'insights') return;
  const body = $('.insp-body', el);
  if (col) {
    const top = data.top, max = Math.max(1, ...top.map(t => t[1]));
    const kinds = { blank: 'Empty', text: 'Text', number: 'Numbers', date: 'Dates', email: 'Emails', phone: 'Phone numbers', id: S.boot.settings.id.label + 's', mixed: 'Mixed types' };
    body.innerHTML = `
      <div class="kpis"><div class="kpi"><b>${fmt(data.filled)}</b><span>filled</span></div><div class="kpi"><b>${fmt(data.blank)}</b><span>blank</span></div><div class="kpi"><b>${fmt(data.distinct)}</b><span>${data.unique ? 'all unique' : 'distinct'}</span></div></div>
      <p>${data.kind === 'mixed' ? '' : 'Mostly '}<span class="kind">${esc(kinds[data.kind] || data.kind)}</span>${Object.keys(data.kinds).length > 1 ? ` <span class="muted">(${Object.entries(data.kinds).slice(0, 4).map(([k, v]) => `${kinds[k] || k} ${Math.round(v * 100)}%`).join(', ')})</span>` : ''}</p>
      ${data.suggestions.length ? `<div class="section-title">Suggested fixes</div>${data.suggestions.map((s, k) => suggestionHTML(s, k)).join('')}` : '<p class="muted">Nothing obviously wrong in this column.</p>'}
      ${data.histogram ? `<div class="section-title">Distribution</div><div class="hist">${data.histogram.counts.map(c => `<i style="height:${Math.max(2, c / Math.max(...data.histogram.counts) * 100)}%" title="${fmt(c)}"></i>`).join('')}</div><div class="hist-axis"><span>${fmt(data.stats.min)}</span><span>avg ${fmt(data.stats.mean)}</span><span>${fmt(data.stats.max)}</span></div>` : ''}
      <div class="section-title">Most common values</div>
      <div class="bars">${top.map(([v, c]) => `<div class="bar" data-value="${esc(v)}" title="Show only rows with this value"><span class="label"><i style="width:${c / max * 100}%"></i>${esc(v || '(blank)')}</span><span class="c">${fmt(c)}</span></div>`).join('')}</div>
      <div class="section-title">Formats seen</div>
      <div class="bars">${data.shapes.map(([s, c]) => `<div class="bar"><span class="label">${esc(s)}</span><span class="c">${fmt(c)}</span></div>`).join('')}</div>
      <p class="muted">Formats replace letters with A/a and digits with 9, so you can spot inconsistent entries.</p>`;
    $$('.bar[data-value]', body).forEach(b => b.onclick = () => setFilter(col, { mode: 'values', values: [b.dataset.value] }));
  } else {
    const checks = Object.entries(data.checks).filter(([, n]) => n);
    body.innerHTML = `
      <div class="kpis"><div class="kpi"><b>${fmt(data.rows)}</b><span>rows</span></div><div class="kpi"><b>${fmt(data.columns)}</b><span>columns</span></div><div class="kpi"><b>${fmt(data.duplicate_rows)}</b><span>repeated rows</span></div></div>
      ${data.cleanup && data.cleanup.fixes ? `<div class="cleanup-cta"><div><b>Clean up this table</b><span>About ${plural(data.cleanup.cells, 'cell')} need tidying: extra spaces, names, IDs, emails and phone numbers. Review them here, or press Clean everything to fix those plus dates, amounts and categories in one go.</span></div><button class="btn primary small" id="ctaCleanup">Review fixes</button></div>` : ''}
      ${checks.length ? `<div class="checks">${checks.map(([c, n]) => `<div>${esc(c)}: ${plural(n, 'flagged cell')}</div>`).join('')}</div><button class="btn small" id="openQuality">Open quality report</button>` : ''}
      ${data.empty_columns.length ? `<p class="muted">Empty columns: ${data.empty_columns.map(esc).join(', ')}</p>` : ''}
      ${data.duplicate_rows ? `<div class="suggest"><div><b>Remove repeated rows</b><span>${plural(data.duplicate_rows, 'row is an exact copy', 'rows are exact copies')} of an earlier row</span></div><button class="btn small" id="dedupeAll">Preview</button></div>` : ''}
      ${data.suggestions.length ? `<div class="section-title">Suggested fixes</div>${data.suggestions.map((s, k) => suggestionHTML(s, k, true)).join('')}`
        : data.cleanup && data.cleanup.fixes ? '<p class="muted">Apart from the tidying above, nothing else stands out. Click a column heading to look closer.</p>'
        : '<p class="muted">No obvious problems found. Pick a tool on the left to transform the data.</p>'}`;
    if ($('#openQuality')) $('#openQuality').onclick = () => openDrawer('quality');
    if ($('#ctaCleanup')) $('#ctaCleanup').onclick = openCleanup;
    if ($('#dedupeAll')) $('#dedupeAll').onclick = () => chooseTool('deduplicate', { columns: cols() });
  }
  $$('[data-suggest]', body).forEach(b => b.onclick = () => { const s = data.suggestions[+b.dataset.suggest]; chooseTool(s.tool, { columns: s.columns, params: s.params }); });
}
function suggestionHTML(s, k, showCol) {
  const t = toolById(s.tool);
  if (!t) return '';
  return `<div class="suggest"><div><b>${esc(t.label)}${showCol ? ' · ' + esc(s.columns.join(', ')) : ''}</b><span>${esc(s.reason)}</span></div><button class="btn small" data-suggest="${k}">Preview</button></div>`;
}

/* ------------------------------------------------------------- tools */
function chooseTool(id, preset = {}) {
  const t = toolById(id);
  if (!t) return;
  if (!S.meta) { toast('Open a table first, then choose a tool.', 'error'); return; }
  S.tool = t;
  const params = {};
  t.params.forEach(p => { if ('default' in p) params[p.key] = clone(p.default); });
  Object.assign(params, clone(preset.params || {}));
  let columns = preset.columns ? [...preset.columns] : [...S.sel.cols];
  const max = t.columns.max;
  if (max === 0) columns = [];
  else if (max && columns.length > max) columns = columns.slice(0, max);
  t.params.filter(p => p.from_selection && columns.length && !params[p.key]).forEach(p => params[p.key] = columns[0]);
  S.form = { columns, params, references: clone(preset.references || []) };
  if (t.refs && !S.form.references.length) {
    const other = S.docs.find(d => d.id !== S.active);
    if (other) S.form.references.push(newRef(t, other));
  }
  S.panel = 'tool';
  S.advanced = false;
  S.scope = S.sel.rows.size ? 'selected' : (S.meta.visible !== S.meta.rows ? 'visible' : 'all');
  if (t.table) S.scope = 'all';
  clearPreview();
  renderInspector();
  if (S.rail === 'tools') renderToolRail();
  schedulePreview();
}
function newRef(t, other) {
  const ref = { alias: other.label, left: [], right: [], values: [], record_mapping: {}, destinations: {} };
  const mine = cols();
  const theirs = other.columns.map(c => c.name);
  if (t.refs.kind === 'keys') {
    const shared = mine.filter(c => theirs.includes(c));
    const key = shared.find(c => /id|number|email|key/i.test(c)) || shared[0];
    if (key) { ref.left = [key]; ref.right = [key]; }
  }
  if (t.refs.kind === 'append') { ref.left = [...mine]; ref.right = mine.map(c => theirs.includes(c) ? c : ''); }
  return ref;
}
function closeTool() { S.tool = null; S.panel = S.steps.length ? 'steps' : 'insights'; clearPreview(); renderInspector(); if (S.rail === 'tools') renderToolRail(); }

function paramVisible(p) {
  if (!p.show) return true;
  return Object.entries(p.show).every(([k, vals]) => vals.includes(S.form.params[k] ?? (S.tool.params.find(x => x.key === k) || {}).default));
}
function optionLabel(p, v) { return (p.labels && p.labels[v]) || v; }

function renderToolPanel(el) {
  const t = S.tool, f = S.form;
  const fav = (S.boot.settings.studio.favorites || []).includes(t.id);
  const counts = { all: S.meta.rows, visible: S.meta.visible, selected: S.sel.rows.size };
  el.innerHTML = `
    <div class="insp-head"><div class="row"><h2><span class="kind">${esc(t.icon || '')}</span>${esc(t.label)}</h2><span class="spacer"></span>
      <button class="icon-btn" id="toolHelp" title="Show an example" aria-label="Show an example"><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M9.5 9a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .9-1 1.6V14M12 17.5v.01"/></svg></button>
      <button class="icon-btn" id="toolClose" title="Close (Esc)" aria-label="Close tool"><svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6 6 18"/></svg></button></div>
      <p>${esc(t.description)}</p></div>
    <div class="insp-body" id="toolBody">
      <div id="exampleBox"></div>
      ${columnsField(t, f)}
      ${t.refs ? refsField(t, f) : ''}
      <div id="paramsBox">${paramsHTML(t, f, false)}</div>
      ${t.params.some(p => p.advanced) ? `<button class="link advanced-toggle" id="advToggle">${S.advanced ? 'Hide' : 'Show'} more options</button><div id="advBox" ${S.advanced ? '' : 'hidden'}>${paramsHTML(t, f, true)}</div>` : ''}
      <div class="field"><span class="label">Rows</span><div class="scope" id="scopeBox">
        <button data-scope="all" class="${S.scope === 'all' ? 'on' : ''}">All · ${fmt(counts.all)}</button>
        <button data-scope="visible" class="${S.scope === 'visible' ? 'on' : ''}" ${t.table || counts.visible === counts.all ? 'disabled' : ''}>Filtered · ${fmt(counts.visible)}</button>
        <button data-scope="selected" class="${S.scope === 'selected' ? 'on' : ''}" ${t.table || !counts.selected ? 'disabled' : ''}>Selected · ${fmt(counts.selected)}</button></div>
        ${t.table ? '<div class="help">This tool reshapes the whole table, so it always uses every row.</div>' : ''}</div>
      <div class="preview" id="previewBox"></div>
    </div>
    <div class="actions-bar">
      <button class="btn primary" id="applyBtn" title="Ctrl+Enter">Apply</button>
      <button class="btn" id="stageBtn" title="Collect several steps and run them together">Add to steps</button>
      <span class="spacer"></span>
      <label class="toggle" title="Show changes as you edit settings"><input type="checkbox" id="liveToggle" ${S.boot.settings.studio.live_preview ? 'checked' : ''}><span>Live</span></label>
    </div>`;
  $('#toolClose').onclick = closeTool;
  $('#toolHelp').onclick = () => { const box = $('#exampleBox'); box.innerHTML = box.innerHTML ? '' : exampleHTML(t); };
  if ($('#advToggle')) $('#advToggle').onclick = () => { S.advanced = !S.advanced; $('#advBox').hidden = !S.advanced; $('#advToggle').textContent = (S.advanced ? 'Hide' : 'Show') + ' more options'; };
  $$('[data-scope]', el).forEach(b => b.onclick = () => { S.scope = b.dataset.scope; renderScope(); schedulePreview(); });
  $('#applyBtn').onclick = applyTool;
  $('#stageBtn').onclick = stageTool;
  $('#liveToggle').onchange = async e => {
    const s = clone(S.boot.settings); s.studio.live_preview = e.target.checked;
    const r = await attempt(() => api('settings', { settings: s })); if (r) S.boot.settings = r.settings;
    if (e.target.checked) schedulePreview(); else { clearPreview(true); $('#previewBox').innerHTML = '<button class="btn small" id="manualPreview">Preview changes</button>'; $('#manualPreview').onclick = () => runPreview(true); }
  };
  bindToolInputs(el);
  if (S.preview) $('#previewBox').innerHTML = previewHTML(S.preview);
  else if (!S.boot.settings.studio.live_preview) { $('#previewBox').innerHTML = '<button class="btn small" id="manualPreview">Preview changes</button>'; $('#manualPreview').onclick = () => runPreview(true); }
}
function renderScope() {
  const box = $('#scopeBox'); if (!box) return;
  const counts = { all: S.meta.rows, visible: S.meta.visible, selected: S.sel.rows.size };
  if (S.scope === 'selected' && !counts.selected) S.scope = 'all';
  $$('[data-scope]', box).forEach(b => {
    b.classList.toggle('on', b.dataset.scope === S.scope);
    const k = b.dataset.scope;
    b.textContent = { all: 'All', visible: 'Filtered', selected: 'Selected' }[k] + ' · ' + fmt(counts[k]);
    b.disabled = S.tool.table ? k !== 'all' : (k === 'visible' ? counts.visible === counts.all : k === 'selected' ? !counts.selected : false);
  });
}

function columnsField(t, f) {
  if (t.columns.max === 0) return '';
  const label = t.columns.label || (t.columns.max === 1 ? 'Column' : 'Columns');
  const avail = cols().filter(c => !f.columns.includes(c));
  const full = t.columns.max && f.columns.length >= t.columns.max;
  return `<div class="field"><span class="label">${esc(label)}</span>
    <div class="colpick" id="colPick">
      ${f.columns.map((c, k) => `<span class="tag"><b>${esc(letterOf(c))}</b>${esc(c)}<button data-uncol="${k}" aria-label="Remove ${esc(c)}">×</button></span>`).join('')}
      ${full ? '' : `<select id="addCol" aria-label="Add a column"><option value="">${f.columns.length ? '+ add' : 'Choose a column'}</option>${avail.map(c => `<option>${esc(c)}</option>`).join('')}</select>`}
    </div>
    <div class="help">${S.sel.cols.length && S.sel.cols.join() !== f.columns.join() ? '<button class="link" id="useSel">Use the selected columns</button>' : 'Tip: select headings in the table to fill this in.'}</div></div>`;
}
function letterOf(c) { const m = S.meta.columns.find(x => x.name === c); return m ? m.letter : ''; }

function paramsHTML(t, f, advanced) {
  return t.params.filter(p => !!p.advanced === advanced && paramVisible(p)).map(p => paramHTML(p, f.params[p.key])).join('');
}
function paramHTML(p, v) {
  const id = 'p_' + p.key;
  const help = p.help ? `<div class="help">${esc(p.help)}</div>` : '';
  const colOpts = (sel, blank = true) => (blank ? '<option value="">—</option>' : '') + cols().map(c => `<option ${c === sel ? 'selected' : ''}>${esc(c)}</option>`).join('');
  switch (p.type) {
    case 'bool':
      return `<div class="field"><label class="toggle"><input type="checkbox" data-p="${p.key}" ${v ? 'checked' : ''}><span>${esc(p.label)}</span></label>${help}</div>`;
    case 'choice':
      return `<div class="field"><label for="${id}">${esc(p.label)}</label><select id="${id}" data-p="${p.key}" data-rerender="1">${p.choices.map(c => `<option value="${esc(c)}" ${c === v ? 'selected' : ''}>${esc(optionLabel(p, c) || '(automatic)')}</option>`).join('')}</select>${help}</div>`;
    case 'number':
      return `<div class="field"><label for="${id}">${esc(p.label)}</label><input type="number" id="${id}" data-p="${p.key}" value="${esc(v)}" ${p.min != null ? `min="${p.min}"` : ''} ${p.max != null ? `max="${p.max}"` : ''}>${help}</div>`;
    case 'column':
      return `<div class="field"><label for="${id}">${esc(p.label)}</label><select id="${id}" data-p="${p.key}">${colOpts(v)}</select>${help}</div>`;
    case 'column_or_new':
      return `<div class="field"><label for="${id}">${esc(p.label)}</label><input type="text" id="${id}" data-p="${p.key}" value="${esc(v)}" list="${id}_l"><datalist id="${id}_l">${cols().map(c => `<option>${esc(c)}</option>`).join('')}</datalist>
        <div class="help">${cols().includes(v) ? 'Writes into the existing column.' : 'Creates a new column.'}</div></div>`;
    case 'list':
      return `<div class="field"><label for="${id}">${esc(p.label)}</label><textarea id="${id}" data-p="${p.key}" data-kind="list" rows="3" placeholder="One per line">${esc((v || []).join('\n'))}</textarea>${help}
        ${p.suggest === 'distinct' && S.form.columns.length ? '<button class="link" id="fillDistinct">Fill with the values in this column</button>' : ''}</div>`;
    case 'pairs':
      return `<div class="field"><span class="label">${esc(p.label)}</span><div id="${id}">${(v || []).map((pair, k) => `<div class="pair-row"><input type="text" data-pair="${p.key}" data-k="${k}" data-side="0" value="${esc(pair[0])}" placeholder="Find"><span class="eq">→</span><input type="text" data-pair="${p.key}" data-k="${k}" data-side="1" value="${esc(pair[1])}" placeholder="Replace"><button class="icon-btn" data-unpair="${p.key}" data-k="${k}" aria-label="Remove">×</button></div>`).join('')}</div>
        <button class="link" data-addpair="${p.key}">+ Add a pair</button>${help}</div>`;
    case 'mapping':
      return `<div class="field"><span class="label">${esc(p.label)}</span>${Object.entries(p.roles).map(([role, label]) => `<div class="role-row"><span>${esc(label)}</span><select data-map="${p.key}" data-role="${role}">${colOpts(((v || {})[role] || [])[0])}</select></div>`).join('')}${help}</div>`;
    case 'mapping_names':
      return `<div class="field"><span class="label">${esc(p.label)}</span>${Object.entries(p.roles).map(([role, label]) => `<div class="role-row"><label><input type="checkbox" data-mapon="${p.key}" data-role="${role}" ${(v || {})[role] !== undefined ? 'checked' : ''}> ${esc(label)}</label><input type="text" data-mapname="${p.key}" data-role="${role}" value="${esc((v || {})[role] ?? '')}" list="${id}_l"></div>`).join('')}<datalist id="${id}_l">${cols().map(c => `<option>${esc(c)}</option>`).join('')}</datalist>${help}</div>`;
    case 'condition': {
      const c = v || { operator: 'Always' };
      const needs = !['Always', 'Is blank', 'Is not blank'].includes(c.operator);
      return `<div class="field"><span class="label">${esc(p.label)}</span><div class="pair-row" style="grid-template-columns:1fr 1fr">
        <select data-cond="column" ${c.operator === 'Always' ? 'disabled' : ''}>${colOpts(c.column)}</select>
        <select data-cond="operator" data-rerender="1">${S.boot.catalog.conditions.map(o => `<option ${o === c.operator ? 'selected' : ''}>${esc(o)}</option>`).join('')}</select></div>
        ${needs ? `<input type="text" data-cond="value" value="${esc(c.value || '')}" placeholder="Value">` : ''}</div>`;
    }
    case 'formula':
      return `<div class="field"><label for="${id}">${esc(p.label)}</label><textarea id="${id}" data-p="${p.key}" rows="3" spellcheck="false" style="font-family:var(--figures)">${esc(v)}</textarea>${help}
        <div class="field inline" style="margin-top:6px"><select id="fxCol" style="flex:1"><option value="">Insert a column…</option>${cols().map(c => `<option>${esc(c)}</option>`).join('')}</select><input type="search" id="fxFind" placeholder="Find a function" style="flex:1"></div>
        <div class="fn-list" id="fxList" hidden></div><div class="help" id="fxCheck"></div></div>`;
    default:
      return `<div class="field"><label for="${id}">${esc(p.label)}${p.required ? '' : ''}</label><input type="text" id="${id}" data-p="${p.key}" value="${esc(v)}">${help}</div>`;
  }
}

function refsField(t, f) {
  const others = S.docs.filter(d => d.id !== S.active);
  if (!others.length) return `<div class="field"><span class="label">Other table</span><div class="refbox"><p class="muted" style="margin:0">Open the other table first (Files panel or drag it in). It will appear here.</p></div></div>`;
  const multi = t.refs.multi === true || (typeof t.refs.multi === 'string' && S.form.params.return_mode && S.form.params.return_mode !== 'Values');
  return `<div class="field"><span class="label">${t.refs.kind === 'append' ? 'Append from' : 'Look in'}</span>
    ${f.references.map((r, k) => refHTML(t, r, k, others)).join('')}
    ${multi || !f.references.length ? `<button class="link" id="addRef">+ ${f.references.length ? 'Add another table' : 'Choose a table'}</button>` : ''}</div>`;
}
function refHTML(t, r, k, others) {
  const ref = others.find(d => d.label === r.alias) || others[0];
  const theirs = ref.columns.map(c => c.name);
  const mine = cols();
  const sel = (list, v, attrs) => `<select ${attrs}><option value="">—</option>${list.map(c => `<option ${c === v ? 'selected' : ''}>${esc(c)}</option>`).join('')}</select>`;
  let inner = '';
  const kind = t.refs.kind;
  if (kind === 'keys') {
    const keys = r.left.length ? r.left.map((l, j) => [l, r.right[j]]) : [['', '']];
    inner += `<div class="help">Rows match when these columns are equal (case and spaces ignored).</div>${keys.map(([l, rr], j) => `<div class="pair-row">${sel(mine, l, `data-refkey="${k}" data-j="${j}" data-side="left"`)}<span class="eq">=</span>${sel(theirs, rr, `data-refkey="${k}" data-j="${j}" data-side="right"`)}<button class="icon-btn" data-unkey="${k}" data-j="${j}" aria-label="Remove key">×</button></div>`).join('')}<button class="link" data-addkey="${k}">+ Match on another column too</button>`;
    const mode = t.refs.values;
    const flag = S.form.params.return_mode === 'Match flag';
    if ((mode === 'many_or_none' && !flag) || mode === 'destinations') {
      inner += `<div class="section-title">${mode === 'destinations' ? 'Fill these columns' : 'Return these columns'}</div>${theirs.filter(c => !r.right.includes(c)).map(c => `<div class="role-row" style="grid-template-columns:1fr ${mode === 'destinations' ? '1fr' : ''}"><label class="toggle"><input type="checkbox" data-refval="${k}" value="${esc(c)}" ${r.values.includes(c) ? 'checked' : ''}><span>${esc(c)}</span></label>${mode === 'destinations' && r.values.includes(c) ? `<input type="text" data-refdest="${k}" data-col="${esc(c)}" value="${esc((r.destinations || {})[c] || c)}" list="destlist" title="Column to fill in this table">` : ''}</div>`).join('')}<datalist id="destlist">${mine.map(c => `<option>${esc(c)}</option>`).join('')}</datalist>`;
    }
    if (mode === 'compare') {
      const pairs = S.form.params.compare_pairs || [];
      inner += `<div class="section-title">Compare these values</div>${(pairs.length ? pairs : [['', '']]).map(([a, b], j) => `<div class="pair-row">${sel(mine, a, `data-cmp="${j}" data-side="0"`)}<span class="eq">vs</span>${sel(theirs, b, `data-cmp="${j}" data-side="1"`)}<button class="icon-btn" data-uncmp="${j}" aria-label="Remove">×</button></div>`).join('')}<button class="link" id="addCmp">+ Compare another column</button>`;
    }
  } else if (kind === 'record') {
    const roles = (S.tool.params.find(p => p.type === 'mapping') || {}).roles || {};
    inner += `<div class="help">In that table, people are identified by:</div>${Object.entries(roles).map(([role, label]) => `<div class="role-row"><span>${esc(label)}</span>${sel(theirs, ((r.record_mapping || {})[role] || [])[0], `data-refrole="${k}" data-role="${role}"`)}</div>`).join('')}
      <div class="role-row"><b>Return</b>${sel(theirs, r.values[0], `data-refret="${k}"`)}</div>`;
  } else if (kind === 'append') {
    inner += `<div class="help">For each column here, choose the matching column there.</div>${mine.map((c, j) => `<div class="role-row"><span>${esc(c)}</span>${sel(theirs, r.right[j], `data-appmap="${k}" data-j="${j}"`)}</div>`).join('')}`;
  }
  return `<div class="refbox"><div class="refhead"><select data-refalias="${k}" style="flex:1">${others.map(d => `<option ${d.label === ref.label ? 'selected' : ''}>${esc(d.label)}</option>`).join('')}</select><button class="icon-btn" data-unref="${k}" aria-label="Remove this table">×</button></div>${inner}</div>`;
}

function bindToolInputs(el) {
  const f = S.form;
  const rerender = () => { const y = $('#inspector').scrollTop; renderToolPanel($('#inspector')); $('#inspector').scrollTop = y; schedulePreview(); };
  const changed = () => schedulePreview();
  $$('[data-uncol]', el).forEach(b => b.onclick = () => { f.columns.splice(+b.dataset.uncol, 1); rerender(); });
  if ($('#addCol', el)) $('#addCol', el).onchange = e => { if (e.target.value) { f.columns.push(e.target.value); syncFromSelection(); rerender(); } };
  if ($('#useSel', el)) $('#useSel', el).onclick = () => { const max = S.tool.columns.max; f.columns = max ? S.sel.cols.slice(0, max) : [...S.sel.cols]; syncFromSelection(); rerender(); };
  $$('[data-p]', el).forEach(input => {
    const p = S.tool.params.find(x => x.key === input.dataset.p);
    const read = () => {
      if (input.type === 'checkbox') return input.checked;
      if (input.dataset.kind === 'list') return input.value.split(/\n|,(?=\s*\S)/).map(s => s.trim()).filter(Boolean);
      if (input.type === 'number') return input.value === '' ? '' : Number(input.value);
      return input.value;
    };
    const ev = input.tagName === 'SELECT' || input.type === 'checkbox' ? 'change' : 'input';
    input.addEventListener(ev, () => {
      f.params[p.key] = read();
      if (input.dataset.rerender || input.type === 'checkbox' || S.tool.params.some(x => x.show && x.show[p.key])) rerender(); else changed();
    });
  });
  $$('[data-addpair]', el).forEach(b => b.onclick = () => { (f.params[b.dataset.addpair] = f.params[b.dataset.addpair] || []).push(['', '']); rerender(); });
  $$('[data-unpair]', el).forEach(b => b.onclick = () => { f.params[b.dataset.unpair].splice(+b.dataset.k, 1); rerender(); });
  $$('[data-pair]', el).forEach(i => i.oninput = () => { f.params[i.dataset.pair][+i.dataset.k][+i.dataset.side] = i.value; changed(); });
  $$('[data-map]', el).forEach(s => s.onchange = () => { const m = f.params[s.dataset.map] = f.params[s.dataset.map] || {}; if (s.value) m[s.dataset.role] = [s.value]; else delete m[s.dataset.role]; changed(); });
  $$('[data-mapon]', el).forEach(c => c.onchange = () => { const m = f.params[c.dataset.mapon] = f.params[c.dataset.mapon] || {}; if (c.checked) m[c.dataset.role] = m[c.dataset.role] || ('Extracted ' + c.dataset.role); else delete m[c.dataset.role]; rerender(); });
  $$('[data-mapname]', el).forEach(i => i.oninput = () => { const m = f.params[i.dataset.mapname] = f.params[i.dataset.mapname] || {}; if (m[i.dataset.role] !== undefined) { m[i.dataset.role] = i.value; changed(); } });
  $$('[data-cond]', el).forEach(i => i.addEventListener(i.tagName === 'SELECT' ? 'change' : 'input', () => {
    const c = f.params.condition = f.params.condition || { operator: 'Always' };
    c[i.dataset.cond] = i.value;
    if (i.dataset.rerender) rerender(); else changed();
  }));
  if ($('#fillDistinct', el)) $('#fillDistinct', el).onclick = async () => { const d = await attempt(() => api('distinct', { doc: S.active, column: f.columns[0], limit: 200 })); if (d) { f.params.allowed = d.values.map(v => v[0]).filter(Boolean); rerender(); } };
  // formula helpers
  const fx = $('#p_formula', el);
  if (fx) {
    const insert = txt => { const s = fx.selectionStart ?? fx.value.length; fx.value = fx.value.slice(0, s) + txt + fx.value.slice(fx.selectionEnd ?? s); fx.focus(); fx.selectionStart = fx.selectionEnd = s + txt.length; f.params.formula = fx.value; checkFormula(); changed(); };
    $('#fxCol', el).onchange = e => { if (e.target.value) insert('[' + e.target.value + ']'); e.target.value = ''; };
    const list = $('#fxList', el);
    $('#fxFind', el).oninput = e => {
      const q = e.target.value.trim().toUpperCase();
      const hits = S.boot.functions.filter(fn => !q || fn.name.includes(q) || fn.description.toUpperCase().includes(q)).slice(0, 40);
      list.hidden = !q; list.innerHTML = hits.map(fn => `<button data-fn="${esc(fn.syntax)}"><b>${esc(fn.syntax)}</b> <span>${esc(fn.description)}</span></button>`).join('');
      $$('[data-fn]', list).forEach(b => b.onclick = () => { insert(b.dataset.fn); list.hidden = true; $('#fxFind', el).value = ''; });
    };
    fx.addEventListener('input', debounce(checkFormula, 400));
    checkFormula();
  }
  // references
  if ($('#addRef', el)) $('#addRef', el).onclick = () => { const used = f.references.map(r => r.alias); const other = S.docs.find(d => d.id !== S.active && !used.includes(d.label)) || S.docs.find(d => d.id !== S.active); f.references.push(newRef(S.tool, other)); rerender(); };
  $$('[data-unref]', el).forEach(b => b.onclick = () => { f.references.splice(+b.dataset.unref, 1); rerender(); });
  $$('[data-refalias]', el).forEach(s => s.onchange = () => { const other = S.docs.find(d => d.label === s.value); f.references[+s.dataset.refalias] = newRef(S.tool, other); rerender(); });
  $$('[data-refkey]', el).forEach(s => s.onchange = () => { const r = f.references[+s.dataset.refkey]; const j = +s.dataset.j; if (!r.left.length) { r.left = ['']; r.right = ['']; } r[s.dataset.side][j] = s.value; rerender(); });
  $$('[data-addkey]', el).forEach(b => b.onclick = () => { const r = f.references[+b.dataset.addkey]; if (!r.left.length) { r.left = ['']; r.right = ['']; } r.left.push(''); r.right.push(''); rerender(); });
  $$('[data-unkey]', el).forEach(b => b.onclick = () => { const r = f.references[+b.dataset.unkey]; r.left.splice(+b.dataset.j, 1); r.right.splice(+b.dataset.j, 1); rerender(); });
  $$('[data-refval]', el).forEach(c => c.onchange = () => { const r = f.references[+c.dataset.refval]; r.values = c.checked ? [...r.values, c.value] : r.values.filter(v => v !== c.value); if (r.destinations) { if (c.checked) r.destinations[c.value] = r.destinations[c.value] || c.value; else delete r.destinations[c.value]; } rerender(); });
  $$('[data-refdest]', el).forEach(i => i.oninput = () => { f.references[+i.dataset.refdest].destinations[i.dataset.col] = i.value; changed(); });
  $$('[data-refrole]', el).forEach(s => s.onchange = () => { const r = f.references[+s.dataset.refrole]; r.record_mapping = r.record_mapping || {}; if (s.value) r.record_mapping[s.dataset.role] = [s.value]; else delete r.record_mapping[s.dataset.role]; changed(); });
  $$('[data-refret]', el).forEach(s => s.onchange = () => { f.references[+s.dataset.refret].values = s.value ? [s.value] : []; changed(); });
  $$('[data-appmap]', el).forEach(s => s.onchange = () => { const r = f.references[+s.dataset.appmap]; r.right[+s.dataset.j] = s.value; changed(); });
  $$('[data-cmp]', el).forEach(s => s.onchange = () => { const pairs = f.params.compare_pairs = (f.params.compare_pairs && f.params.compare_pairs.length) ? f.params.compare_pairs : [['', '']]; pairs[+s.dataset.cmp][+s.dataset.side] = s.value; changed(); });
  if ($('#addCmp', el)) $('#addCmp', el).onclick = () => { (f.params.compare_pairs = f.params.compare_pairs || [['', '']]).push(['', '']); rerender(); };
  $$('[data-uncmp]', el).forEach(b => b.onclick = () => { (f.params.compare_pairs || []).splice(+b.dataset.uncmp, 1); rerender(); });
}
function syncFromSelection() {
  S.tool.params.filter(p => p.from_selection && S.form.columns.length && !S.form.columns.includes(S.form.params[p.key])).forEach(p => S.form.params[p.key] = S.form.columns[0]);
}
async function checkFormula() {
  const box = $('#fxCheck'); if (!box) return;
  const formula = S.form.params.formula || '';
  if (!formula.trim()) { box.textContent = ''; return; }
  const r = await attempt(() => api('formula_check', { doc: S.active, formula }), true);
  if (!r || !$('#fxCheck')) return;
  box.innerHTML = r.ok ? `First rows: ${r.sample.map(v => `<b>${esc(v === '' ? '(blank)' : v)}</b>`).join(', ')}` : `<span style="color:var(--flag)">${esc(r.error)}</span>`;
}

function exampleHTML(t) {
  if (!t.example) return '';
  const table = (rows, cls) => `<table class="${cls}"><tr>${rows[0].map(h => `<th>${esc(h)}</th>`).join('')}</tr>${rows.slice(1).map(r => `<tr>${r.map(c => `<td title="${esc(c)}">${esc(c)}</td>`).join('')}</tr>`).join('')}</table>`;
  return `<div class="example"><div class="pair">${table(t.example.before, '')}<span class="muted">→</span>${table(t.example.after, 'after')}</div><p>${esc(t.example.note)}</p></div>`;
}

/* -------------------------------------------------------- step building */
function currentStep() {
  const t = S.tool, f = S.form;
  const params = {};
  t.params.forEach(p => { if (paramVisible(p) && f.params[p.key] !== undefined) params[p.key] = clone(f.params[p.key]); });
  if (f.params.compare_pairs) params.compare_pairs = f.params.compare_pairs.filter(p => p[0] && p[1]);
  if (t.id === 'join' && params.return_mode === 'Values') {
    params.output_names = {};
  }
  const step = { operation: t.id, name: t.label, columns: [...f.columns], params, references: [] };
  if (t.refs) {
    step.references = f.references.map(r => {
      const out = { alias: r.alias };
      if (t.refs.kind === 'keys' || t.refs.kind === 'append') {
        const pairs = r.left.map((l, j) => [l, r.right[j]]).filter(p => p[0] && p[1]);
        out.left = pairs.map(p => p[0]); out.right = pairs.map(p => p[1]);
        out.values = t.refs.values === 'none' || params.return_mode === 'Match flag' ? [] : [...r.values];
        if (t.refs.values === 'destinations') out.destinations = Object.fromEntries(r.values.map(v => [v, (r.destinations || {})[v] || v]));
      }
      if (t.refs.kind === 'record') { out.record_mapping = r.record_mapping || {}; out.values = r.values; }
      return out;
    });
  }
  return step;
}
function describeStep(s) {
  const bits = [];
  if (s.columns && s.columns.length) bits.push(s.columns.join(', '));
  if (s.params && s.params.output) bits.push('→ ' + s.params.output);
  if (s.references && s.references.length) bits.push('with ' + s.references.map(r => r.alias).join(', '));
  return bits.join(' ');
}

/* ------------------------------------------------------------- preview */
const schedulePreview = debounce(() => runPreview(false), 350);
const scheduleOverlay = debounce(() => { if (S.tool && S.preview) runPreview(false, true); }, 250);
function clearPreview(keepPanel) {
  S.preview = null; S.overlay = {};
  const hadGhost = S.ghost.length;
  S.ghost = [];
  if (S.meta) { if (hadGhost) renderGrid(true); else paintRows(); }
}
async function runPreview(force, overlayOnly) {
  if (!S.tool || !S.meta || S.applying) return;   // while Apply runs, the preview (and its new column) stays as it is
  if (!force && !S.boot.settings.studio.live_preview) return;
  const box = $('#previewBox');
  const need = S.tool.columns.min || 0;
  const missing = S.form.columns.length < need ? `Choose ${need > 1 ? `at least ${need} columns` : 'a column'} above to see what would change. Tip: click a heading in the table first.`
    : (S.tool.refs && !S.tool.refs.optional && !S.form.references.length) ? 'Choose the other table to look in.' : '';
  if (missing) {
    S.previewToken = null; S.preview = null; S.overlay = {};
    const had = S.ghost.length; S.ghost = []; had ? renderGrid(true) : paintRows();
    if (box) box.innerHTML = `<p class="hint">${esc(missing)}</p>`;
    return;
  }
  const step = currentStep();
  const token = Symbol();
  S.previewToken = token;
  if (box && !overlayOnly) box.innerHTML = '<span class="spin"></span> <span class="muted">Working out the changes…</span>';
  try {
    const r = await api('preview', { doc: S.active, step, scope: { type: S.scope, rows: [...S.sel.rows] }, window: renderedIndices() });
    if (S.previewToken !== token || !S.tool || S.applying || (r && r.superseded)) return;   // a newer preview or Apply took its place
    S.preview = r;
    S.overlay = r.overlay || {};
    const ghost = r.changed_rows !== null ? r.columns_added : [];
    const ghostChanged = ghost.join() !== S.ghost.join();
    S.ghost = ghost;
    ghostChanged ? renderGrid(true) : paintRows();
    if ($('#previewBox') && !overlayOnly) $('#previewBox').innerHTML = previewHTML(r);
  } catch (err) {
    if (S.previewToken !== token || S.applying) return;
    S.preview = null; S.overlay = {};
    const had = S.ghost.length; S.ghost = [];
    had ? renderGrid(true) : paintRows();
    if ($('#previewBox')) $('#previewBox').innerHTML = `<div class="error">${esc(friendly(err.message))}</div>`;
  }
}
function friendly(msg) { return msg.replace(/^Step 1 \([^)]*\): /, '').replace(/ in Settings\b/g, '').replace(/ in Sources \/ conditions\b/g, ''); }
function previewHTML(r) {
  const changed = Object.entries(r.cells_changed || {});
  const totalCells = changed.reduce((a, [, n]) => a + n, 0);
  let head;
  if (r.changed_rows === null) head = `Reshapes the table: ${plural(r.rows_before, 'row')} → ${plural(r.rows_after, 'row')}`;
  else if (!totalCells && !r.columns_added.length && r.rows_after === r.rows_before) head = 'No cells would change';
  else if (r.sampled) {
    const scale = r.sampled.of / r.sampled.rows;
    head = `Changes about ${plural(Math.round(totalCells * scale), 'cell')} in about ${plural(Math.round(r.changed_rows * scale), 'row')}`;
  } else head = `Changes ${plural(totalCells, 'cell')} in ${plural(r.changed_rows, 'row')}`;
  const sub = [];
  if (r.columns_added.length) sub.push('adds ' + r.columns_added.map(c => `“${esc(c)}”`).join(', '));
  if (r.columns_removed.length) sub.push('removes ' + r.columns_removed.map(c => `“${esc(c)}”`).join(', '));
  if (r.changed_rows !== null && r.rows_after !== r.rows_before) sub.push(`${plural(r.rows_before - r.rows_after, 'row')} removed`);
  if (changed.length) sub.push(changed.map(([c, n]) => `${esc(c)} ${fmt(n)}`).join(', '));
  const checks = Object.entries(r.checks || {}).filter(([, c]) => c.flagged);
  const touched = r.touched || [];
  const sample = r.sample.slice(0, 40);
  const table = sample.length ? `<table class="diff"><tr><th class="n">Row</th>${touched.slice(0, 3).map(c => `<th>${esc(c)}</th>`).join('')}</tr>${sample.map(s => `<tr><td class="n">${s.row ?? ''}</td>${touched.slice(0, 3).map(c => { const v = s.cells[c]; if (!v) return '<td></td>'; return v.before === null || v.before === v.after ? `<td title="${esc(v.after)}">${v.before === v.after ? esc(v.after) : `<span class="now">${esc(v.after || '(blank)')}</span>`}</td>` : `<td title="${esc(v.before)} → ${esc(v.after)}"><span class="was">${esc(v.before || '(blank)')}</span><span class="now">${esc(v.after || '(blank)')}</span></td>`; }).join('')}</tr>`).join('')}</table>` : '';
  if (r.sampled) sub.unshift(`estimated from ${fmt(r.sampled.rows)} of ${fmt(r.sampled.of)} rows so the preview stays quick; Apply changes every row`);
  return `<div class="headline">${head}</div>${sub.length ? `<div class="sub">${sub.join(' · ')}</div>` : ''}
    ${checks.length ? `<div class="checks">${checks.map(([c, v]) => `<div><b>${fmt(v.flagged)}</b> to review in ${esc(c.replace(/ • .*$/, ''))}: ${Object.keys(v.top).slice(0, 2).map(esc).join('; ')}</div>`).join('')}</div>` : ''}
    ${table}${r.sample.length > 40 ? `<p class="muted">Showing 40 of ${fmt(r.changed_rows)} changed rows. Changed cells are highlighted in the table.</p>` : ''}`;
}

async function applyTool() {
  if (!S.tool) return;
  const step = currentStep();
  const btn = $('#applyBtn'); if (btn) { btn.disabled = true; btn.innerHTML = '<span class="spin"></span> Applying'; }
  S.applying = true; S.previewToken = null;   // answers to earlier previews no longer redraw the table
  let r;
  try { r = await attempt(() => api('apply', { doc: S.active, steps: [step], scope: { type: S.scope, rows: [...S.sel.rows] } })); }
  finally { S.applying = false; }
  if (btn) { btn.disabled = false; btn.textContent = 'Apply'; }
  if (!r) { await reloadMeta(); return; }   // if it failed, show the table as it really is
  if (!r) return;
  await afterApply(r, S.tool.label);
}
async function afterApply(r, label) {
  const s = r.summary;
  const cells = Object.values(s.cells_changed || {}).reduce((a, b) => a + b, 0);
  clearPreview();
  await reloadMeta();
  let msg = `${label}: `;
  if (s.changed_rows === null) msg += `${plural(s.rows_after, 'row')} now`;
  else msg += cells ? `changed ${plural(cells, 'cell')}` : 'nothing needed changing';
  if (s.columns_added.length) msg += `, added ${s.columns_added.join(', ')}`;
  if (s.rows_after < s.rows_before && s.changed_rows !== null) msg += `, removed ${plural(s.rows_before - s.rows_after, 'row')}`;
  toast(msg, '', { label: 'Undo', run: undo });
  if (S.tool) {
    S.form.columns = S.form.columns.filter(c => cols().includes(c)); renderToolPanel($('#inspector'));
    // previewing again would only say the new column's name is taken: say what was done instead
    if (s.columns_added.length && $('#previewBox')) $('#previewBox').innerHTML = `<p class="hint">✓ Added ${s.columns_added.map(c => `<b>${esc(c)}</b>`).join(', ')} to the table. Change a setting to preview again.</p>`;
    else schedulePreview();
  }
  else renderInspector();
}
function stageTool() {
  if (!S.tool) return;
  S.steps.push(currentStep());
  toast(`Added “${S.tool.label}” as step ${S.steps.length}`, '', { label: 'Show steps', run: () => { S.tool = null; S.panel = 'steps'; clearPreview(); renderInspector(); } });
}
async function quickApply(step) {
  const r = await attempt(() => api('apply', { doc: S.active, steps: [step], scope: { type: 'all' } }));
  if (r) afterApply(r, (toolById(step.operation) || {}).label || step.operation);
}

/* ---------------------------------------------------------------- steps */
function renderStepsPanel(el) {
  const editing = S.editingRecipe;
  el.innerHTML = `<div class="insp-head"><div class="row"><h2>Steps</h2><span class="spacer"></span><button class="icon-btn" id="stepsClose" aria-label="Close"><svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6 6 18"/></svg></button></div>
    <p>${editing ? `Editing the saved workflow “${esc(editing.name)}”.` : 'Collect several tools with "Add to steps", then run them together as one change you can undo.'}</p></div>
    <div class="insp-body">
      ${S.steps.length ? `<ol class="steps-list">${S.steps.map((s, k) => `<li class="${s.enabled === false ? 'off' : ''}"><div class="t"><b>${esc(s.name || (toolById(s.operation) || {}).label || s.operation)}</b><span>${esc(describeStep(s))}</span></div>
        <div class="ctl"><button data-up="${k}" title="Move up" aria-label="Move up">↑</button><button data-down="${k}" title="Move down" aria-label="Move down">↓</button><button data-toggle="${k}" title="${s.enabled === false ? 'Turn on' : 'Turn off'}">${s.enabled === false ? '○' : '●'}</button><button data-editstep="${k}" title="Edit">✎</button><button data-rm="${k}" title="Remove" aria-label="Remove">×</button></div></li>`).join('')}</ol>`
        : '<p class="muted">No steps yet. Open a tool, set it up, then choose "Add to steps". You can also turn a table\'s history into steps.</p>'}
      <div class="field inline" style="flex-wrap:wrap">${S.meta && S.meta.log.some(l => l.step) ? '<button class="btn small" id="fromHistory">Use this table\'s history</button>' : ''}${S.steps.length ? '<button class="btn small danger" id="clearSteps">Clear</button>' : ''}</div>
      <div class="preview" id="stepsPreview"></div>
    </div>
    <div class="actions-bar"><button class="btn primary" id="runSteps" ${S.steps.length && S.meta ? '' : 'disabled'}>Run all steps</button><button class="btn" id="previewSteps" ${S.steps.length && S.meta ? '' : 'disabled'}>Preview</button><span class="spacer"></span><button class="btn" id="saveSteps" ${S.steps.length ? '' : 'disabled'}>${editing ? 'Save workflow' : 'Save as workflow'}</button></div>`;
  $('#stepsClose').onclick = () => { S.panel = 'insights'; S.editingRecipe = null; renderInspector(); };
  const move = (k, d) => { const j = k + d; if (j < 0 || j >= S.steps.length) return; [S.steps[k], S.steps[j]] = [S.steps[j], S.steps[k]]; renderStepsPanel(el); };
  $$('[data-up]', el).forEach(b => b.onclick = () => move(+b.dataset.up, -1));
  $$('[data-down]', el).forEach(b => b.onclick = () => move(+b.dataset.down, 1));
  $$('[data-toggle]', el).forEach(b => b.onclick = () => { const s = S.steps[+b.dataset.toggle]; s.enabled = s.enabled === false; renderStepsPanel(el); });
  $$('[data-rm]', el).forEach(b => b.onclick = () => { S.steps.splice(+b.dataset.rm, 1); renderStepsPanel(el); });
  $$('[data-editstep]', el).forEach(b => b.onclick = () => {
    const k = +b.dataset.editstep, s = S.steps[k];
    if (!toolById(s.operation)) return toast('This step uses an older tool that cannot be edited here. It still runs.', 'error');
    const refs = (s.references || []).map(r => ({ alias: r.alias, left: [...(r.left || [])], right: [...(r.right || [])], values: [...(r.values || [])], record_mapping: clone(r.record_mapping || {}), destinations: clone(r.destinations || {}) }));
    chooseTool(s.operation, { columns: s.columns, params: s.params, references: refs });
    S.stepEditing = k;
    const bar = $('.actions-bar');
    const done = document.createElement('button'); done.className = 'btn'; done.textContent = `Update step ${k + 1}`;
    done.onclick = () => { S.steps[k] = currentStep(); S.stepEditing = null; S.tool = null; S.panel = 'steps'; clearPreview(); renderInspector(); };
    bar.insertBefore(done, $('#stageBtn')); $('#stageBtn').remove();
  });
  if ($('#fromHistory')) $('#fromHistory').onclick = async () => { const r = await attempt(() => api('log_to_recipe', { doc: S.active })); if (r) { S.steps = r.steps; renderStepsPanel(el); } };
  if ($('#clearSteps')) $('#clearSteps').onclick = () => { S.steps = []; S.editingRecipe = null; renderStepsPanel(el); };
  $('#previewSteps').onclick = async () => {
    const box = $('#stepsPreview'); box.innerHTML = '<span class="spin"></span>';
    try {
      // Preview by running the steps as a temporary workflow on a copy.
      const r = await api('recipe_run_steps', { doc: S.active, steps: S.steps, preview: true });
      box.innerHTML = previewHTML(r);
    } catch (e) { box.innerHTML = `<div class="error">${esc(e.message)}</div>`; }
  };
  $('#runSteps').onclick = async () => {
    const r = await attempt(() => api('apply', { doc: S.active, steps: S.steps, scope: { type: 'all' }, label: 'Steps' }));
    if (r) await afterApply(r, `${plural(S.steps.length, 'step')}`);
  };
  $('#saveSteps').onclick = () => saveWorkflowDialog();
}
function saveWorkflowDialog() {
  const e = S.editingRecipe || {};
  modal(`<header><h2>${e.name ? 'Save workflow' : 'Save as workflow'}</h2><p>A workflow replays these ${plural(S.steps.length, 'step')} on any table. Columns are matched by name; you can map different names when you run it.</p></header>
    <div class="body"><div class="field"><label for="wfName">Name</label><input type="text" id="wfName" value="${esc(e.name || '')}" maxlength="80"></div>
    <div class="field"><label for="wfCat">Category</label><input type="text" id="wfCat" value="${esc(e.category || 'My tools')}" maxlength="40"></div>
    <div class="field"><label for="wfDesc">Description (optional)</label><input type="text" id="wfDesc" value="${esc(e.description || '')}"></div></div>
    <footer><button class="btn" data-close>Cancel</button><button class="btn primary" id="wfSave">Save workflow</button></footer>`, m => {
    $('#wfName', m).focus();
    $('#wfSave', m).onclick = async () => {
      const recipe = { name: $('#wfName', m).value.trim(), category: $('#wfCat', m).value.trim() || 'My tools', description: $('#wfDesc', m).value.trim(), steps: S.steps };
      if (e.name && e.name !== recipe.name) await attempt(() => api('recipe_delete', { name: e.name }), true);
      const r = await attempt(() => api('recipe_save', { recipe }));
      if (r) { closeModal(); S.editingRecipe = recipe; toast(`Saved workflow “${recipe.name}”`); if (S.rail === 'workflows') renderWorkflowRail(); renderInspector(); }
    };
  });
}

/* ================================================================ drawer */
function openDrawer(name) {
  S.drawer = S.drawer === name ? null : name;
  $$('[data-drawer]').forEach(b => b.classList.toggle('on', b.dataset.drawer === S.drawer));
  renderDrawer();
}
async function renderDrawer() {
  const el = $('#drawer');
  if (!S.drawer || !S.meta) { el.hidden = true; return; }
  el.hidden = false;
  if (S.drawer === 'history') {
    const log = S.meta.log.slice().reverse();
    el.innerHTML = `<header><h2>History of ${esc(S.meta.label)}</h2><span class="spacer"></span>${S.meta.log.some(l => l.step) ? '<button class="btn small" id="histSave">Save tool steps as workflow</button>' : ''}<button class="icon-btn" id="drawerClose" aria-label="Close"><svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6 6 18"/></svg></button></header>
      <div class="body">${log.length ? `<table class="list-table"><tr><th>Time</th><th>Change</th><th>Details</th></tr>${log.map(l => `<tr><td class="n">${esc(l.time)}</td><td>${esc(l.name)}</td><td class="muted">${l.step ? esc(describeStep(l.step)) : ''}${l.scope && l.scope !== 'all' ? ` · ${esc(l.scope)} rows` : ''}</td></tr>`).join('')}</table>` : '<p class="muted">No changes yet. Everything you apply or edit is listed here, newest first. Undo with Ctrl+Z.</p>'}</div>`;
    if ($('#histSave')) $('#histSave').onclick = async () => { const r = await attempt(() => api('log_to_recipe', { doc: S.active })); if (r) { S.steps = r.steps; S.editingRecipe = null; saveWorkflowDialog(); } };
  } else {
    el.innerHTML = `<header><h2>Quality report</h2><span class="muted">Checks stay separate from your data and are never saved into it.</span><span class="spacer"></span><button class="icon-btn" id="drawerClose" aria-label="Close"><svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6 6 18"/></svg></button></header><div class="body"><span class="spin"></span></div>`;
    const q = await attempt(() => api('quality', { doc: S.active }));
    if (!q || S.drawer !== 'quality') return;
    const stale = Object.keys(q.stale || {});
    const staleNote = stale.length ? `<p class="muted">Out of date: ${stale.map(esc).join(', ')}. The data changed after these checks ran; apply those tools again to refresh them.</p>` : '';
    $('.body', el).innerHTML = staleNote + (q.total ? `<p class="muted">${plural(q.total, 'cell')} to review. ${Object.entries(q.by_check).map(([c, n]) => `${esc(c)}: ${fmt(n)}`).join(' · ')}</p>
      <table class="list-table"><tr><th>Row</th><th>Check</th><th>What to review</th></tr>${q.items.map(it => `<tr class="click" data-row="${it.row}"><td class="n">${it.row}</td><td>${esc(it.check)}</td><td>${esc(it.message)}</td></tr>`).join('')}</table>`
      : '<p class="muted">Nothing to review. Tools that check values (for example Normalize phones or Check emails) list anything they could not fix here.</p>');
    $$('tr[data-row]', el).forEach(tr => tr.onclick = () => goToRow(+tr.dataset.row));
  }
  $('#drawerClose').onclick = () => openDrawer(S.drawer);
}
async function goToRow(n) {
  const r = await attempt(() => api('locate', { doc: S.active, row: n }));
  if (!r) return;
  if (r.position < 0) { toast('That row is hidden by a filter or search. Clear them to see it.', 'error'); return; }
  S.sel.rows = new Set([r.index]); S.sel.anchor = r.index;
  const grid = $('#grid');
  grid.scrollTop = Math.max(0, r.position * ROW - grid.clientHeight / 3);
  setTimeout(afterSelection, 120);
}

/* ================================================================ modals */
function modal(html, setup, wide) {
  const o = $('#overlay');
  o.innerHTML = `<div class="modal ${wide ? 'wide' : ''}" role="dialog" aria-modal="true">${html}</div>`;
  o.hidden = false;
  const m = $('.modal', o);
  $$('[data-close]', m).forEach(b => b.onclick = closeModal);
  o.onmousedown = e => { if (e.target === o) closeModal(); };
  setup && setup(m);
  return m;
}
function closeModal() { const o = $('#overlay'); o.hidden = true; o.innerHTML = ''; }

function settingsDialog() {
  const s = clone(S.boot.settings);
  const pe = Object.entries(S.boot.plugin_errors || {});
  const plugs = tools().filter(t => !t.builtin);
  modal(`<header><h2>Settings</h2><p>Rules used by the cleaning tools.</p></header>
    <div class="body">
      <fieldset><legend>Record ID format (student, patient, employee…)</legend><div class="two">
        <div class="field"><label>Name</label><input type="text" id="sIdLabel" value="${esc(s.id.label)}"></div>
        <div class="field"><label>Prefix letters</label><input type="text" id="sIdPrefix" value="${esc(s.id.prefix)}" maxlength="4"></div>
        <div class="field"><label>Number of digits</label><input type="number" id="sIdDigits" value="${s.id.digits}" min="3" max="20"></div>
        <div class="field"><label>Example</label><input type="text" id="sIdExample" disabled></div></div>
        <label class="toggle"><input type="checkbox" id="sIdBare" ${s.id.accept_bare_digits ? 'checked' : ''}><span>Recognize the digits alone (without the prefix) in text</span></label>
        <label class="toggle"><input type="checkbox" id="sIdO" ${s.id.letter_o_is_zero ? 'checked' : ''}><span>Treat the letter O as zero when normalizing</span></label></fieldset>
      <fieldset><legend>Phone numbers</legend><div class="two">
        <div class="field"><label>Digits</label><input type="number" id="sPhDigits" value="${s.phone.digits}" min="7" max="15"></div>
        <div class="field"><label>Country code to strip</label><input type="text" id="sPhCc" value="${esc(s.phone.country_code)}" maxlength="3"></div>
        <div class="field"><label>Format (A/B/C are digits)</label><input type="text" id="sPhFmt" value="${esc(s.phone.format)}"></div>
        <div class="field"><label>Extension text</label><input type="text" id="sPhExt" value="${esc(s.phone.extension)}"></div></div></fieldset>
      <fieldset><legend>Your country</legend><div class="two">
        <div class="field"><label>Country</label><select id="sCountry">${(S.boot.countries || [['US', 'United States', '.', false]]).map(c => `<option value="${c[0]}">${esc(c[1])}</option>`).join('')}</select></div>
        <div class="field"><label>How it reads unclear values</label><div class="hint" id="sCountryHint"></div></div></div></fieldset>
      <fieldset><legend>Studio</legend><div class="two">
        <div class="field"><label>Appearance</label><select id="sTheme"><option value="auto">Match Windows</option><option value="light">Light</option><option value="dark">Dark</option></select></div>
        <div class="field"><label>Start folder</label><input type="text" id="sWs" value="${esc(s.studio.workspace)}" placeholder="${esc(S.boot.home)}"></div></div>
        <label class="toggle"><input type="checkbox" id="sLive" ${s.studio.live_preview ? 'checked' : ''}><span>Live preview while editing tool settings</span></label>
        <label class="toggle"><input type="checkbox" id="sMotion" ${s.studio.motion !== false ? 'checked' : ''}><span>Slowly moving background colours</span></label></fieldset>
      <fieldset><legend>Plugins</legend>
        <p class="muted" style="margin-top:0">Add your own tools as Python files. ${plugs.length ? `Loaded: ${plugs.map(t => esc(t.label)).join(', ')}.` : 'None loaded yet; an example file is waiting in the folder.'}</p>
        ${pe.length ? `<div class="checks">${pe.map(([f, e]) => `<div><b>${esc(f)}</b>: ${esc(e)}</div>`).join('')}</div>` : ''}
        <div class="field inline"><button class="btn small" id="sPlugFolder">Open plugins folder</button><button class="btn small" id="sPlugReload">Reload plugins</button></div></fieldset>
    </div>
    <footer><button class="btn" id="sReset">Restore defaults</button><span style="flex:1"></span><button class="btn" data-close>Cancel</button><button class="btn primary" id="sSave">Save settings</button></footer>`, m => {
    $('#sTheme', m).value = s.studio.theme;
    const cHint = () => { const c = (S.boot.countries || []).find(x => x[0] === $('#sCountry', m).value) || ['US', '', '.', false];
      $('#sCountryHint', m).textContent = `1,234 reads as ${c[2] === ',' ? 'one point two three four' : 'one thousand two hundred thirty-four'}; 03/04/2025 reads as ${c[3] ? '3 April' : 'March 4'}.`; };
    $('#sCountry', m).value = (s.region && s.region.country) || 'US'; $('#sCountry', m).onchange = cHint; cHint();
    const example = () => { $('#sIdExample', m).value = ($('#sIdPrefix', m).value.toUpperCase()) + '1234567890123456789'.slice(0, +$('#sIdDigits', m).value || 0); };
    $('#sIdPrefix', m).oninput = example; $('#sIdDigits', m).oninput = example; example();
    $('#sPlugFolder', m).onclick = () => attempt(() => api('open_folder', { kind: 'plugins' }));
    $('#sPlugReload', m).onclick = async () => { const r = await attempt(() => api('plugins_reload')); if (r) { S.boot.catalog = r.catalog; S.boot.plugin_errors = r.plugin_errors; closeModal(); renderRail(); settingsDialog(); toast('Plugins reloaded'); } };
    $('#sReset', m).onclick = () => { const d = clone(S.boot.defaults); d.studio.recent = s.studio.recent; d.studio.favorites = s.studio.favorites; save(d); };
    const save = async next => {
      const r = await attempt(() => api('settings', { settings: next }));
      if (r) { S.boot.settings = r.settings; S.boot.catalog = r.catalog; applyTheme(); closeModal(); renderRail(); if (S.tool) chooseTool(S.tool.id, { columns: S.form.columns, params: S.form.params, references: S.form.references }); toast('Settings saved'); }
    };
    $('#sSave', m).onclick = () => {
      s.id.label = $('#sIdLabel', m).value.trim(); s.id.prefix = $('#sIdPrefix', m).value.trim(); s.id.digits = +$('#sIdDigits', m).value;
      s.id.accept_bare_digits = $('#sIdBare', m).checked; s.id.letter_o_is_zero = $('#sIdO', m).checked;
      s.phone.digits = +$('#sPhDigits', m).value; s.phone.country_code = $('#sPhCc', m).value.trim(); s.phone.format = $('#sPhFmt', m).value; s.phone.extension = $('#sPhExt', m).value;
      s.region = { country: $('#sCountry', m).value };
      s.studio.theme = $('#sTheme', m).value; s.studio.workspace = $('#sWs', m).value.trim(); s.studio.live_preview = $('#sLive', m).checked; s.studio.motion = $('#sMotion', m).checked;
      save(s);
    };
  }, true);
}

function demoDownloadDialog() {
  if (!S.meta) return toast('Load a sample dataset first.', 'error');
  modal(`<header><h2>Download this table</h2><p>Your copy of the made-up sample data, with every change you made.</p></header>
    <div class="body"><div class="field inline"><button class="btn primary" id="dlX">Excel (.xlsx)</button><button class="btn" id="dlC">CSV</button></div></div>
    <footer><button class="btn" data-close>Close</button></footer>`, m => {
    $('#dlX', m).onclick = () => { closeModal(); downloadTable('xlsx'); };
    $('#dlC', m).onclick = () => { closeModal(); downloadTable('csv'); };
  });
}
function saveAsDialog() {
  if (isDemo()) return demoDownloadDialog();
  if (!S.meta) return;
  const base = S.meta.saved_to || (S.meta.path ? S.meta.path.replace(/\.[^.\\/]+$/, '') + ' (cleaned).xlsx' : '');
  modal(`<header><h2>Save a copy</h2><p>Your original file stays exactly as it was.</p></header>
    <div class="body"><div class="field"><label for="saPath">Save to</label><input type="text" id="saPath" value="${esc(base)}" placeholder="C:\\Users\\you\\Documents\\cleaned.xlsx"><div class="help">End the name with .xlsx or .csv.</div></div>
    <div class="field"><span class="label">Or download</span><div class="field inline"><a class="btn small" href="/api/download?doc=${S.active}&format=xlsx&token=${encodeURIComponent(window.DW_TOKEN)}">Excel (.xlsx)</a><a class="btn small" href="/api/download?doc=${S.active}&format=csv&token=${encodeURIComponent(window.DW_TOKEN)}">CSV</a></div></div>
    ${S.docs.length > 1 ? `<div class="field"><span class="label">All open tables</span><button class="btn small" id="saAll">Save all ${S.docs.length} tables as one workbook…</button></div>` : ''}</div>
    <footer><button class="btn" data-close>Cancel</button><button class="btn primary" id="saGo">Save copy</button></footer>`, m => {
    $('#saPath', m).focus();
    $('#saGo', m).onclick = async () => { const r = await attempt(() => api('save', { doc: S.active, path: $('#saPath', m).value.trim() || null })); if (r) { closeModal(); savedToast(r.path); reloadMeta(true); } };
    if ($('#saAll', m)) $('#saAll', m).onclick = async () => {
      const p = prompt('Workbook path (.xlsx):', (S.meta.path || '').replace(/[^\\/]*$/, '') + 'All tables.xlsx');
      if (!p) return;
      const r = await attempt(() => api('save_workbook', { docs: S.docs.map(d => d.id), path: p }));
      if (r) { closeModal(); savedToast(r.path); }
    };
  });
}
function savedToast(path) { toast('Saved to ' + path + '. Ctrl+S keeps saving this table there.', '', { label: 'Show in folder', run: () => api('reveal', { path }) }); }
async function quickSave() {
  if (isDemo()) return S.meta ? downloadTable('xlsx') : toast('Load a sample dataset first.', 'error');
  if (!S.meta) return;
  const r = await attempt(() => api('save', { doc: S.active }));
  if (r) { savedToast(r.path); reloadMeta(true); }
}

/* ======================================================= command palette */
const DEMO_HIDDEN_ACTIONS = ['Open a file', 'Upload a file', 'Paste a table from Excel', 'Save a copy', 'Save as…', 'Combine a folder', 'Save project…', 'Open project…', 'Settings', 'Refresh from source'];
function palette() {
  const actions = [
    ['Open a file', () => setRail('files'), 'Ctrl O'], ['Upload a file', () => $('#fileInput').click()], ['Paste a table from Excel', pasteTable],
    ['Save a copy', quickSave, 'Ctrl S'], ['Save as…', saveAsDialog], ['Undo', undo, 'Ctrl Z'], ['Redo', redo, 'Ctrl Y'],
    ['Clean everything (this table, one click)', () => cleanEverything(false)], ['Clean every open table', () => cleanEverything(true)], ['Fill gaps from another file (match on ID, email or phone)', fillFromAnother], ['Review clean-up fixes first', openCleanup], ['Explain this table: what each column holds, odd values', () => explainTable()], ['One row per person or account (link records by ID)', oneRowPerPerson], ['Analyze: charts, trends and dashboard', () => setMode('analyze')], ['Predict: who is at risk, and why', () => setMode('predict')], ['Insights: briefing, groups to watch, what to do', () => setMode('insights')], ['SQL: query and join open tables', () => setMode('sql')], ['Home', () => goHome()], ['Try sample data (school, hospital, retail, loans, HR…)', () => loadSample()], ['Export a report (Excel and PDF)', () => openReport()], ['Back to the table', () => setMode('table')], ['Connect to another table', openConnect], ['Combine a folder', () => combineFolderDialog()],
    ['Refresh from source', () => S.active && refreshDoc(S.active)], ['Save project…', saveProjectDialog], ['Open project…', openProjectDialog], ['Show steps', () => { S.tool = null; S.panel = 'steps'; clearPreview(); renderInspector(); }], ['Show history', () => openDrawer('history')], ['Show quality report', () => openDrawer('quality')],
    ['Table insights', () => { S.sel.cols = []; S.tool = null; S.panel = 'insights'; afterSelection(); renderInspector(); }],
    ['Focus on the table', () => toggleFocus(), 'Ctrl Shift F'], ['Settings', settingsDialog],
    ['Keep only the rows shown', keepVisible], ['Rename this table', () => S.active && renameDoc(S.active)],
  ].filter(([label]) => !isDemo() || !DEMO_HIDDEN_ACTIONS.includes(label));
  if (isDemo()) actions.push(['Download as Excel', () => downloadTable('xlsx')], ['Download as CSV', () => downloadTable('csv')], ['Source code on GitHub', () => window.open(DEMO_REPO, '_blank', 'noopener')]);
  const items = [
    ...tools().map(t => ({ ic: t.icon, label: t.label, sub: t.description, hay: t.label + ' ' + t.description + ' ' + (S.boot.keywords[t.id] || ''), kind: 'Tool', run: () => chooseTool(t.id) })),
    ...(S.boot.recipes || []).map(r => ({ ic: '▶', label: 'Run workflow: ' + r.name, sub: plural(r.steps.length, 'step'), hay: r.name + ' workflow', kind: 'Workflow', run: () => runRecipe(r.name) })),
    ...S.docs.map(d => ({ ic: '▦', label: 'Go to ' + d.label, sub: plural(d.rows, 'row'), hay: d.label + ' table', kind: 'Table', run: () => activate(d.id) })),
    ...actions.map(([label, run, key]) => ({ ic: '›', label, sub: '', hay: label, kind: key || 'Action', run })),
  ];
  const m = modal(`<div class="palette"><input type="text" id="palIn" placeholder="Type what you want to do — e.g. phone, dedupe, save" aria-label="Command"><div class="results" id="palRes"></div></div>`, null);
  m.classList.add('palette');
  let sel = 0, hits = [];
  const draw = () => {
    const q = $('#palIn').value.toLowerCase().trim();
    hits = items.filter(it => !q || q.split(/\s+/).every(w => it.hay.toLowerCase().includes(w))).slice(0, 60);
    sel = Math.min(sel, Math.max(0, hits.length - 1));
    $('#palRes').innerHTML = hits.map((it, k) => `<button class="res ${k === sel ? 'on' : ''}" data-k="${k}"><span class="ic">${esc(it.ic || '')}</span><div>${esc(it.label)}${it.sub ? `<br><span>${esc(it.sub)}</span>` : ''}</div><small>${esc(it.kind)}</small></button>`).join('') || '<p class="rail-hint">No matches.</p>';
    $$('.res').forEach(b => b.onclick = () => { closeModal(); hits[+b.dataset.k].run(); });
    const on = $('.res.on'); if (on) on.scrollIntoView({ block: 'nearest' });
  };
  const input = $('#palIn');
  input.oninput = () => { sel = 0; draw(); };
  input.onkeydown = e => {
    if (e.key === 'ArrowDown') { sel = Math.min(hits.length - 1, sel + 1); draw(); e.preventDefault(); }
    else if (e.key === 'ArrowUp') { sel = Math.max(0, sel - 1); draw(); e.preventDefault(); }
    else if (e.key === 'Enter' && hits[sel]) { closeModal(); hits[sel].run(); }
    else if (e.key === 'Escape') closeModal();
  };
  draw(); input.focus();
}

/* ============================================================== actions */
async function undo() { if (!S.meta || !S.meta.can_undo) return; await attempt(() => api('undo', { doc: S.active })); await reloadMeta(); after(); }
async function redo() { if (!S.meta || !S.meta.can_redo) return; await attempt(() => api('redo', { doc: S.active })); await reloadMeta(); after(); }
function after() { if (S.tool) schedulePreview(); else if (S.panel === 'insights') renderInspector(); }
async function keepVisible() {
  if (!S.meta || S.meta.visible === S.meta.rows) return toast('Filter or search first; then this keeps only the rows shown.');
  if (!confirm(`Keep only the ${fmt(S.meta.visible)} rows shown and delete the other ${fmt(S.meta.rows - S.meta.visible)}? You can undo this.`)) return;
  const all = [];
  for (let start = 0; start < S.meta.visible; start += 1000) { const r = await api('rows', { doc: S.active, start, count: 1000 }); all.push(...r.rows.map(x => x.i)); }
  await edit({ op: 'keep_rows', rows: all });
  await api('view', { doc: S.active, filters: {}, query: '' }); await reloadMeta();
}
function toggleFocus(force) {
  const app = document.querySelector('.app');
  const on = force === undefined ? !app.classList.contains('focus') : force;
  app.classList.toggle('focus', on);
  setTimeout(() => paintRows(), 50);
}
function moreMenu(x, y) {
  if (isDemo()) return menu(x, y, [
    ['Download Excel', () => downloadTable('xlsx')], ['Download CSV', () => downloadTable('csv')],
    '-',
    ['Try another sample dataset', () => loadSample()], ['Keep only the rows shown', keepVisible], ['Rename this table', () => S.active && renameDoc(S.active)],
    ['Open this table in a new window', () => S.active && window.open('/?doc=' + S.active, '_blank')],
    '-',
    ['Focus on the table', () => toggleFocus(), '', 'Ctrl Shift F'], ['Source code on GitHub', () => window.open(DEMO_REPO, '_blank', 'noopener')],
  ]);
  menu(x, y, [
    ['Save as…', saveAsDialog], ['Download Excel', () => downloadTable('xlsx')], ['Download CSV', () => downloadTable('csv')],
    '-',
    ['Save project…', saveProjectDialog], ['Open project…', openProjectDialog], ['Combine a folder…', () => combineFolderDialog()],
    '-',
    ['Paste a table from Excel', pasteTable], ['Keep only the rows shown', keepVisible], ['Rename this table', () => S.active && renameDoc(S.active)],
    ['Open this table in a new window', () => S.active && window.open('/?doc=' + S.active, '_blank')],
    '-',
    ['Focus on the table', () => toggleFocus(), '', 'Ctrl Shift F'], ['Settings', settingsDialog], ['Open settings folder', () => attempt(() => api('open_folder', { kind: 'settings' }))],
    '-',
    ['Stop Data Workbench', async () => { if (S.docs.some(d => d.dirty) && !confirm('Some tables have unsaved changes. Stop anyway?')) return; await attempt(() => api('shutdown')); stoppedHere(); }, 'danger'],
  ]);
}

/* ======================================================= standard cleanup */
/* One click: every standard fix, consistent name order and exact duplicates, as one undoable change. */
async function cleanEverything(all) {
  if (!S.meta && !all) return toast('Open a table first.', 'error');
  const btn = $('#cleanupBtn');
  if (btn) { btn.disabled = true; btn.dataset.label = btn.innerHTML; btn.innerHTML = '<span class="spin"></span> Cleaning…'; }
  const r = await attempt(() => api('clean_everything', { doc: S.active, all: !!all }));
  if (btn) { btn.disabled = false; btn.innerHTML = btn.dataset.label; }
  if (!r) return;
  await refreshDocs(); await reloadMeta(); after();
  const notes = `${r.identical_kept ? ` ${plural(r.identical_kept, 'row')} exactly repeat another row but were kept: with no ID column they may be real (two identical purchases). Use Remove duplicates if they're copies.` : ''}${(r.reviews || []).length ? ` Needs a look: ${r.reviews.join('; ')}.` : ''}`;
  guideDone('clean');
  if (!r.cells && !r.rows_removed && !r.moved && !(r.fills || []).length) return toast((all ? 'Every open table is already clean.' : 'Nothing to clean: this table is already tidy.') + notes);
  const byCol = {};
  if (r.results.length === 1) r.results[0].fixes.forEach(f => { byCol[f.column] = (byCol[f.column] || 0) + f.count; });
  const what = r.results.length === 1 ? Object.entries(byCol).sort((a, b) => b[1] - a[1]).map(([c, n]) => `${c} ${fmt(n)}`).join(', ') : r.results.map(x => `${x.label}: ${fmt(x.cells)}`).join(', ');
  const moved = r.moved ? ` Moved ${plural(r.moved, 'value')} into the right columns.` : '';
  const filled = (r.fills || []).map(f => ` From ${f.source} (matched on ${f.key}): ${[f.filled ? `filled ${plural(f.filled, 'blank cell')}` : '', f.columns_added.length ? `added ${f.columns_added.join(', ')}` : ''].filter(Boolean).join(', ') || 'nothing new'}${f.conflicts ? `; ${fmt(f.conflicts)} cells disagree and were left as they were` : ''}.`).join('');
  toast(`Cleaned up ${plural(r.cells, 'cell')}${r.rows_removed ? ` and removed ${plural(r.rows_removed, 'exact duplicate row')}` : ''}${all ? ` across ${plural(r.results.length, 'table')}` : ''}${what ? ` (${what})` : ''}.${moved}${filled}${r.ids_kept ? ` ${plural(r.ids_kept, 'ID')} couldn't be standardised and were left as they were.` : ''}${all ? ' Undo works per table.' : ''}${notes}`, '',
    all ? { label: 'History', run: () => openDrawer && openDrawer('history') } : { label: 'Undo', run: undo });
}
async function explainTable() {
  if (!S.meta) return toast('Open a table first.', 'error');
  const shell = `<header><h2>What's in this table</h2><p>${esc(S.meta.label)}: every column in plain words, and numbers worth a second look.</p></header>`;
  const m0 = modal(`${shell}<div class="body"><p><span class="spin"></span> <span class="muted">Reading every column…</span></p></div><footer><span style="flex:1"></span><button class="btn" data-close>Close</button></footer>`, null, true);
  const x = await attempt(() => api('explain', { doc: S.active }));
  if (!x) return closeModal();
  if (!document.body.contains(m0)) return;  // closed while it was reading
  const cell = v => v == null ? '' : typeof v === 'number' ? fmt(v) : String(v);
  const table = (rows, cols) => rows.length ? `<div class="explain-scroll"><table class="explain"><thead><tr>${cols.map(c => `<th>${esc(c)}</th>`).join('')}</tr></thead><tbody>${rows.map(r => `<tr>${cols.map(c => `<td>${esc(cell(r[c]))}</td>`).join('')}</tr>`).join('')}</tbody></table></div>` : '';
  const odd = x.unusual.length
    ? `<p>${plural(x.unusual.length, 'number')} ${x.unusual.length === 1 ? 'looks' : 'look'} out of place compared with the rest of ${x.unusual.length === 1 ? 'its' : 'their'} column. They may be typing mistakes, or real cases worth a closer look.</p>${table(x.summary, ['Column', 'Unusual values', 'Most rows are between', 'Flagged when'])}${table(x.unusual, ['Row in file', 'Column', 'Value', 'Why'])}`
    : '<p>No odd numbers: every number sits within the usual range of its column.</p>';
  modal(`${shell}
    <div class="body"><h3>Each column</h3>${table(x.columns, ['Column', 'Holds', 'Filled', 'Different values', 'Most common', 'Smallest', 'Largest', 'Average'])}
    <h3>Numbers that look out of place</h3>${odd}
    <p class="hint">Insights › Export to Excel puts both lists in the workbook too.</p></div>
    <footer><span style="flex:1"></span><button class="btn primary" data-close>Done</button></footer>`, null, true);
}

function fillFromAnother() {
  if (!S.meta) return toast('Open the table you want to complete first.', 'error');
  setRail('files');
  toast('Open the file that holds the missing details (for example a customer, patient or employee list), then press Clean everything on this table. It matches rows on an ID, email or phone, fills blanks without overwriting, and adds columns like Tier.');
}
async function oneRowPerPerson() {
  if (!S.meta) return toast('Open a table first.', 'error');
  const x = await attempt(() => api('rollup', { doc: S.active }));
  if (!x) return;
  await refreshDocs();
  toast(`Linked ${fmt(x.records)} records by ${x.id} into ${plural(x.rows, 'row')}, one per person, with their history.`, '', { label: 'Show', run: async () => { await activate(x.opened[0]); setMode('table'); } });
}
async function openCleanup() {
  if (!S.meta) return toast('Open a table first.', 'error');
  S.tool = null; clearPreview(); S.panel = 'cleanup'; S.cleanup = null;
  if (S.rail === 'tools') renderToolRail();
  renderInspector();
  const r = await attempt(() => api('cleanup_plan', { doc: S.active }));
  if (!r || S.panel !== 'cleanup') return;
  S.cleanup = r.items;
  renderInspector();
  previewCleanup();
}
const previewCleanup = debounce(async () => {
  if (S.panel !== 'cleanup' || !S.cleanup) return;
  const box = $('#cleanupPreview');
  const on = S.cleanup.filter(i => i.on);
  if (!on.length) { S.overlay = {}; paintRows(); if (box) box.innerHTML = '<p class="hint">Tick the fixes you want.</p>'; return; }
  if (box) box.innerHTML = '<span class="spin"></span> <span class="muted">Working out the changes…</span>';
  const token = Symbol(); S.previewToken = token;
  try {
    const r = await api('cleanup_preview', { doc: S.active, items: S.cleanup, window: renderedIndices() });
    if (S.previewToken !== token || S.panel !== 'cleanup') return;
    S.preview = r; S.overlay = r.overlay || {}; paintRows();
    if ($('#cleanupPreview')) $('#cleanupPreview').innerHTML = previewHTML(r);
  } catch (err) { if ($('#cleanupPreview')) $('#cleanupPreview').innerHTML = `<div class="error">${esc(err.message)}</div>`; }
}, 250);
function renderCleanupPanel(el) {
  const items = S.cleanup;
  const byCol = {};
  (items || []).forEach((it, k) => (byCol[it.column] = byCol[it.column] || []).push([it, k]));
  const kinds = { name: 'names', id: S.boot.settings.id.label + 's', email: 'emails', phone: 'phone numbers' };
  el.innerHTML = `<div class="insp-head"><div class="row"><h2>Clean up ${esc(S.meta.label)}</h2><span class="spacer"></span><button class="icon-btn" id="cuClose" aria-label="Close"><svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6 6 18"/></svg></button></div>
    <p>Fixes found in this table. Untick anything you want to leave alone; changes show in yellow before you apply them.</p></div>
    <div class="insp-body">${!items ? '<span class="spin"></span> <span class="muted">Looking through every column…</span>' : !items.length ? '<p class="hint">Nothing to clean up: no extra spaces, and names, IDs, emails and phones are already consistent.</p>' :
      Object.entries(byCol).map(([col, list]) => `<div class="cu-col"><div class="cu-head"><b>${esc(col)}</b>${list[0][0].kind ? `<span class="kind">${esc(kinds[list[0][0].kind] || list[0][0].kind)}</span>` : ''}</div>
        ${list.map(([it, k]) => `<label class="toggle cu-item"><input type="checkbox" data-cu="${k}" ${it.on ? 'checked' : ''}><span><b>${esc(it.label)}</b> <span class="muted">${fmt(it.count)} · ${esc(it.reason)}</span></span></label>`).join('')}</div>`).join('')}
      ${items && items.length ? `<label class="toggle" style="margin-top:8px"><input type="checkbox" id="cuRemember"><span>Remember these choices for next time</span></label>` : ''}
      <div class="preview" id="cleanupPreview"></div></div>
    <div class="actions-bar"><button class="btn primary" id="cuApply" ${items && items.length ? '' : 'disabled'}>Apply fixes</button><span class="spacer"></span><button class="link" id="cuAll">Select all</button><button class="link" id="cuNone">None</button></div>`;
  $('#cuClose').onclick = () => { S.panel = 'insights'; S.cleanup = null; clearPreview(); renderInspector(); };
  $$('[data-cu]', el).forEach(c => c.onchange = () => { S.cleanup[+c.dataset.cu].on = c.checked; previewCleanup(); });
  $('#cuAll').onclick = () => { (S.cleanup || []).forEach(i => i.on = true); renderInspector(); previewCleanup(); };
  $('#cuNone').onclick = () => { (S.cleanup || []).forEach(i => i.on = false); renderInspector(); previewCleanup(); };
  $('#cuApply').onclick = async () => {
    const r = await attempt(() => api('cleanup_apply', { doc: S.active, items: S.cleanup, remember: $('#cuRemember') && $('#cuRemember').checked }));
    if (!r) return;
    if (r.summary) { S.panel = 'insights'; S.cleanup = null; await afterApply(r, 'Clean up'); }
  };
  if (S.preview && items) $('#cleanupPreview').innerHTML = previewHTML(S.preview);
}

/* ============================================================ refresh */
async function refreshDoc(id) {
  const d = doc(id) || S.meta;
  const r = await attempt(() => api('refresh', { doc: id }));
  if (!r) return;
  if (id === S.active) { clearPreview(); await reloadMeta(); }
  const x = r.result;
  let msg = `Refreshed: ${plural(x.rows, 'row')}, ${plural(x.steps, 'step')} re-run`;
  if (x.report) { const bad = x.report.files.filter(f => f.error); msg += ` from ${plural(x.report.files.length - bad.length, 'file')}` + (bad.length ? ` (${bad.length} could not be read)` : ''); }
  if (x.manual_edits_not_replayed) msg += `. ${plural(x.manual_edits_not_replayed, 'hand edit')} not repeated; use tools for changes you want to keep.`;
  toast(msg, '', { label: 'Undo', run: undo });
}

/* ======================================================= combine a folder */
function combineFolderDialog(folder) {
  let renames = {};
  modal(`<header><h2>Combine a folder</h2><p>Stacks every CSV and Excel file into one table. Columns are matched by name, ignoring case, spaces and punctuation. Later, <b>Refresh</b> picks up new files and re-runs your steps.</p></header>
    <div class="body">
      <div class="field"><label for="cfFolder">Folder</label><input type="text" id="cfFolder" value="${esc(folder || (S.files && S.files.folder) || '')}"></div>
      <div class="two"><div class="field"><label for="cfPattern">File names matching</label><input type="text" id="cfPattern" value="*" title="Use * as a wildcard, e.g. *Fall*.xlsx"></div>
      <div class="field"><label for="cfSheet">Excel sheet</label><select id="cfSheet"><option value="">First sheet</option><option value="*">Every sheet</option><option value="named">Sheet named…</option></select></div></div>
      <div class="field" id="cfSheetNameBox" hidden><input type="text" id="cfSheetName" placeholder="Sheet name"></div>
      <label class="toggle"><input type="checkbox" id="cfSub"><span>Include subfolders</span></label>
      <div id="cfReport"></div>
    </div>
    <footer><button class="btn" data-close>Cancel</button><button class="btn" id="cfPreview">Check files</button><button class="btn primary" id="cfGo">Combine</button></footer>`, m => {
    const spec = () => ({ folder: $('#cfFolder', m).value.trim(), pattern: $('#cfPattern', m).value.trim() || '*', subfolders: $('#cfSub', m).checked,
      sheet: $('#cfSheet', m).value === 'named' ? $('#cfSheetName', m).value.trim() : $('#cfSheet', m).value, renames });
    $('#cfSheet', m).onchange = () => { $('#cfSheetNameBox', m).hidden = $('#cfSheet', m).value !== 'named'; };
    const check = async () => {
      const box = $('#cfReport', m); box.innerHTML = '<span class="spin"></span> Reading files…';
      try {
        const r = await api('combine_folder', { ...spec(), preview: true });
        const ok = r.files.filter(f => !f.error);
        box.innerHTML = `<div class="section-title">${plural(ok.length, 'file')} · ${plural(r.rows, 'row')}${r.files.length > ok.length ? ` · <span style="color:var(--flag)">${r.files.length - ok.length} skipped</span>` : ''}</div>
          <table class="list-table"><tr><th>File</th><th>Rows</th><th>Note</th></tr>${r.files.map(f => `<tr><td>${esc(f.file)}${f.sheet ? ' · ' + esc(f.sheet) : ''}</td><td class="n">${fmt(f.rows)}</td><td>${f.error ? `<span style="color:var(--flag)">${esc(f.error)}</span>` : ''}</td></tr>`).join('')}</table>
          <div class="section-title">Columns (rename to merge or tidy)</div>
          <table class="list-table"><tr><th>Column</th><th>In files</th><th>Spellings seen</th></tr>${r.columns.map(c => `<tr><td><input type="text" data-rename="${esc(c.key)}" value="${esc(c.name)}"></td><td class="n" ${c.files < c.of ? 'style="color:var(--flag)"' : ''}>${c.files} of ${c.of}</td><td class="muted">${esc(c.spellings.join(', '))}</td></tr>`).join('')}</table>
          <p class="muted">Columns missing from some files are left blank for those rows. A <b>Source file</b> column records where each row came from.</p>`;
        $$('[data-rename]', box).forEach(i => i.onchange = () => { renames[i.dataset.rename] = i.value.trim(); });
      } catch (e) { box.innerHTML = `<div class="preview"><div class="error">${esc(e.message)}</div></div>`; }
    };
    $('#cfPreview', m).onclick = check;
    $('#cfGo', m).onclick = async () => {
      const r = await attempt(() => api('combine_folder', spec()));
      if (!r) return;
      closeModal(); await refreshDocs(); await activate(r.opened[0]);
      toast(`Combined ${plural(r.report.files.filter(f => !f.error).length, 'file')} into ${plural(r.report.rows, 'row')}`);
    };
    if (spec().folder) check();
  }, true);
}

/* ============================================================ projects */
function saveProjectDialog() {
  if (!S.docs.length) return toast('Open some tables first.', 'error');
  const base = (S.files && S.files.folder) || S.boot.settings.studio.workspace || S.boot.home;
  modal(`<header><h2>Save project</h2><p>A project remembers where each table comes from, every tool step, and your connections. It stores no data, so it is safe to keep anywhere. Opening it rebuilds everything from the current files.</p></header>
    <div class="body"><div class="field"><label for="pjPath">Save to</label><input type="text" id="pjPath" value="${esc(base.replace(/[\\/]$/, '') + (base.includes('\\') ? '\\' : '/') + 'My report.dwproj')}"></div>
    ${S.docs.some(d => !d.source) ? `<p class="hint">Tables that were uploaded or pasted can't be rebuilt from a project: ${S.docs.filter(d => !d.source).map(d => esc(d.label)).join(', ')}. Open them from a folder instead.</p>` : ''}</div>
    <footer><button class="btn" data-close>Cancel</button><button class="btn primary" id="pjGo">Save project</button></footer>`, m => {
    $('#pjGo', m).onclick = async () => {
      const r = await attempt(() => api('project_save', { path: $('#pjPath', m).value.trim() }));
      if (r) { closeModal(); toast('Saved project to ' + r.path, '', { label: 'Show in folder', run: () => api('reveal', { path: r.path }) }); }
    };
  });
}
function openProjectDialog() {
  const p = prompt('Path of the project (.dwproj) to open. You can also click it in the Files panel.');
  if (p) openPath(p.trim().replace(/^"|"$/g, ''));
}

/* ============================================================= connect */
function openConnect() {
  if (!S.meta) return toast('Open a table first.', 'error');
  if (S.docs.length < 2) return toast('Open the other table too (Files panel), then connect them.', 'error');
  const other = S.docs.find(d => d.id !== S.active);
  S.tool = null; clearPreview();
  S.connect = { other: other.label, left: [], right: [], ids: true, result: null, suggestions: null };
  S.panel = 'connect'; renderInspector(); suggestKeys();
}
async function suggestKeys() {
  const c = S.connect;
  const r = await attempt(() => api('link_suggest', { doc: S.active, other: c.other }), true);
  if (!r || S.connect !== c) return;
  c.suggestions = r.suggestions;
  if (!c.left.length && r.suggestions.length) { c.left = [r.suggestions[0].left]; c.right = [r.suggestions[0].right]; }
  renderInspector();
  if (c.left.length) checkLink();
}
async function checkLink() {
  const c = S.connect;
  const pairs = c.left.map((l, j) => [l, c.right[j]]).filter(p => p[0] && p[1]);
  if (!pairs.length) { c.result = null; renderInspector(); return; }
  c.busy = true; renderInspector();
  try { c.result = await api('link_check', { doc: S.active, other: c.other, left: pairs.map(p => p[0]), right: pairs.map(p => p[1]), ids: c.ids }); c.error = null; }
  catch (e) { c.result = null; c.error = e.message; }
  c.busy = false; if (S.connect === c) renderInspector();
}
function pct(a, b) { return b ? Math.round(a / b * 1000) / 10 + '%' : '–'; }
function renderConnectPanel(el) {
  const c = S.connect, others = S.docs.filter(d => d.id !== S.active);
  const theirs = (others.find(d => d.label === c.other) || others[0]).columns.map(x => x.name);
  const sel = (list, v, attrs) => `<select ${attrs}><option value="">—</option>${list.map(x => `<option ${x === v ? 'selected' : ''}>${esc(x)}</option>`).join('')}</select>`;
  const keys = c.left.length ? c.left.map((l, j) => [l, c.right[j]]) : [['', '']];
  const r = c.result;
  const kinds = { 'one-to-one': 'One-to-one: each row matches at most one row', 'one-to-many': `One-to-many: some rows match several rows in ${esc(c.other)}`, 'many-to-one': `Many-to-one: some keys repeat in ${esc(S.meta.label)}`, 'many-to-many': 'Many-to-many: keys repeat on both sides; joining would multiply rows' };
  el.innerHTML = `<div class="insp-head"><div class="row"><h2>Connect tables</h2><span class="spacer"></span><button class="icon-btn" id="cnClose" aria-label="Close"><svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6 6 18"/></svg></button></div>
    <p>Check how ${esc(S.meta.label)} lines up with another table before bringing anything across.</p></div>
    <div class="insp-body">
      <div class="field"><label>Other table</label><select id="cnOther">${others.map(d => `<option ${d.label === c.other ? 'selected' : ''}>${esc(d.label)}</option>`).join('')}</select></div>
      ${c.suggestions && c.suggestions.length ? `<div class="field"><span class="label">Likely links</span><div class="chips">${c.suggestions.map((g, k) => `<button class="chip" data-sug="${k}">${esc(g.left)} = ${esc(g.right)} <span class="muted">${Math.round(g.overlap * 100)}% shared</span></button>`).join('')}</div></div>` : c.suggestions ? '<p class="hint">No columns share many values. Choose the matching columns yourself.</p>' : ''}
      <div class="field"><span class="label">Rows match when</span>${keys.map(([l, rr], j) => `<div class="pair-row">${sel(cols(), l, `data-cl="${j}"`)}<span class="eq">=</span>${sel(theirs, rr, `data-cr="${j}"`)}<button class="icon-btn" data-cx="${j}" aria-label="Remove">×</button></div>`).join('')}
        <button class="link" id="cnAdd">+ Also match on another column</button></div>
      <label class="toggle"><input type="checkbox" id="cnIds" ${c.ids ? 'checked' : ''}><span>Treat IDs written differently as the same (l 12345678 = L12345678)</span></label>
      <div class="preview" id="cnResult">${c.busy ? '<span class="spin"></span> Checking every row…' : c.error ? `<div class="error">${esc(c.error)}</div>` : r ? `
        <div class="kpis"><div class="kpi"><b>${pct(r.left.matched, r.left.rows - r.left.blank)}</b><span>of ${esc(S.meta.label)} rows match</span></div><div class="kpi"><b>${pct(r.right.matched, r.right.rows - r.right.blank)}</b><span>of ${esc(c.other)} rows match</span></div><div class="kpi"><b>${fmt(r.left.unmatched + r.right.unmatched)}</b><span>rows without a partner</span></div></div>
        <p><span class="kind">${esc(r.kind)}</span> <span class="muted">${kinds[r.kind]}</span></p>
        ${r.ids_normalized && r.exact_matched < r.left.matched ? `<div class="suggest"><div><b>${fmt(r.left.matched - r.exact_matched)} matches depend on ID formatting</b><span>They only match once IDs are standardized. Run Normalize ${esc(S.boot.settings.id.label)}s on both tables before looking up values.</span></div><button class="btn small" id="cnNorm">Normalize here</button></div>` : ''}
        ${r.near_misses.count ? `<div class="suggest"><div><b>${fmt(r.near_misses.count)} near misses</b><span>Would match if spaces and punctuation were ignored, e.g. ${r.near_misses.sample.slice(0, 2).map(n => `“${esc(n.value)}” vs “${esc(n.other)}”`).join(', ')}</span></div></div>` : ''}
        ${r.left.blank ? `<p class="muted">${plural(r.left.blank, 'row')} in ${esc(S.meta.label)} have a blank key and can't match.</p>` : ''}
        ${r.left.unmatched ? `<div class="section-title">In ${esc(S.meta.label)} but not ${esc(c.other)} (${fmt(r.left.unmatched)})</div><div class="bars">${r.left.unmatched_sample.slice(0, 8).map(u => `<div class="bar" data-goto="${u.row}"><span class="label">Row ${u.row}: ${esc(u.key)}</span><span class="c"></span></div>`).join('')}</div>` : ''}
        ${r.right.unmatched ? `<div class="section-title">In ${esc(c.other)} but not ${esc(S.meta.label)} (${fmt(r.right.unmatched)})</div><div class="bars">${r.right.unmatched_sample.slice(0, 8).map(u => `<div class="bar"><span class="label">Row ${u.row}: ${esc(u.key)}</span><span class="c"></span></div>`).join('')}</div>` : ''}
        ${r.right.duplicate_keys ? `<p class="muted">${plural(r.right.duplicate_keys, 'key')} repeat in ${esc(c.other)}, e.g. ${r.right.duplicate_sample.slice(0, 3).map(d => `${esc(d.key)} (${d.count}×)`).join(', ')}. A lookup returns all of their values joined together.</p>` : ''}
        <div class="field inline" style="flex-wrap:wrap;margin-top:10px">
          <button class="btn small primary" id="cnBring">Bring columns over…</button>
          ${r.left.unmatched ? '<button class="btn small" id="cnUnL">Unmatched here → new table</button>' : ''}
          ${r.right.unmatched ? `<button class="btn small" id="cnUnR">Unmatched in ${esc(c.other)} → new table</button>` : ''}
          <button class="btn small" id="cnSave">Remember this connection</button></div>` : '<p class="hint">Choose the matching columns to see how well the tables line up.</p>'}</div>
    </div>`;
  $('#cnClose').onclick = () => { S.panel = 'insights'; S.connect = null; renderInspector(); };
  $('#cnOther').onchange = e => { S.connect = { other: e.target.value, left: [], right: [], ids: c.ids, result: null, suggestions: null }; renderInspector(); suggestKeys(); };
  $$('[data-sug]', el).forEach(b => b.onclick = () => { const g = c.suggestions[+b.dataset.sug]; c.left = [g.left]; c.right = [g.right]; checkLink(); });
  $$('[data-cl]', el).forEach(s2 => s2.onchange = () => { if (!c.left.length) { c.left = ['']; c.right = ['']; } c.left[+s2.dataset.cl] = s2.value; checkLink(); });
  $$('[data-cr]', el).forEach(s2 => s2.onchange = () => { if (!c.left.length) { c.left = ['']; c.right = ['']; } c.right[+s2.dataset.cr] = s2.value; checkLink(); });
  $$('[data-cx]', el).forEach(b => b.onclick = () => { c.left.splice(+b.dataset.cx, 1); c.right.splice(+b.dataset.cx, 1); checkLink(); });
  $('#cnAdd').onclick = () => { if (!c.left.length) { c.left = ['']; c.right = ['']; } c.left.push(''); c.right.push(''); renderInspector(); };
  $('#cnIds').onchange = e => { c.ids = e.target.checked; checkLink(); };
  $$('[data-goto]', el).forEach(b => b.onclick = () => goToRow(+b.dataset.goto));
  const pairs = () => c.left.map((l, j) => [l, c.right[j]]).filter(p => p[0] && p[1]);
  if ($('#cnBring')) $('#cnBring').onclick = () => {
    const p = pairs();
    S.panel = 'tool';
    chooseTool('join', { references: [{ alias: c.other, left: p.map(x => x[0]), right: p.map(x => x[1]), values: [], record_mapping: {}, destinations: {} }] });
    toast('Tick the columns to bring over, check the yellow preview, then Apply.');
  };
  if ($('#cnNorm')) $('#cnNorm').onclick = () => chooseTool('normalize_id', { columns: pairs().map(x => x[0]) });
  const unmatched = async side => { const p = pairs(); const x = await attempt(() => api('link_unmatched', { doc: S.active, other: c.other, left: p.map(q => q[0]), right: p.map(q => q[1]), side, ids: c.ids })); if (x) { await refreshDocs(); activate(x.opened[0]); } };
  if ($('#cnUnL')) $('#cnUnL').onclick = () => unmatched('left');
  if ($('#cnUnR')) $('#cnUnR').onclick = () => unmatched('right');
  if ($('#cnSave')) $('#cnSave').onclick = async () => { const p = pairs(); const x = await attempt(() => api('link_save', { doc: S.active, other: c.other, left: p.map(q => q[0]), right: p.map(q => q[1]), ids: c.ids })); if (x) toast('Connection saved. It is kept in your project when you save one.'); };
}

/* ==================================================== copy between tables */
function copyColumnsDialog(columns) {
  const others = S.docs.filter(d => d.id !== S.active);
  const rows = [...S.sel.rows];
  modal(`<header><h2>Copy ${columns.length === 1 ? `“${esc(columns[0])}”` : plural(columns.length, 'column')} to another table</h2>
    <p>${rows.length ? `Only the ${plural(rows.length, 'selected row')}.` : 'All rows.'} Rows are copied in order; to match rows by an ID instead, use Lookup / return fields.</p></header>
    <div class="body"><div class="field"><label for="cpTarget">Copy into</label><select id="cpTarget"><option value="new">A new table</option>${others.map(d => `<option value="${d.id}">${esc(d.label)} (${plural(d.rows, 'row')})</option>`).join('')}</select></div>
    <div class="field" id="cpModeBox"><label for="cpMode">How</label><select id="cpMode"><option value="columns">Add as new columns (same number of rows)</option><option value="append">Add as new rows (same column names)</option></select></div></div>
    <footer><button class="btn" data-close>Cancel</button><button class="btn primary" id="cpGo">Copy</button></footer>`, m => {
    const sync = () => { $('#cpModeBox', m).hidden = $('#cpTarget', m).value === 'new'; };
    $('#cpTarget', m).onchange = sync; sync();
    $('#cpGo', m).onclick = async () => {
      const target = $('#cpTarget', m).value;
      const r = await attempt(() => api('transfer', { doc: S.active, target, columns, rows: rows.length ? rows : null, mode: $('#cpMode', m).value }));
      if (!r) return;
      closeModal(); await refreshDocs(); await activate(r.target);
      toast(`Copied into ${doc(r.target).label}`, '', { label: 'Undo', run: undo });
    };
  });
}

/* ============================================================ chrome wiring */
function bindChrome() {
  $$('.rail-switch button').forEach(b => b.onclick = () => setRail(b.dataset.rail));
  $('#commandTrigger').onclick = palette;
  $('#undoBtn').onclick = undo; $('#redoBtn').onclick = redo;
  $('#saveBtn').onclick = quickSave;
  $('#moreBtn').onclick = e => { const r = e.currentTarget.getBoundingClientRect(); moreMenu(r.right - 220, r.bottom + 4); };
  $('#cleanupBtn').onclick = () => cleanEverything(false);
  $$('[data-mode]').forEach(b => b.onclick = () => setMode(b.dataset.mode));
  $('#brand').onclick = () => goHome();
  $('#brand').onkeydown = e => { if (e.key === 'Enter') goHome(); };
  $('#connectBtn').onclick = openConnect;
  $('#refreshBtn').onclick = () => S.active && refreshDoc(S.active);
  window.addEventListener('pagehide', () => { if (isDemo()) return; try { navigator.sendBeacon('/api/bye?token=' + encodeURIComponent(window.DW_TOKEN), new Blob(['{}'], { type: 'application/json' })); } catch {} });
  $$('[data-drawer]').forEach(b => b.onclick = () => openDrawer(b.dataset.drawer));
  $('#searchInput').addEventListener('input', debounce(async e => { if (!S.active) return; await attempt(() => api('view', { doc: S.active, query: e.target.value })); await reloadMeta(); }, 300));
  $('#fileInput').onchange = e => { uploadFiles([...e.target.files]); e.target.value = ''; };
  $('#recipeInput').onchange = async e => {
    const file = e.target.files[0]; e.target.value = '';
    if (!file) return;
    try { const data = JSON.parse(await file.text()); await api('recipe_import', { data }); toast('Imported workflow'); renderWorkflowRail(); }
    catch (err) { toast('Could not import that file: ' + err.message, 'error'); }
  };
  bindGrid();
  let depth = 0;
  window.addEventListener('dragenter', e => { if ([...e.dataTransfer.types].includes('Files')) { depth++; $('#dropzone').hidden = false; } });
  window.addEventListener('dragleave', () => { depth = Math.max(0, depth - 1); if (!depth) $('#dropzone').hidden = true; });
  window.addEventListener('dragover', e => e.preventDefault());
  window.addEventListener('drop', e => { e.preventDefault(); depth = 0; $('#dropzone').hidden = true; if (e.dataTransfer.files.length) uploadFiles([...e.dataTransfer.files]); });
  window.addEventListener('resize', debounce(() => paintRows(), 100));
  document.addEventListener('mousedown', e => { if (!e.target.closest('.menu-pop')) closeMenus(); });
  document.addEventListener('keydown', e => {
    const typing = e.target.matches('input, textarea, select') && !e.target.matches('[type=checkbox]');
    const k = e.key.toLowerCase(), mod = e.ctrlKey || e.metaKey;
    if (mod && k === 'k') { e.preventDefault(); palette(); return; }
    if (mod && k === 's') { e.preventDefault(); quickSave(); return; }
    if (mod && k === 'o') { e.preventDefault(); isDemo() ? loadSample() : setRail('files'); return; }
    if (mod && e.shiftKey && k === 'f') { e.preventDefault(); toggleFocus(); return; }
    if (mod && k === 'enter' && S.tool) { e.preventDefault(); applyTool(); return; }
    if (mod && k === 'f' && !e.shiftKey) { e.preventDefault(); $('#searchInput').focus(); return; }
    if (e.key === 'Escape') {
      if (!$('#overlay').hidden) return closeModal();
      if (S.sheet) return phoneSheet(null);
      if ($('.menu-pop')) return closeMenus();
      if (S.tool && !typing) return closeTool();
      if (S.drawer) return openDrawer(S.drawer);
    }
    if (typing) return;
    if (mod && k === 'z' && !e.shiftKey) { e.preventDefault(); undo(); }
    else if (mod && (k === 'y' || (k === 'z' && e.shiftKey))) { e.preventDefault(); redo(); }
  });
  window.addEventListener('beforeunload', e => {
    // Closing the last window stops Data Workbench, so warn about unsaved tables (the demo keeps nothing anyway).
    if (!isDemo() && S.docs.some(d => d.dirty)) { e.preventDefault(); e.returnValue = ''; }
  });
}

/* Start only after every script on the page has loaded (Home, Insights, SQL... live in later files). */
function start() {
  // a slow first start (a new computer, a busy antivirus) shows what's happening instead of a blank window
  let done = false;
  setTimeout(() => {
    if (done || document.querySelector('.slow-start')) return;
    const el = document.createElement('div');
    el.className = 'slow-start empty';
    el.innerHTML = `<div><h1>Starting Data Workbench…</h1><p>The first start on a computer can take a minute while Windows checks the new files.</p>
      <p>If nothing changes after two minutes, close this window and start Data Workbench again. Details are in the <b>logs</b> folder next to Start Data Workbench.bat (studio.log).</p></div>`;
    Object.assign(el.style, { position: 'fixed', inset: '0', zIndex: '9999', background: 'var(--bg, #0b1030)' });
    document.body.appendChild(el);
  }, 6000);
  boot().then(() => { done = true; try { sessionStorage.removeItem('dw.bootRetries'); } catch { /* ignore */ } const el = document.querySelector('.slow-start'); if (el) el.remove(); }).catch(err => {
    done = true;
    reportClientError('start: ' + err.message, 'boot');
    // usually a part of the page didn't arrive (the app was restarting): load it again, a few times at most
    let tries = 0;
    try { tries = +sessionStorage.getItem('dw.bootRetries') || 0; sessionStorage.setItem('dw.bootRetries', tries + 1); } catch { /* ignore */ }
    document.body.innerHTML = `<div class="empty"><div><h1>${tries < 3 ? 'Starting Data Workbench…' : 'Data Workbench could not start'}</h1><p>${esc(err.message)}</p><p>${tries < 3 ? 'Trying again…' : 'Close this window and start Data Workbench again. Details are in the logs folder (studio.log).'}</p></div></div>`;
    const again = () => fetch('/api/ping', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-DW-Token': window.DW_TOKEN }, body: '{}' })
      .then(r => r.json()).then(r => { if (r.closing) { try { window.close(); } catch { /* ignore */ } } else location.reload(); })
      .catch(() => setTimeout(again, 3000));
    if (tries < 3) setTimeout(again, 1500);
  });
}
if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
