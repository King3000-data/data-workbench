/* Data Workbench: SQL view. Query every open table with DuckDB; results can open as a new table. */
'use strict';

const Q = { info: null, sql: {}, typed: true, result: null, error: '', busy: false, doc: null };
const SQL_HISTORY = 'dw.sql.history';

function sqlHistory() { try { return JSON.parse(localStorage.getItem(SQL_HISTORY) || '[]'); } catch { return []; } }
function rememberSql(q) {
  try { localStorage.setItem(SQL_HISTORY, JSON.stringify([q, ...sqlHistory().filter(x => x !== q)].slice(0, 15))); } catch { /* storage unavailable */ }
}
const sqlName = n => /^[A-Za-z_][A-Za-z0-9_]*$/.test(n) ? n : '"' + String(n).replace(/"/g, '""') + '"';

async function renderSql(reload) {
  const host = $('#sql');
  if (!S.meta && !S.docs.length) { host.innerHTML = '<div class="empty"><div><h1>Open a table to query it with SQL</h1></div></div>'; return; }
  if (reload || !Q.info || Q.doc !== S.active) {
    if (!Q.info || Q.doc !== S.active) busy(host, 'Getting the tables ready');
    const info = await attempt(() => api('sql_info', { doc: S.active, typed: Q.typed }));
    if (!info) return failCard(host, 'SQL', () => renderSql(true));
    Q.info = info; Q.doc = S.active;
  }
  const info = Q.info;
  if (!info.available) {
    host.innerHTML = `<div class="chart-card"><h3>SQL needs DuckDB</h3>
      <p class="sub">DuckDB is a small, free query engine that runs on this computer. Data Workbench installs it by itself the next time it starts while you're online.
      To add it now, close Data Workbench and run <code>py -m pip install duckdb</code> in the app folder's environment, then start it again.</p></div>`;
    return;
  }
  const key = S.active || '_';
  if (Q.sql[key] === undefined) Q.sql[key] = (info.examples[0] || {}).sql || 'SELECT * FROM this LIMIT 100';
  const hist = sqlHistory();
  host.innerHTML = `
    <div class="sql-layout">
      <div class="sql-main">
        <div class="builder sql-bar">
          <button class="btn primary" id="sqRun" title="Run (Ctrl+Enter)">Run</button>
          <button class="btn" id="sqOpen" title="Run on every row and open the result as a new table you can clean, chart, save and refresh">Open as table</button>
          <select id="sqExample" aria-label="Examples"><option value="">Examples…</option>${info.examples.map((e, i) => `<option value="${i}">${esc(e.title)}</option>`).join('')}</select>
          ${hist.length ? `<select id="sqHistory" aria-label="Recent queries"><option value="">Recent…</option>${hist.map((h, i) => `<option value="${i}">${esc(clip(h.replace(/\s+/g, ' '), 70))}</option>`).join('')}</select>` : ''}
          <label class="toggle sql-typed" title="Columns holding only plain numbers (GPA 3.5, Credits 12) become numbers, so AVG and > work. IDs, phones and codes always stay text so leading zeros are kept."><input type="checkbox" id="sqTyped" ${Q.typed ? 'checked' : ''}><span>Numbers as numbers</span></label>
        </div>
        <textarea id="sqText" class="sql-editor" spellcheck="false" aria-label="SQL query">${esc(Q.sql[key])}</textarea>
        <div class="sql-hint muted">Read-only: your tables are never changed. <b>this</b> is the current table; blanks are NULL; <b>num(col)</b> reads text like $1,200 or 85% as a number; <b>ORDER BY term_sort(Term)</b> puts terms in time order. ${isDemo() ? 'Runs' : 'Runs on this computer'} with DuckDB ${esc(info.version || '')}.</div>
        <div id="sqResult"></div>
      </div>
      <aside class="sql-side chart-card">
        <h3>Tables</h3>
        <div class="sub">Click a name to insert it.</div>
        ${info.tables.map(t => `<details class="sql-table" ${t.this ? 'open' : ''}>
          <summary><button class="link" data-ins="${esc(t.this ? 'this' : t.name)}" title="${esc(t.label)}">${esc(t.this ? 'this' : t.name)}</button>
            <span class="muted">${t.this ? esc(t.name) + ' · ' : ''}${fmt(t.rows)} rows</span></summary>
          <ul>${t.columns.map(c => `<li><button class="link" data-ins="${esc(sqlName(c.name))}">${esc(c.name)}</button><span class="tag">${c.type === 'number' ? '123' : 'abc'}</span></li>`).join('')}</ul>
        </details>`).join('')}
      </aside>
    </div>`;
  const ta = $('#sqText');
  ta.oninput = () => { Q.sql[key] = ta.value; };
  ta.onkeydown = e => {
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); runSql(); }
    if (e.key === 'Tab') { e.preventDefault(); insertSql('  '); }
  };
  $('#sqRun').onclick = runSql;
  $('#sqOpen').onclick = openSql;
  $('#sqTyped').onchange = e => { Q.typed = e.target.checked; Q.result = null; renderSql(true); };
  $('#sqExample').onchange = e => { if (e.target.value === '') return; ta.value = Q.sql[key] = info.examples[+e.target.value].sql; runSql(); };
  if ($('#sqHistory')) $('#sqHistory').onchange = e => { if (e.target.value === '') return; ta.value = Q.sql[key] = hist[+e.target.value]; runSql(); };
  $$('[data-ins]', host).forEach(b => b.onclick = e => { e.preventDefault(); insertSql(b.dataset.ins); });
  renderSqlResult();
}

function insertSql(textToAdd) {
  const ta = $('#sqText');
  const a = ta.selectionStart, b = ta.selectionEnd;
  ta.setRangeText(textToAdd, a, b, 'end');
  ta.focus();
  Q.sql[S.active || '_'] = ta.value;
}

async function runSql() {
  if (Q.busy) return;
  const query = $('#sqText').value;
  Q.busy = true; Q.error = '';
  const btn = $('#sqRun');
  btn.disabled = true; btn.innerHTML = '<span class="spin"></span> Running…';
  try {
    Q.result = await api('sql_run', { doc: S.active, sql: query, typed: Q.typed });
    rememberSql(query.trim());
  } catch (err) { Q.result = null; Q.error = err.message; }
  Q.busy = false;
  if ($('#sqRun')) { $('#sqRun').disabled = false; $('#sqRun').textContent = 'Run'; }
  renderSqlResult();
}

async function openSql() {
  const query = $('#sqText').value;
  const label = prompt('Name for the new table', 'Query result');
  if (label === null) return;
  const btn = $('#sqOpen');
  btn.disabled = true; btn.innerHTML = '<span class="spin"></span> Building…';
  try {
    const x = await api('sql_open', { doc: S.active, sql: query, typed: Q.typed, label: label.trim() || 'Query result' });
    rememberSql(query.trim());
    await refreshDocs();
    toast(`Opened ${plural(x.rows, 'row')} as a new table. Refresh re-runs the query.`, '', { label: 'Show', run: async () => { await activate(x.opened[0]); setMode('table'); } });
    Q.info = null;
  } catch (err) { Q.error = err.message; Q.result = null; renderSqlResult(); }
  if ($('#sqOpen')) { $('#sqOpen').disabled = false; $('#sqOpen').textContent = 'Open as table'; }
}

function renderSqlResult() {
  const box = $('#sqResult');
  if (!box) return;
  if (Q.error) { box.innerHTML = `<div class="chart-card sql-error"><h3>The query didn't run</h3><pre>${esc(Q.error)}</pre></div>`; return; }
  const r = Q.result;
  if (!r) { box.innerHTML = '<p class="muted sql-empty">Press <kbd>Ctrl</kbd> + <kbd>Enter</kbd> to run.</p>'; return; }
  const num = new Set(r.numeric);
  const more = r.total > r.rows.length;
  box.innerHTML = `<div class="chart-card sql-out">
    <div class="sub">${plural(r.total, 'row')}${more ? `, showing the first ${fmt(r.rows.length)}` : ''} · ${plural(r.columns.length, 'column')} · ${fmt(r.ms)} ms${more ? ' · <b>Open as table</b> to get every row' : ''}</div>
    ${r.columns.length ? `<div class="sql-scroll"><table class="list-table sql-grid"><tr><th class="n">#</th>${r.columns.map((c, i) => `<th class="${num.has(c) ? 'r' : ''}" title="${esc(r.types[i] || '')}">${esc(c)}</th>`).join('')}</tr>
    ${r.rows.map((row, i) => `<tr><td class="n">${i + 1}</td>${row.map((v, j) => `<td class="${num.has(r.columns[j]) ? 'r' : ''}${v === '' ? ' blank' : ''}" title="${esc(v)}">${esc(clip(v, 80))}</td>`).join('')}</tr>`).join('')}</table></div>` : '<p class="muted">No columns.</p>'}
  </div>`;
}
