/* Data Workbench: Analyze view. Hand-drawn SVG charts (no external libraries, works offline). */
'use strict';

const SERIES = n => `var(--s${(n % 8) + 1})`;
const A = { spec: null, options: null, result: null, dist: null, view: 'chart', type: 'auto', busy: false };

function niceTicks(min, max, count = 5) {
  if (min === max) { max = min + 1; }
  const span = max - min, step0 = span / count, mag = 10 ** Math.floor(Math.log10(step0));
  const step = [1, 2, 2.5, 5, 10].map(m => m * mag).find(s => span / s <= count + 1) || mag * 10;
  const lo = Math.floor(min / step) * step, hi = Math.ceil(max / step) * step, out = [];
  for (let v = lo; v <= hi + step / 2; v += step) out.push(+v.toFixed(10));
  return out;
}
/* numbers in the unit of what's shown: $1,250 for amounts, 18% for rates (A.unit is set per chart) */
function short(v, unit = A.unit) {
  if (v === null || v === undefined) return '–';
  if (unit === 'money') return (v < 0 ? '-$' : '$') + (Math.abs(v) < 1000 && !Number.isInteger(v) ? Math.abs(v).toFixed(2) : plain(Math.abs(v)));
  if (unit === 'percent') return (Number.isInteger(v) ? v : v.toFixed(1)) + '%';  // 21.0% and 22.6% side by side, axis 20%
  return plain(v);
}
function plain(v) {
  if (v === null || v === undefined) return '–';
  const a = Math.abs(v);
  if (a >= 1e6) return (v / 1e6).toFixed(1).replace(/\.0$/, '') + 'M';
  if (a >= 1e4) return (v / 1e3).toFixed(1).replace(/\.0$/, '') + 'K';
  if (Number.isInteger(v)) return v.toLocaleString();
  return (+v.toFixed(a < 10 ? 2 : 1)).toLocaleString();
}

/* tooltip */
function tip(html, ev) {
  let t = document.querySelector('.chart-tip');
  if (!html) { if (t) t.remove(); return; }
  if (!t) { t = document.createElement('div'); t.className = 'chart-tip'; document.body.appendChild(t); }
  t.innerHTML = html;
  const r = t.getBoundingClientRect();
  t.style.left = Math.min(ev.clientX + 14, innerWidth - r.width - 8) + 'px';
  t.style.top = Math.min(ev.clientY + 14, innerHeight - r.height - 8) + 'px';
}

/* data: {groups, series:[{name, values, counts}], label}; opts: {type:'bar'|'line', height, onPick(group, series)} */
function drawChart(host, data, opts = {}) {
  const unit = opts.unit ?? data.unit ?? '', sh = v => short(v, unit);  // each chart keeps its own unit ($, %)
  const W = opts.width || Math.max(320, host.clientWidth || 640), H = opts.height || 300;
  const fc = data.forecast, nHist = data.groups.length;
  const groups = fc ? [...data.groups, ...fc.labels] : data.groups;
  const series = data.series;
  const all = series.flatMap(s => s.values).concat(fc ? fc.series.flatMap(f => [...f.values, ...f.lo, ...f.hi]) : []).filter(v => v !== null && v !== undefined);
  const type = fc ? 'line' : (opts.type || 'bar');
  const minV = Math.min(0, ...all), maxV = Math.max(...all, 0);
  const ticks = niceTicks(type === 'line' && minV >= 0 && all.length ? Math.min(...all) * 0.9 : minV, maxV || 1);
  const y0 = ticks[0], y1 = ticks[ticks.length - 1];
  const longest = Math.max(...groups.map(g => String(g).length), 1);
  const rotate = type === 'bar' && groups.length * Math.min(longest, 16) * 7 > W - 60;
  const pad = { l: 48, r: type === 'line' && series.length <= 4 && series.length > 1 ? 110 : 16, t: 14, b: rotate ? 70 : 30 };
  const iw = W - pad.l - pad.r, ih = H - pad.t - pad.b;
  const y = v => pad.t + ih - ((v - y0) / (y1 - y0)) * ih;
  let svg = `<svg class="chart-svg" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="${esc(data.label)}">`;
  svg += '<g class="grid">' + ticks.map(t => `<line x1="${pad.l}" x2="${W - pad.r}" y1="${y(t)}" y2="${y(t)}"/>`).join('') + '</g>';
  svg += ticks.map(t => `<text x="${pad.l - 8}" y="${y(t) + 4}" text-anchor="end">${sh(t)}</text>`).join('');
  svg += `<line class="axis" x1="${pad.l}" x2="${W - pad.r}" y1="${y(Math.max(y0, 0))}" y2="${y(Math.max(y0, 0))}"/>`;
  const band = iw / Math.max(groups.length, 1);
  const every = Math.max(1, Math.ceil((rotate ? 16 : Math.min(longest, 14) * 7 + 10) / band));
  const label = (g, i) => {
    if (!rotate && i % every) return '';
    const x = pad.l + band * i + band / 2, txt = esc(clip(g, rotate ? 18 : Math.max(4, Math.floor(band * every / 7))));
    return rotate ? `<text x="${x}" y="${pad.t + ih + 12}" text-anchor="end" transform="rotate(-35 ${x} ${pad.t + ih + 12})">${txt}</text>`
      : `<text x="${x}" y="${pad.t + ih + 18}" text-anchor="middle">${txt}</text>`;
  };
  svg += groups.map(label).join('');
  if (type === 'bar') {
    const inner = Math.min(band * 0.78, 56 * series.length), bw = Math.max(3, (inner - 2 * (series.length - 1)) / series.length);
    const showVals = groups.length * series.length <= 24;
    groups.forEach((g, i) => {
      const start = pad.l + band * i + (band - (bw * series.length + 2 * (series.length - 1))) / 2;
      series.forEach((s, k) => {
        const v = s.values[i];
        if (v === null || v === undefined) return;
        const x = start + k * (bw + 2), top = y(Math.max(v, 0)), base = y(Math.max(y0, 0)), h = Math.max(1, Math.abs(y(v) - base));
        const r = Math.min(4, bw / 2, h);
        const yTop = v >= 0 ? top : base;
        const path = v >= 0
          ? `M${x},${base} V${yTop + r} Q${x},${yTop} ${x + r},${yTop} H${x + bw - r} Q${x + bw},${yTop} ${x + bw},${yTop + r} V${base} Z`
          : `M${x},${base} V${base + h - r} Q${x},${base + h} ${x + r},${base + h} H${x + bw - r} Q${x + bw},${base + h} ${x + bw},${base + h - r} V${base} Z`;
        svg += `<path class="bar" d="${path}" fill="${SERIES(k)}" data-g="${i}" data-s="${k}"/>`;
        if (showVals) svg += `<text class="val" x="${x + bw / 2}" y="${(v >= 0 ? yTop : base + h) + (v >= 0 ? -5 : 13)}" text-anchor="middle">${sh(v)}</text>`;
      });
      svg += `<rect class="hit" x="${pad.l + band * i}" y="${pad.t}" width="${band}" height="${ih}" data-g="${i}"/>`;
    });
  } else {
    const x = i => pad.l + band * i + band / 2;
    series.forEach((s, k) => {
      let d = '', pen = false;
      s.values.forEach((v, i) => { if (v === null || v === undefined) { pen = false; return; } d += (pen ? 'L' : 'M') + x(i) + ',' + y(v); pen = true; });
      svg += `<path d="${d}" fill="none" stroke="${SERIES(k)}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>`;
      s.values.forEach((v, i) => { if (v !== null && v !== undefined) svg += `<circle class="dot" cx="${x(i)}" cy="${y(v)}" r="4.5" fill="${SERIES(k)}"/>`; });
      if (series.length > 1 && series.length <= 4) {
        let last = s.values.map((v, i) => [v, i]).filter(p => p[0] !== null && p[0] !== undefined).pop();
        if (fc && fc.series[k]) { const fv = fc.series[k].values, j = fv.length - 1; if (fv[j] !== null) last = [fv[j], nHist + j]; }
        if (last) svg += `<text x="${x(last[1]) + 10}" y="${y(last[0]) + 4}" style="fill:var(--ink)">${esc(clip(s.name, 14))}</text>`;
      } else if (series.length === 1 && groups.length <= 12) {
        s.values.forEach((v, i) => { if (v !== null && v !== undefined) svg += `<text class="val" x="${x(i)}" y="${y(v) - 10}" text-anchor="middle">${sh(v)}</text>`; });
      }
    });
    if (fc) {
      const xs = x(nHist - 0.5);
      svg += `<line class="fc-split" x1="${xs}" x2="${xs}" y1="${pad.t}" y2="${pad.t + ih}"/><text x="${xs + 6}" y="${pad.t + 10}" class="fc-label">Forecast</text>`;
      fc.series.forEach((f, k) => {
        const s = series[k], li = s.values.map((v, i) => [v, i]).filter(p => p[0] !== null && p[0] !== undefined).pop();
        if (!li) return;
        const pts = [[li[1], li[0], li[0], li[0]], ...f.values.map((v, j) => [nHist + j, v, f.lo[j], f.hi[j]])].filter(p => p[1] !== null);
        const up = pts.map(p => `${x(p[0])},${y(p[3])}`), down = pts.slice().reverse().map(p => `${x(p[0])},${y(p[2])}`);
        svg += `<polygon points="${up.concat(down).join(' ')}" fill="${SERIES(k)}" opacity=".14"/>`;
        svg += `<path d="M${pts.map(p => `${x(p[0])},${y(p[1])}`).join('L')}" fill="none" stroke="${SERIES(k)}" stroke-width="2" stroke-dasharray="5 4"/>`;
        pts.slice(1).forEach(p => { svg += `<circle cx="${x(p[0])}" cy="${y(p[1])}" r="4.5" fill="var(--surface)" stroke="${SERIES(k)}" stroke-width="2"/>`; });
        if (series.length === 1) pts.slice(1).forEach(p => { svg += `<text class="val" x="${x(p[0])}" y="${y(p[3]) - 8}" text-anchor="middle">${sh(p[1])}</text>`; });
      });
    }
    svg += `<line class="cross" x1="0" x2="0" y1="${pad.t}" y2="${pad.t + ih}" visibility="hidden"/>`;
    groups.forEach((g, i) => { svg += `<rect class="hit" x="${pad.l + band * i}" y="${pad.t}" width="${band}" height="${ih}" data-g="${i}"/>`; });
  }
  svg += '</svg>';
  const legend = series.length > 1 ? `<div class="legend">${series.map((s, k) => `<span><i style="background:${SERIES(k)}"></i>${esc(s.name)}</span>`).join('')}</div>` : '';
  host.innerHTML = legend + svg;
  const el = host.querySelector('svg');
  const cross = el.querySelector('.cross');
  const tipFor = i => i >= nHist && fc ? `<b>${esc(groups[i])} (forecast)</b>` + fc.series.map((f, k) => `<div><span><i style="background:${SERIES(k)}"></i>${esc(series.length > 1 ? f.name : data.label)}</span><span>${sh(f.values[i - nHist])} <span class="muted">(likely ${sh(f.lo[i - nHist])}–${sh(f.hi[i - nHist])})</span></span></div>`).join('') : `<b>${esc(groups[i])}</b>` + series.map((s, k) => `<div><span><i style="background:${SERIES(k)}"></i>${esc(series.length > 1 ? s.name : data.label)}</span><span>${sh(s.values[i])}${s.counts ? ` <span class="muted">(${fmt(s.counts[i])} rows)</span>` : ''}</span></div>`).join('');
  el.querySelectorAll('.hit').forEach(h => {
    const i = +h.dataset.g;
    h.addEventListener('mousemove', ev => {
      tip(tipFor(i), ev);
      if (cross) { const cx = pad.l + band * i + band / 2; cross.setAttribute('x1', cx); cross.setAttribute('x2', cx); cross.setAttribute('visibility', 'visible'); }
      el.querySelectorAll(`.bar[data-g="${i}"]`).forEach(b => b.classList.add('hi'));
    });
    h.addEventListener('mouseleave', () => { tip(null); if (cross) cross.setAttribute('visibility', 'hidden'); el.querySelectorAll('.bar.hi').forEach(b => b.classList.remove('hi')); });
    if (opts.onPick && i < nHist) h.addEventListener('click', () => { tip(null); opts.onPick(groups[i]); });
  });
}

function drawHistogram(host, dist, opts = {}) {
  const groups = dist.edges.slice(0, -1).map((e, i) => `${short(e)}–${short(dist.edges[i + 1])}`);
  drawChart(host, { groups, series: [{ name: dist.column, values: dist.all.counts }], label: 'Rows' }, { type: 'bar', height: opts.height || 260, unit: '' });
}

/* ------------------------------------------------------------------ view */
async function setMode(mode) {
  S.mode = mode;
  $$('[data-mode]').forEach(b => b.classList.toggle('on', b.dataset.mode === mode));
  const on = document.querySelector('[data-mode].on');
  if (on && typeof phone === 'function' && phone()) on.scrollIntoView({ block: 'nearest', inline: 'center' });
  $('#gridWrap').hidden = mode !== 'table';
  $('#analyze').hidden = mode !== 'analyze';
  $('#predict').hidden = mode !== 'predict';
  $('#sql').hidden = mode !== 'sql';
  $('#insights').hidden = mode !== 'insights';
  if (typeof syncInspectorSpace === 'function') syncInspectorSpace();
  if (typeof guideDone === 'function' && (mode === 'insights' || mode === 'sql')) guideDone(mode);
  tip(null);
  if (mode === 'analyze') await renderAnalyze(true);
  else if (mode === 'predict') await renderPredict(true);
  else if (mode === 'sql') await renderSql(true);
  else if (mode === 'insights') await renderBriefing(I.doc !== S.active);
  else paintRows();
}

function defaultSpec(o) {
  // start with what matters most: the outcome rate over time (readmissions by month), else the main number
  const d = o.default || {}, time = d.time || (o.groups.find(g => g.time) || o.groups[0] || {}).name || '';
  if (d.outcome) return { measure: 'rate', value: d.outcome.column, equals: d.outcome.value, group: time, split: '' };
  const num = d.measure || o.numeric.find(c => /gpa/i.test(c)) || o.numeric[0];
  return { measure: num ? 'mean' : 'count', value: num || '', group: time, split: '' };
}

async function renderAnalyze(reload) {
  tip(null);
  const gen = A.gen = (A.gen || 0) + 1;
  const host = $('#analyze');
  if (!S.meta) { host.innerHTML = '<div class="empty"><div><h1>Open a table to analyze it</h1></div></div>'; return; }
  if (reload || !A.options || A.doc !== S.active) {
    if (!A.options || A.doc !== S.active) busy(host, 'Reading the table');
    const opts = await attempt(() => api('analyze_options', { doc: S.active }));
    if (gen !== A.gen) return;
    if (!opts) return failCard(host, 'Analyze', () => renderAnalyze(true));
    A.options = opts;
    if (A.doc !== S.active || !A.spec) { A.spec = defaultSpec(A.options); A.view = 'chart'; A.type = 'auto'; }
    A.doc = S.active;
  }
  const o = A.options, sp = A.spec;
  const outs = o.outcomes || [];
  const measures = [...(outs.length ? [['rate', 'rate (%) of']] : []), ['count', 'number of rows'], ['share', 'share of rows (%)'], ['distinct', 'number of different'], ['mean', 'average'], ['median', 'median'], ['sum', 'total'], ['min', 'lowest'], ['max', 'highest']];
  const needsValue = !['count', 'share'].includes(sp.measure);
  const valueCols = sp.measure === 'distinct' ? o.columns : sp.measure === 'rate' ? outs.map(x => x.column) : o.numeric;
  const outNow = outs.find(x => x.column === sp.value);
  const groupOpts = (v, none) => `${none ? `<option value="">${none}</option>` : ''}${o.groups.map(g => `<option value="${esc(g.name)}" ${g.name === v ? 'selected' : ''}>${esc(g.name)}</option>`).join('')}`;
  host.innerHTML = `
    <div class="builder">
      ${A.view === 'chart' ? `Show <select id="anMeasure">${measures.map(([k, l]) => `<option value="${k}" ${k === sp.measure ? 'selected' : ''}>${l}</option>`).join('')}</select>
      ${needsValue ? `${sp.measure === 'rate' ? '' : 'of '}<select id="anValue">${valueCols.map(c => `<option ${c === sp.value ? 'selected' : ''}>${esc(c)}</option>`).join('') || '<option value="">no number columns</option>'}</select>` : ''}
      ${sp.measure === 'rate' && outNow ? `counting <select id="anEquals">${outNow.values.map(v => `<option value="${esc(v)}" ${v === sp.equals ? 'selected' : ''}>${esc(outcomeLabel(outNow.column, v, outNow.values))}</option>`).join('')}</select>` : ''}
      by <select id="anGroup">${groupOpts(sp.group, 'everything together')}</select>
      split by <select id="anSplit">${groupOpts(sp.split, 'nothing')}</select>`
      : `Distribution of <select id="anDist">${o.numeric.map(c => `<option ${c === A.distCol ? 'selected' : ''}>${esc(c)}</option>`).join('') || '<option value="">no number columns</option>'}</select>
      for each <select id="anDistGroup">${groupOpts(A.distGroup, 'all rows together')}</select>`}
      <div class="seg">${A.view === 'chart' ? `<button data-type="auto" class="${A.type === 'auto' ? 'on' : ''}">Auto</button><button data-type="bar" class="${A.type === 'bar' ? 'on' : ''}">Bars</button><button data-type="line" class="${A.type === 'line' ? 'on' : ''}">Lines</button>` : ''}
        <button data-view="chart" class="${A.view === 'chart' ? 'on' : ''}">Compare</button><button data-view="dist" class="${A.view === 'dist' ? 'on' : ''}">Distribution</button></div>
    </div>
    <div id="anMain"><div class="chart-card"><span class="spin"></span></div></div>
    <div id="anDash"></div>`;
  const set = (k, v) => { sp[k] = v; renderAnalyze(false); };
  const colsFor = m => m === 'distinct' ? o.columns : m === 'rate' ? outs.map(x => x.column) : o.numeric;
  const fixRate = () => { const x = outs.find(q => q.column === sp.value); if (sp.measure === 'rate' && x && !x.values.includes(sp.equals)) sp.equals = x.default; };
  if ($('#anMeasure')) $('#anMeasure').onchange = e => { sp.measure = e.target.value; if (!['count', 'share'].includes(sp.measure) && !colsFor(sp.measure).includes(sp.value)) sp.value = colsFor(sp.measure)[0] || ''; fixRate(); renderAnalyze(false); };
  if ($('#anValue')) $('#anValue').onchange = e => { sp.value = e.target.value; fixRate(); renderAnalyze(false); };
  if ($('#anEquals')) $('#anEquals').onchange = e => set('equals', e.target.value);
  if ($('#anGroup')) $('#anGroup').onchange = e => { const g = o.groups.find(x => x.name === e.target.value); if (!g || !g.time) delete sp.forecast; set('group', e.target.value); };
  if ($('#anSplit')) $('#anSplit').onchange = e => set('split', e.target.value);
  if ($('#anDist')) $('#anDist').onchange = e => { A.distCol = e.target.value; renderAnalyze(false); };
  if ($('#anDistGroup')) $('#anDistGroup').onchange = e => { A.distGroup = e.target.value; renderAnalyze(false); };
  $$('[data-type]', host).forEach(b => b.onclick = () => { A.type = b.dataset.type; renderAnalyze(false); });
  $$('[data-view]', host).forEach(b => b.onclick = () => { A.view = b.dataset.view; if (!A.distCol) A.distCol = o.numeric[0]; renderAnalyze(false); });
  if (A.view === 'chart') await renderSummary($('#anMain', host), sp, true, gen);
  else await renderDistribution($('#anMain', host), gen);
  if (gen === A.gen) renderDashboard(gen);
}

function chartType(result, spec) {
  if (A.type !== 'auto' && !spec.pinnedType) return A.type;
  if (spec.pinnedType) return spec.pinnedType;
  return result.kind === 'time' && result.groups.length > 2 ? 'line' : 'bar';
}
/* 'Order Date (month)' reads as 'month (Order Date)': '% returned by month (Order Date)' */
function groupWord(g) { return /\s\(month\)$/.test(g || '') ? `month (${g.replace(/\s\(month\)$/, '')})` : g; }
function titleFor(r) {
  const sp = r.spec;
  return `${r.label}${sp.group ? ` by ${groupWord(sp.group)}` : ''}${sp.split ? `, split by ${groupWord(sp.split)}` : ''}`;
}

async function renderSummary(box, spec, main, gen) {
  let r;
  let fcError = '';
  try {
    if (spec.forecast) {
      try { r = await api('forecast', { doc: S.active, spec, horizon: spec.horizon || 2 }); }
      catch (e) { fcError = e.message; r = await api('analyze', { doc: S.active, spec }); }
    } else r = await api('analyze', { doc: S.active, spec });
    if (gen && gen !== A.gen) return null;
    A.unit = r.unit || '';
  }
  catch (e) { box.innerHTML = `<div class="chart-card"><div class="preview"><div class="error">${esc(e.message)}</div></div></div>`; return null; }
  const type = r.forecast ? 'line' : main ? chartType(r, spec) : (spec.pinnedType || (r.kind === 'time' && r.groups.length > 2 ? 'line' : 'bar'));
  const fc = r.forecast;
  const errs = fc ? fc.series.map(f => f.typical_error_pct).filter(v => v !== null) : [];
  const fcNote = fc ? `<p class="fc-note">${esc(fc.note)}${errs.length ? ` Tested on past ${W().p}s it was typically off by about ${Math.max(...errs)}%.` : ` Too few past ${W().p}s to test it, so treat it as a rough guide.`}</p>` : fcError ? `<p class="fc-note">${esc(fcError)}</p>` : '';
  const filters = Object.keys(S.meta.filters || {}).length || S.meta.query;
  const changes = (r.change || []).flatMap(c => {
    const last = c.steps.filter(Boolean).pop();
    if (!last) return [];
    const flat = !last.diff || plain(Math.abs(last.diff)) === '0' || (last.pct !== null && Math.abs(last.pct) < 0.5);
    const pts = spec.measure === 'rate' || spec.measure === 'share';  // a change in a percentage is in points, not a % of a %
    const amount = (pts ? plain(Math.abs(last.diff)) : short(Math.abs(last.diff))) + (pts ? ' pts' : '');
    const word = flat ? 'about the same' : last.diff > 0 ? 'up ' + amount : 'down ' + amount;
    return [`<span>${r.series.length > 1 ? `<b>${esc(c.name)}</b> ` : ''}${word}${!flat && !pts && last.pct !== null ? ` (${last.pct > 0 ? '+' : ''}${last.pct}%)` : ''} from ${esc(nice(last.from))} to ${esc(nice(last.to))}</span>`];
  });
  const head = `<tr><th>${esc(spec.group ? (/ \(month\)$/.test(spec.group) ? 'Month' : spec.group) : 'Group')}</th>${r.series.map(s => `<th>${esc(r.series.length > 1 ? s.name : r.label)}</th><th>Rows</th>`).join('')}</tr>`;
  const body = r.groups.map((g, i) => `<tr class="click" data-g="${i}"><td>${esc(nice(g))}</td>${r.series.map(s => `<td>${s.values[i] === null && s.counts[i] && spec.measure === 'rate' ? '<span class="muted">not in yet</span>' : short(s.values[i], r.unit || '')}</td><td class="muted">${fmt(s.counts[i])}</td>`).join('')}</tr>`).join('')
    + (fc ? fc.labels.map((g, j) => `<tr class="fc-row"><td>${esc(nice(g))} <span class="muted">forecast</span></td>${fc.series.map(f => `<td>${short(f.values[j])}</td><td class="muted">${short(f.lo[j])}–${short(f.hi[j])}</td>`).join('')}</tr>`).join('') : '');
  box.innerHTML = `<div class="chart-card">
      <div class="tools">${main ? `<button class="btn small" id="anPin">Pin to dashboard</button><button class="btn small" id="anTable">Open as table</button><button class="btn small" id="anPng">Download image</button><button class="btn small" id="anReport">Export report…</button>` : `<button class="icon-btn" data-unpin aria-label="Remove from dashboard" title="Remove from dashboard"><svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6 6 18"/></svg></button>`}</div>
      <h3>${esc(spec.title || titleFor(r))}</h3>
      <div class="sub">${fmt(r.rows)} rows${filters ? ' · filtered (click a chip above to change)' : ''}${r.skipped_non_numbers ? ` · ${fmt(r.skipped_non_numbers)} cells weren't numbers and were left out` : ''}${main ? ' · click a bar or point to filter the table to it' : ''}</div>
      ${main && changes.length ? `<div class="changes">${changes.join('')}</div>` : ''}
      ${main ? fcNote : ''}
      <div class="chart-host"></div>
      ${main ? `<details class="table-view" open><summary>Numbers</summary><table class="summary-table">${head}${body}</table></details>` : `<details class="table-view"><summary>Numbers</summary><table class="summary-table">${head}${body}</table></details>`}
    </div>`;
  const pick = g => { if (!spec.group) return; if (/ \(month\)$/.test(spec.group) && !cols().includes(spec.group)) return toast('Months made from a date can\'t filter the table. Use the date column\'s filter instead.', ''); pickFilter(spec.group, g); };
  // months read as Oct 2025 on the chart; clicks still use the real labels
  const shown = { ...r, groups: r.groups.map(nice), forecast: r.forecast ? { ...r.forecast, labels: r.forecast.labels.map(nice) } : r.forecast };
  drawChart(box.querySelector('.chart-host'), shown, { type, height: main ? 320 : 220, onPick: g => pick(r.groups[shown.groups.indexOf(g)] ?? g) });
  $$('tr[data-g]', box).forEach(tr => tr.onclick = () => pick(r.groups[+tr.dataset.g]));
  if (main) {
    if (r.kind === 'time' && r.groups.length >= 3 || spec.forecast) {
      const b = document.createElement('button');
      b.className = 'btn small' + (spec.forecast ? ' on' : ''); b.id = 'anFc';
      b.textContent = spec.forecast ? 'Hide forecast' : `Forecast next 2 ${W().p}s`;
      b.onclick = () => { spec.forecast = !spec.forecast; renderAnalyze(false); };
      $('.tools', box).prepend(b);
    }
    $('#anPin', box).onclick = () => pinChart({ ...spec, pinnedType: type });
    $('#anTable', box).onclick = async () => { const x = await attempt(() => api('analyze_table', { doc: S.active, spec })); if (x) { await refreshDocs(); toast('Opened the numbers as a new table. Save it like any table.', '', { label: 'Show', run: () => { setMode('table'); activate(x.opened[0]); } }); } };
    $('#anPng', box).onclick = () => downloadPng(box.querySelector('svg'), titleFor(r));
    $('#anReport', box).onclick = openReport;
  }
  return r;
}

async function renderDistribution(box, gen) {
  if (!A.distCol) { box.innerHTML = '<div class="chart-card"><p class="hint">This table has no number columns to show a distribution for.</p></div>'; return; }
  let d;
  try { d = await api('distribution', { doc: S.active, column: A.distCol, group: A.distGroup || '' }); if (gen && gen !== A.gen) return; A.unit = d.unit || ''; }
  catch (e) { box.innerHTML = `<div class="chart-card"><div class="preview"><div class="error">${esc(e.message)}</div></div></div>`; return; }
  const st = d.all.stats;
  const kpi = (v, l) => `<div class="kpi"><b>${short(v)}</b><span>${l}</span></div>`;
  box.innerHTML = `<div class="chart-card"><div class="tools"><button class="btn small" id="anPng">Download image</button></div>
    <h3>How ${esc(d.column)} is spread</h3><div class="sub">${fmt(st.n)} numbers${d.groups.length ? ' · lines show the % of each group in each range, so groups of different sizes compare fairly' : ''}${d.non_numbers ? ` · ${fmt(d.non_numbers)} cells weren't numbers` : ''}</div>
    <div class="stats-row">${kpi(st.mean, 'average')}${kpi(st.median, 'median')}${kpi(st.q1, 'lower quarter')}${kpi(st.q3, 'upper quarter')}${kpi(st.min, 'lowest')}${kpi(st.max, 'highest')}${kpi(st.std, 'spread (std. dev.)')}</div>
    <div class="chart-host"></div>
    ${d.groups.length ? `<table class="summary-table"><tr><th>${esc(A.distGroup)}</th><th>Numbers</th><th>Average</th><th>Median</th><th>Lower quarter</th><th>Upper quarter</th><th>Lowest</th><th>Highest</th></tr>${d.groups.map(g => `<tr class="click" data-name="${esc(g.name)}"><td>${esc(g.name)}</td><td>${fmt(g.stats.n)}</td><td>${short(g.stats.mean)}</td><td>${short(g.stats.median)}</td><td>${short(g.stats.q1)}</td><td>${short(g.stats.q3)}</td><td>${short(g.stats.min)}</td><td>${short(g.stats.max)}</td></tr>`).join('')}</table>` : ''}
  </div>`;
  if (d.groups.length) {
    // Groups differ in size, so compare the share of each group in every range, not raw counts.
    const labels = d.edges.slice(0, -1).map((e, i) => `${short(e)}–${short(d.edges[i + 1])}`);
    const series = d.groups.map(g => { const n = g.counts.reduce((a, b) => a + b, 0) || 1; return { name: g.name, values: g.counts.map(c => +(100 * c / n).toFixed(1)), counts: g.counts }; });
    drawChart(box.querySelector('.chart-host'), { groups: labels, series, label: '% of group' }, { type: 'line', height: 280, unit: 'percent' });
  } else drawHistogram(box.querySelector('.chart-host'), d, { height: 280 });
  $$('tr[data-name]', box).forEach(tr => tr.onclick = () => pickFilter(A.distGroup, tr.dataset.name));
  $('#anPng', box).onclick = () => downloadPng(box.querySelector('svg'), 'Distribution of ' + d.column);
}

async function pickFilter(column, value) {
  await setFilter(column, { mode: 'values', values: [value === '(blank)' ? '' : value] });
  toast(`Showing only ${column}: ${value}. Every chart and the table follow this filter.`, '', { label: 'Clear', run: () => setFilter(column, null) });
}

function charts() { return (S.meta && S.meta.charts) || []; }
async function saveCharts(list) {
  const r = await attempt(() => api('charts_save', { doc: S.active, charts: list }));
  if (r) S.meta.charts = r.charts;
}
async function pinChart(spec) {
  await saveCharts([...charts(), clone(spec)]);
  toast('Pinned to this table\'s dashboard. Saved with your project.');
  renderDashboard();
}
async function renderDashboard(gen) {
  gen = gen || A.gen;
  const host = $('#anDash');
  if (!host) return;
  const list = charts();
  if (!list.length) { host.innerHTML = ''; return; }
  host.innerHTML = `<div class="dash-title"><h2>Dashboard</h2><span class="muted">${plural(list.length, 'chart')} · all follow the table's filters; click a bar to filter everything</span><button class="btn small" id="dashReport">Export report…</button></div><div class="dash">${list.map((_, i) => `<div data-card="${i}"><div class="chart-card"><span class="spin"></span></div></div>`).join('')}</div>`;
  $('#dashReport', host).onclick = openReport;
  for (let i = 0; i < list.length; i++) {
    const box = host.querySelector(`[data-card="${i}"]`);
    await renderSummary(box, list[i], false, gen);
    if (gen !== A.gen) return;
    const x = box.querySelector('[data-unpin]');
    if (x) x.onclick = async () => { await saveCharts(charts().filter((_, k) => k !== i)); renderDashboard(); };
  }
}

function downloadPng(svg, name) {
  if (!svg) return;
  const clone2 = svg.cloneNode(true);
  const css = getComputedStyle(document.documentElement);
  const inline = clone2.outerHTML.replace(/var\(--([a-z0-9-]+)\)/g, (_, v) => css.getPropertyValue('--' + v).trim() || '#888');
  const w = svg.viewBox.baseVal.width, h = svg.viewBox.baseVal.height, scale = 2;
  const img = new Image();
  const styled = inline.replace('<svg ', `<svg xmlns="http://www.w3.org/2000/svg" style="font-family:Segoe UI,Arial,sans-serif;font-size:12px" `)
    .replace(/class="grid"/, `stroke="${css.getPropertyValue('--line').trim()}"`)
    .replace(/<text /g, `<text fill="${css.getPropertyValue('--ink-2').trim()}" `);
  img.onload = () => {
    const c = document.createElement('canvas'); c.width = w * scale; c.height = h * scale;
    const ctx = c.getContext('2d'); ctx.fillStyle = css.getPropertyValue('--surface').trim() || '#fff'; ctx.fillRect(0, 0, c.width, c.height);
    ctx.scale(scale, scale); ctx.drawImage(img, 0, 0);
    const a = document.createElement('a'); a.href = c.toDataURL('image/png'); a.download = name.replace(/[\\/:*?"<>|]/g, '_') + '.png'; a.click();
  };
  img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(styled);
}
