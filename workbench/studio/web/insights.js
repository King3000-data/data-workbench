/* Data Workbench: Insights view. A plain-language briefing for any table: what's changing, which
   groups to watch, what it means and what to do next. */
'use strict';

const I = { doc: null, data: null, open: new Set(), setup: false, busy: false };
const SEV = { watch: ['Needs attention', 'sev-watch'], action: ['Do this', 'sev-action'], good: ['Good news', 'sev-good'], info: ['Good to know', 'sev-info'] };
const STATUS = { high: ['Big gap', 'st-high'], watch: ['Watch', 'st-watch'], emerging: ['New problem', 'st-emerging'] };
const WAY = { worse: ['Getting worse', 'w-worse'], better: ['Improving', 'w-better'], steady: ['Steady', 'w-steady'], up: ['Rising', 'w-steady'], down: ['Falling', 'w-steady'] };
// the arrow shows which way the number moved; the word and colour say whether that is good
function way(x) { const [w, c] = WAY[x.way] || WAY.steady; return [`${x.way === 'steady' ? '→' : x.up || x.way === 'up' ? '↗' : '↘'} ${w}`, c]; }

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
// time labels for reading: 2025-10 -> Oct 2025, 2025-Q2 -> 2025 Q2, May-2021 -> May 2021
function nice(l) {
  const s = String(l); let m = s.match(/^((?:19|20)\d{2})-(\d{1,2})$/);
  if (m && +m[2] >= 1 && +m[2] <= 12) return `${MONTHS[+m[2] - 1]} ${m[1]}`;
  m = s.match(/^((?:19|20)\d{2})\s*-?\s*[Qq]([1-4])$/); if (m) return `${m[1]} Q${m[2]}`;
  m = s.match(/^([A-Za-z]{3,9})\.?[-/]((?:19|20)\d{2})$/); if (m) return `${m[1]} ${m[2]}`;
  return s;
}
function insRange(m, p) {
  if (!p || p.lo === null || p.hi === null) return '';
  const wide = m.kind === 'rate' ? p.hi - p.lo > 0.15 : p.hi - p.lo > 0.5 * Math.abs(p.value || 1);
  return wide ? 'hard to say' : `likely ${insFmt(m, p.lo)} to ${insFmt(m, p.hi)}`;
}
function insFmt(m, v, signed) {
  if (v === null || v === undefined) return '–';
  const sign = signed ? (v > 0 ? '+' : v < 0 ? '-' : '') : (v < 0 ? '-' : '');
  if (m.kind === 'rate') return sign + Math.abs(100 * v).toFixed(0) + (signed ? ' pts' : '%');
  if (m.kind === 'count') return sign + Math.round(Math.abs(v)).toLocaleString();
  const a = Math.abs(v), body = a >= 100 ? Math.round(a).toLocaleString() : a >= 10 ? a.toFixed(1) : a.toFixed(2);
  if (m.unit === 'percent' || m.unit === 'share') return sign + (m.unit === 'share' ? 100 * a : a).toFixed(1) + (signed ? ' pts' : '%');
  if (m.unit === 'money') return sign + '$' + (a >= 1000 ? Math.round(a).toLocaleString() : a.toFixed(2));
  return sign + body;
}

function spark(values, projection, m, w = 140, h = 34) {
  const pts = values.map((v, i) => [i, v]).filter(p => p[1] !== null && p[1] !== undefined);
  if (pts.length < 2) return '<span class="muted">–</span>';
  const all = pts.map(p => p[1]).concat(projection ? [projection.value] : []);
  const lo = Math.min(...all), hi = Math.max(...all), span = hi - lo || 1, n = values.length + (projection ? 1 : 0);
  const x = i => 3 + (i / Math.max(1, n - 1)) * (w - 6), y = v => h - 4 - ((v - lo) / span) * (h - 8);
  const line = pts.map(p => `${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join(' ');
  const last = pts[pts.length - 1];
  const proj = projection ? `<polyline class="sp-proj" points="${x(last[0]).toFixed(1)},${y(last[1]).toFixed(1)} ${x(values.length).toFixed(1)},${y(projection.value).toFixed(1)}"/><circle class="sp-pdot" cx="${x(values.length).toFixed(1)}" cy="${y(projection.value).toFixed(1)}" r="2.6"/>` : '';
  return `<svg class="spark" viewBox="0 0 ${w} ${h}" style="width:${w}px;height:${h}px" aria-hidden="true"><polyline class="sp-line" points="${line}"/>${proj}<circle class="sp-dot" cx="${x(last[0]).toFixed(1)}" cy="${y(last[1]).toFixed(1)}" r="2.6"/></svg>`;
}

async function renderBriefing(reload, extra = {}) {
  const host = $('#insights');
  if (!S.meta) { host.innerHTML = '<div class="empty"><div><h1>Open a table to get a briefing</h1></div></div>'; return; }
  if (reload || !I.data || I.doc !== S.active) {
    if (I.doc !== S.active) I.open = new Set();
    busy(host, 'Reading the table and writing your briefing');
    const r = await attempt(() => api('briefing', { doc: S.active, ...extra }));
    if (!r) return failCard(host, 'The briefing', () => renderBriefing(true, extra));
    I.data = r; I.doc = S.active;
  }
  const r = I.data, s = r.setup, noun = s.noun;
  const span = r.trends.length && r.trends[0].labels.length ? `${esc(nice(r.trends[0].labels[0]))} to ${esc(nice(r.trends[0].labels[r.trends[0].labels.length - 1]))}` : '';
  const rates = r.metrics.filter(m => m.kind === 'rate').map(m => m.label);
  const found = [rates.length ? `<b>${rates.map(esc).join(', ')}</b>` : '',
    s.measures.length ? `averages of <b>${s.measures.map(esc).join(', ')}</b>` : '', s.time ? `by <b>${esc(s.time)}</b>` : '',
    s.groups.length ? `across <b>${s.groups.map(esc).join(', ')}</b>` : ''].filter(Boolean).join(' · ');
  host.innerHTML = `
    <div class="ins-head">
      <div>
        <h2>Briefing: ${esc(S.meta.label)}</h2>
        <p class="sub">${fmt(r.rows)} ${esc(noun)}${span ? ' · ' + span : ''}${r.filtered ? ' · <b>only the rows that pass the current filters</b> <button class="link inline" id="insClear">use all rows</button>' : ''}</p>
      </div>
      <div class="ins-actions">
        <button class="btn" id="insSetupBtn">${I.setup ? 'Hide settings' : 'Change what it looks at'}</button>
        <button class="btn" id="insExport">Export to Excel</button>
        <button class="btn" id="insRefresh" title="Re-read the table and rewrite the briefing">Rebuild</button>
      </div>
    </div>
    <p class="ins-found">Looking at ${found || 'this table'}${r.custom ? ' <span class="muted">(your choice)</span>' : ''}</p>
    ${I.setup ? setupPanel(s) : ''}

    <section class="ins-section">
      <h3>The most important things</h3>
      <div class="ins-cards">${r.top.length ? r.top.map((f, i) => findingCard(f, 'top' + i)).join('') : `<div class="chart-card muted">Nothing stands out. ${s.time ? '' : 'Tip: a column with dates, months, quarters or terms lets it follow trends.'}${s.outcomes.length ? '' : ' Tip: an outcome column (like Churned, Returned or Readmitted: Yes/No) lets it find groups at risk.'}</div>`}</div>
    </section>

    <section class="ins-section">
      <h3>Groups to watch <span class="muted small">clearly worse than everyone else, or slipping. Click a row for details.</span></h3>
      ${r.populations.length ? `<div class="chart-card flush"><table class="ins-pops">
        ${(() => { const one = new Set(r.populations.map(p => p.metric.label)).size === 1; I.oneMeasure = one;
          return `<tr><th></th><th>Group</th>${one ? '' : '<th>Measure</th>'}<th class="r">${one ? esc(_capFirst(r.populations[0].metric.label)) : 'This group'}</th><th class="r">Overall</th><th>Lately</th><th>Over time</th></tr>`; })()}
        ${r.populations.map((p, i) => popRow(p, i)).join('')}
      </table></div>` : `<div class="chart-card muted">No group stands out clearly${s.outcomes.length || s.measures.length ? '' : ': press Change what it looks at and pick what to watch'}.</div>`}
    </section>

    <section class="ins-section">
      <h3>Trends</h3>
      <div class="ins-trends">${r.trends.map((t, i) => trendCard(t, i)).join('')}</div>
    </section>

    <div class="ins-two">
      <section class="ins-section">
        <h3>What to do next</h3>
        <ol class="ins-todo">${r.todo.map(t => `<li>${esc(t)}</li>`).join('')}</ol>
      </section>
      <section class="ins-section">
        <h3>Reading this page</h3>
        <dl class="ins-glossary">${r.glossary.map(g => `<dt>${esc(g.term)}</dt><dd>${esc(g.text)}</dd>`).join('')}</dl>
      </section>
    </div>`;
  bindInsights(host);
}

function setupPanel(s) {
  const chip = (attr, name, on, label) => `<label class="pick ${on ? 'on' : ''}"><input type="checkbox" data-${attr}="${esc(name)}" ${on ? 'checked' : ''}>${esc(label || name)}</label>`;
  return `<div class="chart-card ins-setup">
    <div class="ins-row"><span class="lbl">Time</span><select id="insTime"><option value="">(none)</option>${s.time_options.map(t => `<option ${t === s.time ? 'selected' : ''}>${esc(t)}</option>`).join('')}</select>
      <span class="muted small">Dates, months, quarters or terms to follow over time.</span></div>
    <div class="ins-row"><span class="lbl">Outcomes</span><div class="chips-pick">${s.outcome_options.map(o => {
      const cur = s.outcomes.find(x => x.column === o.column);
      return `<span class="pick ${cur ? 'on' : ''}"><input type="checkbox" data-out="${esc(o.column)}" ${cur ? 'checked' : ''}>${esc(o.column)}, watching for
        <select data-outval="${esc(o.column)}">${o.values.map(v => `<option ${(cur ? cur.value : o.default) === v ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select></span>`;
    }).join('') || '<span class="muted">No column with 2–6 values.</span>'}</div><span class="muted small">The value you pick is treated as the one to watch (the risk).</span></div>
    <div class="ins-row"><span class="lbl">Measures</span><div class="chips-pick">${s.measure_options.map(m => chip('meas', m, s.measures.includes(m))).join('') || '<span class="muted">No number columns.</span>'}</div></div>
    <div class="ins-row"><span class="lbl">Groups</span><div class="chips-pick">${s.group_options.map(g => chip('grp', g, s.groups.includes(g))).join('') || '<span class="muted">No group columns.</span>'}</div></div>
    <div class="build-row"><button class="btn primary" id="insApply">Rewrite the briefing</button><button class="btn" id="insReset">Back to automatic</button></div>
  </div>`;
}

function actionsFor(f) {
  const out = [];
  if (f.filters) out.push(`<button class="btn small" data-show='${esc(JSON.stringify(f.filters))}'>Show these ${esc(I.data.setup.noun)}</button>`);
  if (f.filters && f.metric && f.metric.startsWith('rate:')) out.push(`<button class="btn small" data-rank="${esc(f.metric)}">Who's most at risk?</button>`);
  if (f.kind === 'score') out.push(`<button class="btn small primary" data-predict="${esc(f.target)}" data-value="${esc(f.value)}">Open Predict</button>`);
  if (f.kind === 'trend' && f.metric) out.push(`<button class="btn small" data-trend="${esc(f.metric)}">See the chart</button>`);
  return out.join('');
}

function findingCard(f, key) {
  const [lab, cls] = SEV[f.severity] || SEV.info;
  return `<div class="ins-card ${cls}">
    <div class="ins-tag">${lab}</div>
    <h4>${esc(f.title)}</h4>
    ${f.text ? `<p>${esc(f.text)}</p>` : ''}
    ${f.meaning ? `<p class="mean">${esc(f.meaning)}</p>` : ''}
    ${f.steps && f.steps.length ? `<div class="todo"><b>What to do:</b><ul>${f.steps.map(x => `<li>${esc(x)}</li>`).join('')}</ul></div>` : ''}
    <div class="ins-btns">${actionsFor(f)}</div>
    ${f.kind === 'trend' ? `<div class="chart-host" id="ch-${key}" hidden></div>` : ''}
  </div>`;
}

function _capFirst(t) { return t ? t[0].toUpperCase() + t.slice(1) : t; }

function popRow(p, i) {
  const [st, sc] = STATUS[p.status] || STATUS.watch, [wl, wc] = way(p), m = p.metric, open = I.open.has(i);
  return `<tr class="pop ${open ? 'open' : ''}" data-pop="${i}">
      <td><span class="st ${sc}">${st}</span></td>
      <td><b>${esc(p.label)}</b><div class="muted small">${fmt(p.n)} ${esc(I.data.setup.noun)}</div></td>
      ${I.oneMeasure ? '' : `<td>${esc(m.label)}</td>`}
      <td class="r"><b>${esc(p.value_text)}</b>${p.ratio && m.kind === 'rate' && p.base < 0.5 ? `<div class="muted small">${p.ratio.toFixed(1)}×</div>` : ''}</td>
      <td class="r">${esc(p.base_text)}</td>
      <td><span class="way ${wc}">${wl}</span></td>
      <td class="sp">${spark(p.series, null, m)}</td>
    </tr>
    <tr class="pop-detail" ${open ? '' : 'hidden'}><td colspan="${I.oneMeasure ? 6 : 7}">
      <div class="pop-grid"><div>
        ${p.text ? `<p>${esc(p.text)}</p>` : ''}
        ${p.meaning ? `<p class="mean">${esc(p.meaning)}</p>` : ''}
        ${p.steps && p.steps.length ? `<div class="todo"><b>What to do:</b><ul>${p.steps.map(x => `<li>${esc(x)}</li>`).join('')}</ul></div>` : ''}
        <div class="ins-btns">${actionsFor({ filters: p.filters, metric: p.metric_id })}</div>
      </div><div class="chart-host" id="pc-${i}"></div></div>
    </td></tr>`;
}

function trendCard(t, i) {
  const m = t.metric, tr = t.trend, [wl, wc] = way(t);
  return `<button class="ins-trend" data-trendcard="${i}">
    <span class="tl">${esc(m.label)}</span>
    <span class="tv">${tr ? esc(insFmt(m, tr.last)) : esc(t.base_text)}</span>
    <span class="tsub">${tr ? (() => {
      // Fall against Spring isn't a change (Fall is always bigger): compare with the same term a year earlier when there is one
      const pv = tr.yoy != null ? tr.yoy : tr.prev, pl = tr.yoy != null ? tr.yoy_label : tr.prev_label;
      return `${esc(nice(tr.last_label))} · ${pv !== null ? (insFmt(m, tr.last - pv, true).replace(/^[+-]/, '') === insFmt(m, 0, true) ? 'same as ' : esc(insFmt(m, tr.last - pv, true)) + ' vs ') + esc(nice(pl)) : ''}`;
    })() : 'overall'}</span>
    ${tr ? `<span class="way ${wc}">${wl}</span>` : ''}
    ${spark(t.values, tr && tr.projection, m, 200, 40)}
    ${tr && tr.projection && insRange(m, tr.projection) !== 'hard to say' ? `<span class="tsub">Best guess for ${esc(nice(tr.projection.label))}: <b>${esc(insFmt(m, tr.projection.value))}</b> (${esc(insRange(m, tr.projection))})</span>` : ''}
  </button>`;
}

function insChart(host, labels, seriesList, m, projection) {
  const scale = v => v === null || v === undefined ? null : (m.kind === 'rate' ? +(100 * v).toFixed(1) : +(+v).toFixed(3));
  host.hidden = false;
  const data = { groups: labels.map(nice), series: seriesList.map(s => ({ name: s.name, values: s.values.map(scale), counts: s.counts || [] })), label: m.label };
  if (projection) {
    data.forecast = { labels: [nice(projection.label)], series: [{ name: seriesList[0].name, values: [scale(projection.value)], lo: [scale(projection.lo)], hi: [scale(projection.hi)] }] };
    data.series.forEach(s => { while (s.values.length && (s.values[s.values.length - 1] === null)) { s.values.pop(); } });
    const keep = Math.max(...data.series.map(s => s.values.length));
    data.groups = data.groups.slice(0, keep);
    data.series.forEach(s => { while (s.values.length < keep) s.values.push(null); });
  }
  const unit = m.kind === 'rate' || m.unit === 'percent' ? 'percent' : m.unit === 'money' ? 'money' : '';
  if (m.unit === 'share') data.series.forEach(s => { s.values = s.values.map(v => v === null ? null : +(100 * v).toFixed(2)); });
  drawChart(host, data, { type: 'line', height: 230, unit: m.unit === 'share' ? 'percent' : unit });
}

function bindInsights(host) {
  const r = I.data;
  $('#insSetupBtn').onclick = () => { I.setup = !I.setup; renderBriefing(false); };
  $('#insRefresh').onclick = () => renderBriefing(true);
  if ($('#insClear')) $('#insClear').onclick = async () => { await api('view', { doc: S.active, filters: {}, query: '' }); await reloadMeta(); renderBriefing(true); };
  $('#insExport').onclick = async () => {
    if (isDemo()) {
      const x = await attempt(() => api('briefing_export', { doc: S.active, path: S.meta.label + ' briefing.xlsx' }));
      if (x) { download(x.download); toast('Downloading ' + x.path); }
      return;
    }
    const dir = (S.meta.path || '').replace(/[^\\/]*$/, '') || ((S.files && S.files.folder) ? S.files.folder.replace(/[\\/]?$/, '/') : '');
    const p = prompt('Save the briefing as (.xlsx):', dir + S.meta.label.replace(/[\\/:*?"<>|]/g, '_') + ' briefing.xlsx');
    if (!p) return;
    const x = await attempt(() => api('briefing_export', { doc: S.active, path: p.trim().replace(/^"|"$/g, '') }));
    if (x) toast('Saved the briefing to ' + x.path, '', { label: 'Show in folder', run: () => api('reveal', { path: x.path }) });
  };
  if (I.setup) {
    $('#insApply').onclick = () => {
      const s = r.setup;
      const setup = {
        time: $('#insTime').value,
        outcomes: $$('[data-out]', host).filter(c => c.checked).map(c => ({ column: c.dataset.out, value: $(`[data-outval="${CSS.escape(c.dataset.out)}"]`, host).value })),
        measures: $$('[data-meas]', host).filter(c => c.checked).map(c => c.dataset.meas),
        groups: $$('[data-grp]', host).filter(c => c.checked).map(c => c.dataset.grp),
      };
      if (!setup.time) setup.time = null;
      renderBriefing(true, { setup });
    };
    $('#insReset').onclick = () => renderBriefing(true, { reset: true });
    $$('.ins-setup .pick input[type=checkbox]', host).forEach(c => c.onchange = () => c.closest('.pick').classList.toggle('on', c.checked));
  }
  $$('[data-show]', host).forEach(b => b.onclick = async e => {
    e.stopPropagation();
    const filters = {};
    Object.entries(JSON.parse(b.dataset.show)).forEach(([c, v]) => { filters[c] = { mode: 'values', values: [v] }; });
    await attempt(() => api('view', { doc: S.active, filters }));
    await reloadMeta();
    setMode('table');
    toast('Showing just this group. Clear the filter above the table to see everyone again.', '');
  });
  $$('[data-rank]', host).forEach(b => b.onclick = async e => {
    e.stopPropagation();
    const m = r.metrics.find(x => x.id === b.dataset.rank);
    const pop = JSON.parse((b.parentElement.querySelector('[data-show]') || {}).dataset.show || '{}');
    const filters = {};
    Object.entries(pop).forEach(([c, v]) => { filters[c] = { mode: 'values', values: [v] }; });
    await attempt(() => api('view', { doc: S.active, filters }));
    await reloadMeta();
    await setMode('predict');
    renderPredict(true, { target: m.column, outcome: m.value });
  });
  $$('[data-predict]', host).forEach(b => b.onclick = async () => { await setMode('predict'); renderPredict(true, { target: b.dataset.predict, outcome: b.dataset.value }); });
  $$('[data-trend]', host).forEach(b => b.onclick = () => {
    const card = b.closest('.ins-card'), box = $('.chart-host', card), t = r.trends.find(x => x.metric.id === b.dataset.trend);
    if (!box.hidden) { box.hidden = true; return; }
    insChart(box, t.labels, [{ name: 'Everyone', values: t.values, counts: t.counts }], t.metric, t.trend && t.trend.projection);
  });
  $$('[data-trendcard]', host).forEach(b => b.onclick = () => {
    const t = r.trends[+b.dataset.trendcard];
    let box = $('#trendChart');
    if (!box) { box = document.createElement('div'); box.id = 'trendChart'; box.className = 'chart-card'; $('.ins-trends', host).after(box); }
    box.innerHTML = `<h3>${esc(t.metric.label)} by ${esc(r.setup.time || 'period')}</h3>${t.trend && t.trend.projection ? '<div class="sub">The dashed part is the best guess for next, with its likely range.</div>' : ''}<div class="chart-host"></div>`;
    insChart($('.chart-host', box), t.labels, [{ name: 'Everyone', values: t.values, counts: t.counts }], t.metric, t.trend && t.trend.projection);
    box.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  });
  $$('tr.pop', host).forEach(tr => tr.onclick = () => {
    const i = +tr.dataset.pop, det = tr.nextElementSibling, p = r.populations[i];
    const show = det.hidden;
    det.hidden = !show; tr.classList.toggle('open', show);
    show ? I.open.add(i) : I.open.delete(i);
    if (show) {
      const everyone = r.trends.find(t => t.metric.id === p.metric_id);
      insChart($('#pc-' + i, det), p.labels, [{ name: p.label, values: p.series, counts: p.counts }, ...(everyone ? [{ name: 'Everyone', values: everyone.values, counts: everyone.counts }] : [])], p.metric, p.projection);
    }
  });
  I.open.forEach(i => { const tr = $(`tr.pop[data-pop="${i}"]`, host); if (tr) { I.open.delete(i); tr.click(); } });
}
