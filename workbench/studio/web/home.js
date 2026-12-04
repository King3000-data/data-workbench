/* Data Workbench: home screen (command center) shown when no table is in view. */
'use strict';

const HOME_ICONS = {
  explorer: '<path d="M4 20V10"/><path d="M10 20V4"/><path d="M16 20v-7"/><path d="M3 20h18"/><circle cx="19" cy="6" r="2.5"/>',
  clean: '<path d="m4 20 7-7"/><path d="M14.5 4.5 19.5 9.5"/><path d="m12 7 5 5-6 6-5-5z"/><path d="M19 2v3M17.5 3.5h3"/>',
  combine: '<path d="M3 7h6l2 2h10v10H3z"/><path d="M8 14h8M12 10v8"/>',
  connect: '<rect x="3" y="4" width="7" height="7" rx="1.5"/><rect x="14" y="13" width="7" height="7" rx="1.5"/><path d="M10 7.5h3a2 2 0 0 1 2 2V13"/>',
  analyze: '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
  predict: '<path d="M3 17l5-5 4 3 8-8"/><path d="M15 7h5v5"/>',
  sql: '<ellipse cx="12" cy="5.5" rx="7" ry="2.5"/><path d="M5 5.5v13c0 1.4 3.1 2.5 7 2.5s7-1.1 7-2.5v-13"/><path d="M5 12c0 1.4 3.1 2.5 7 2.5s7-1.1 7-2.5"/>',
  report: '<path d="M6 3h9l4 4v14H6z"/><path d="M14 3v5h5"/><path d="M9 17v-3M12 17v-5M15 17v-2"/>',
  workflow: '<circle cx="5" cy="6" r="2"/><circle cx="5" cy="18" r="2"/><circle cx="19" cy="12" r="2"/><path d="M7 6h4a3 3 0 0 1 3 3v0a3 3 0 0 0 3 3M7 18h4a3 3 0 0 0 3-3v0a3 3 0 0 1 3-3"/>',
  insights: '<path d="M9 18h6M10 21h4"/><path d="M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2V16h5v-.1c0-.8.4-1.5 1-2A6 6 0 0 0 12 3z"/>',
  spark: '<path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5 18 18M6 18l2.5-2.5M15.5 8.5 18 6"/>',
  er: '<path d="M13 2L4 14h7l-1 8 9-12h-7z"/>',
  explain: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/><path d="M11 8v4M11 14.5v.01"/>',
  lock: '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
};
const homeIcon = k => `<svg viewBox="0 0 24 24" aria-hidden="true">${HOME_ICONS[k]}</svg>`;

/* Each tile: what it does, and whether it needs an open table first. */
const HOME_TILES = [
  { id: 'insights', title: 'Insights briefing', text: 'What is changing, which groups to watch, what it means and what to do.', needs: 1, run: () => setMode('insights') },
  { id: 'clean', title: 'Clean everything', text: 'One click: works out what every column holds (names, IDs, dates, money, codes) and tidies it. Undo anytime.', needs: 1, run: () => cleanEverything(false) },
  { id: 'combine', title: 'Combine a folder', text: 'Stack every monthly, quarterly or term file into one table; columns matched automatically.', needs: 0, run: () => combineFolderDialog() },
  { id: 'connect', title: 'Connect tables', text: 'Match two tables by ID, see match rates and who is missing.', needs: 2, run: () => openConnect() },
  { id: 'analyze', title: 'Analyze & forecast', text: 'Any number over time (sales, readmissions, GPA…), with forecasts for what comes next.', needs: 1, run: () => setMode('analyze') },
  { id: 'predict', title: 'Predict outcomes', text: 'Who is likely to churn, default, return, be readmitted or not come back, and why.', needs: 1, run: () => setMode('predict') },
  { id: 'sql', title: 'SQL', text: 'Ask questions in SQL across every open table.', needs: 1, run: () => setMode('sql') },
  { id: 'report', title: 'Export a report', text: 'Excel with real charts, plus a PDF, from your analysis.', needs: 1, run: () => openReport() },
];

function goHome() {
  // switch the views by hand: setMode('table') would repaint rows of the table we're leaving
  S.mode = 'table';
  $$('[data-mode]').forEach(b => b.classList.toggle('on', b.dataset.mode === 'table'));
  $('#gridWrap').hidden = false;
  ['#analyze', '#predict', '#sql'].forEach(id => { $(id).hidden = true; });
  activate(null);
}

const SAMPLE_ICONS = { school: '🎓', hospital: '🏥', retail: '🛒', claims: '🧾', loans: '🏦', hr: '👥', saas: '💻', shipping: '📦' };

/* Pick a made-up dataset from any industry: each is messy like a real export and has real patterns to find. */
async function loadSample() {
  const list = await attempt(() => api('samples'));
  if (!list) return;
  modal(`<header><h2>Try sample data</h2><p>Made-up but realistic data from different kinds of work. Each one is messy like a real
    export (mixed formats, typos, values in the wrong column) and has real patterns hidden in it for Insights and Predict to find.</p></header>
    <div class="sample-grid">${list.industries.map(i => `<button class="sample-card" data-sample="${i.id}"><span class="sample-ic">${SAMPLE_ICONS[i.id] || '📄'}</span>
      <b>${esc(i.title)}</b><small>${esc(i.text)}</small></button>`).join('')}</div>
    <footer><button class="btn" data-close>Cancel</button></footer>`, m => {
    $$('[data-sample]', m).forEach(b => b.onclick = () => openSample(b.dataset.sample, b, true));
  }, true);
}

/* Open one sample dataset (from the picker, or the demo's Files panel). */
async function openSample(kind, button, inModal) {
  if (button) {
    button.disabled = true;
    const label = button.querySelector('b') || button.querySelector('span:last-child');
    if (label) label.innerHTML = '<span class="spin"></span> Loading…';
  }
  const r = await attempt(() => api('sample', { kind }));
  if (inModal) closeModal();
  if (!r) { if (S.rail === 'files') renderRail(); return; }
  await refreshDocs();
  await activate(r.opened[0]);
  if (S.rail === 'files') renderRail();
  const text = kind === 'school'
    ? `Loaded made-up data: ${fmt(r.rows)} enrollment rows from ${r.files} term files, plus Advisors. Try Clean everything, then Insights.`
    : `Loaded ${r.title}: ${fmt(r.rows)} rows${r.files > 1 ? ', plus a lookup file to fill gaps from' : ''}. Press Clean everything, then open Insights.`;
  toast(text, '', isDemo() ? { label: 'Clean everything', run: () => cleanEverything(false) } : { label: 'Show files', run: () => api('reveal', { path: r.folder }) });
}

function homeTile(t) {
  const open = S.docs.length;
  const blocked = t.needs > open;
  const hint = !blocked ? '' : t.needs === 2 && open === 1 ? 'Open a second table' : 'Open a file first';
  return `<button class="home-tile ${blocked ? 'waiting' : ''}" data-tile="${t.id}">
    <span class="ic">${homeIcon(t.id)}</span>
    <span class="tt">${esc(t.title)}</span>
    <span class="tx">${esc(t.text)}</span>
    ${hint ? `<span class="need">${esc(hint)}</span>` : ''}
  </button>`;
}

async function runTile(id) {
  const t = HOME_TILES.find(x => x.id === id) || (id === 'explain' && { id, needs: 1, title: 'Explain a table', run: () => explainTable() });
  if (t.needs <= S.docs.length) {
    if (t.needs) await activate(S.active || S.docs[0].id);
    return t.run();
  }
  S.pending = t.run;
  if (isDemo()) return loadSample();
  setRail('files');
  toast(t.needs === 2 && S.docs.length === 1 ? 'Open the second table from the Files panel; then they can be connected.'
    : `Pick a file in the Files panel and it opens straight into ${t.title}. No file handy? Try the sample data.`, '',
    { label: 'Try sample data', run: loadSample });
}

function renderHome() {
  if (isDemo()) return renderDemoHome();
  const boot = S.boot, eng = boot.engines || {}, news = boot.whats_new || { items: [] };
  const recent = (boot.settings.studio.recent || []).slice(0, 6);
  const name = p => p.split(/[\\/]/).pop();
  const chip = (ok, label, tip) => `<span class="eng ${ok ? 'ok' : 'off'}" title="${esc(tip)}"><i></i>${esc(label)}</span>`;
  const el = $('#empty');
  el.classList.add('home');
  el.innerHTML = `<div class="home-wrap">
    <section class="home-hero">
      <div>
        <div class="home-kicker">Data Workbench ${esc(boot.version)} ${chip(true, 'Private', 'Everything runs on this computer; no data is uploaded')}</div>
        <h1>Turn your spreadsheets into insights: clean, connect, analyze and predict.</h1>
        <p>Drop CSV or Excel files anywhere in this window. Every change is previewed before it's applied, and your original files are never changed.</p>
        <div class="actions">
          <button class="btn primary" id="homeFiles">Browse files</button>
          <button class="btn accent" id="homeSample">${homeIcon('spark')} Try sample data</button>
        </div>
        <div class="home-more">or <button class="link inline" id="homeUpload">upload a file</button> · <button class="link inline" id="homePaste">paste from Excel</button> · <button class="link inline" id="homeProject">open a project</button></div>
      </div>
      <div class="home-preview" aria-hidden="true">
        <div class="hp-card"><b>Clean up</b><span class="was">smith, JANE</span><span class="now">Jane Smith</span><span class="was">l12345678</span><span class="now">L12345678</span></div>
        <div class="hp-card hp-chart"><b>Trends over time</b><svg viewBox="0 0 160 120" preserveAspectRatio="none">${[40, 48, 58, 72, 80].map((h, i) => `<rect x="${8 + i * 30}" y="${116 - h}" width="20" height="${h}" rx="3"/>`).join('')}<path class="fc" d="M18 66 L48 58 L78 48 L108 34 L138 26"/></svg><span class="muted">up 12% since last year</span></div>
        <div class="hp-card"><b>Predict</b><span class="meter"><i style="width:78%"></i></span><span class="muted">78% of at-risk cases found in the top 30%</span></div>
      </div>
    </section>

    <section class="home-grid">${HOME_TILES.map(homeTile).join('')}</section>

    <section class="home-cols">
      <div class="home-card">
        <h3>${S.docs.length ? 'Open now' : 'Recent'}</h3>
        ${S.docs.length ? S.docs.map(d => `<button class="file-row" data-doc="${d.id}">${fileIcon()}<span>${esc(d.label)}<span class="meta">${fmt(d.rows)} rows · ${d.columns.length} columns</span></span></button>`).join('') : ''}
        ${S.docs.length && recent.length ? '<div class="section-title">Recent</div>' : ''}
        ${recent.map(p => `<button class="file-row" data-open="${esc(p)}" title="${esc(p)}">${fileIcon()}<span>${esc(name(p))}<span class="meta">${esc(p.split(/[\\/]/).slice(-3, -1).join(' › '))}</span></span></button>`).join('')}
        ${!S.docs.length && !recent.length ? '<p class="muted">Files you open show up here. Not sure where to start? <button class="link inline" id="homeSample2">Load the sample data</button>.</p>' : ''}
      </div>
      <div class="home-card">
        <h3>What's new in ${esc(news.version || boot.version)}</h3>
        <ul class="news">${news.items.map(i => `<li>${i.title ? `<b>${esc(i.title)}</b> ` : ''}${esc(clip(i.text, 140))}</li>`).join('') || '<li class="muted">See CHANGELOG.md in the app folder.</li>'}</ul>
      </div>
      <div class="home-card">
        <h3>Private and local</h3>
        <p class="muted small">${homeIcon('lock')} Everything runs on this computer; nothing is uploaded. Press <kbd>Ctrl</kbd> <kbd>K</kbd> anytime to find any tool or action.</p>
        ${!eng.duckdb || !eng.fast_excel_read || !eng.fast_excel_write ? `<p class="muted small">${[!eng.duckdb ? 'SQL' : '', !eng.fast_excel_read || !eng.fast_excel_write ? 'faster Excel' : ''].filter(Boolean).join(' and ')} will be added the next time it starts with internet.</p>` : ''}
      </div>
    </section>
  </div>`;
  $('#homeFiles').onclick = () => setRail('files');
  $('#homeSample').onclick = loadSample;
  if ($('#homeSample2')) $('#homeSample2').onclick = loadSample;
  $('#homeUpload').onclick = () => $('#fileInput').click();
  $('#homePaste').onclick = pasteTable;
  $('#homeProject').onclick = openProjectDialog;
  $$('[data-tile]', el).forEach(b => b.onclick = () => runTile(b.dataset.tile));
  $$('[data-open]', el).forEach(b => b.onclick = () => openPath(b.dataset.open));
  $$('[data-doc]', el).forEach(b => b.onclick = () => activate(b.dataset.doc));
}

/* The public demo's home: the same command center, starting from the made-up sample data. */
function renderDemoHome() {
  const boot = S.boot;
  const el = $('#empty');
  el.classList.add('home');
  const tiles = HOME_TILES.filter(t => t.id !== 'combine');
  tiles.splice(1, 0, { id: 'explain', title: 'Explain a table', text: 'What every column holds, in plain words, and the values that look out of place.', needs: 1, run: () => explainTable() });
  const tile = t => homeTile(t).replace('Open a file first', 'Load a sample first').replace('Open a second table', 'Load a second table');
  el.innerHTML = `<div class="home-wrap">
    <section class="home-hero">
      <div>
        <div class="home-kicker">Data Workbench ${esc(boot.version)} <span class="eng ok" title="Only made-up sample data; uploads are off"><i></i>Live demo</span></div>
        <h1>Turn messy spreadsheets into insights: clean, connect, analyze and predict.</h1>
        <p>This is the real app, running on made-up sample data from eight industries. Pick a dataset, press <b>Clean everything</b>, then open <b>Insights</b> and <b>Predict</b>. Every change is previewed first and can be undone.</p>
        <div class="actions">
          <button class="btn accent" id="homeSample">${homeIcon('spark')} Try sample data</button>
          <a class="btn" href="${DEMO_REPO}" target="_blank" rel="noopener">Source code</a>
        </div>
        <div class="home-more">Uploads are turned off in this demo. The desktop app runs on your own computer and nothing is uploaded.</div>
      </div>
      <div class="home-preview" aria-hidden="true">
        <div class="hp-card"><b>Clean up</b><span class="was">smith, JANE</span><span class="now">Jane Smith</span><span class="was">l12345678</span><span class="now">L12345678</span></div>
        <div class="hp-card hp-chart"><b>Trends over time</b><svg viewBox="0 0 160 120" preserveAspectRatio="none">${[40, 48, 58, 72, 80].map((h, i) => `<rect x="${8 + i * 30}" y="${116 - h}" width="20" height="${h}" rx="3"/>`).join('')}<path class="fc" d="M18 66 L48 58 L78 48 L108 34 L138 26"/></svg><span class="muted">Forecasts what comes next</span></div>
        <div class="hp-card"><b>Predict</b><span class="meter"><i style="width:78%"></i></span><span class="muted">Who is at risk, why, and how far to trust it</span></div>
      </div>
    </section>

    <section class="home-grid">${tiles.map(tile).join('')}</section>

    <section class="home-cols">
      <div class="home-card">
        <h3>${S.docs.length ? 'Open now' : 'Start here'}</h3>
        ${S.docs.length ? S.docs.map(d => `<button class="file-row" data-doc="${d.id}">${fileIcon()}<span>${esc(d.label)}<span class="meta">${fmt(d.rows)} rows · ${d.columns.length} columns</span></span></button>`).join('')
          : '<p class="muted">Nothing is open yet. <button class="link inline" id="homeSample2">Load a sample dataset</button>: a hospital, an online store, loans, HR, SaaS and more.</p>'}
      </div>
      <div class="home-card">
        <h3>What to try</h3>
        <ul class="news">
          <li><b>Clean everything</b> works out what each column holds from its values and fixes it in one undoable step.</li>
          <li><b>Insights</b> writes a plain-English briefing: what changed, which groups stand out, what to do first.</li>
          <li><b>Predict</b> fits a logistic regression written from scratch in NumPy, with cross-validation and fairness checks.</li>
          <li><b>SQL</b> queries and joins every open table with DuckDB.</li>
        </ul>
      </div>
      <div class="home-card">
        <h3>About this demo</h3>
        <p class="muted small">${homeIcon('lock')} Only made-up sample data. Your workspace belongs to this browser, lives in memory, and is cleared after a while without use. Press <kbd>Ctrl</kbd> <kbd>K</kbd> anytime to find any tool or action.</p>
      </div>
    </section>
  </div>`;
  $('#homeSample').onclick = loadSample;
  if ($('#homeSample2')) $('#homeSample2').onclick = loadSample;
  $$('[data-tile]', el).forEach(b => b.onclick = () => runTile(b.dataset.tile));
  $$('[data-doc]', el).forEach(b => b.onclick = () => activate(b.dataset.doc));
}
