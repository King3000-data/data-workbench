/* Data Workbench: export a report (Excel with native charts, and/or PDF printed by Edge). */
'use strict';

const REPORT_CSS = `
.muted { color: #8a94a6; }
:root { --surface:#fff; --sunk:#EEF2F6; --ink:#1B2A3A; --ink-2:#4F6072; --ink-3:#7D8B9A; --line:#DCE3EA; --line-2:#C6D0DA;
  --s1:#257de0; --s2:#f47230; --s3:#00b894; --s4:#f2a600; --s5:#ee7fac; --s6:#008a17; --s7:#6a4ce2; --s8:#ec4647;
  --ui:"Segoe UI", system-ui, Arial, sans-serif; }
@page { size: Letter; margin: 14mm 13mm; }
* { box-sizing: border-box; }
body { font-family: var(--ui); color: var(--ink); font-size: 11pt; line-height: 1.4; margin: 0; background: #fff; }
header.cover { border-bottom: 2px solid #10243C; padding-bottom: 10px; margin-bottom: 18px; }
header.cover h1 { font-size: 20pt; margin: 0 0 6px; }
header.cover dl { display: grid; grid-template-columns: max-content 1fr; gap: 2px 14px; margin: 0; font-size: 10pt; color: var(--ink-2); }
header.cover dt { font-weight: 600; color: var(--ink); }
section { break-inside: avoid; page-break-inside: avoid; margin: 0 0 22px; }
section.allow-break { break-inside: auto; page-break-inside: auto; }
h2 { font-size: 14pt; margin: 0 0 4px; }
h3 { font-size: 11.5pt; margin: 14px 0 4px; }
.sub { color: var(--ink-2); font-size: 9.5pt; margin: 0 0 8px; }
.lead { font-size: 11.5pt; margin: 6px 0 10px; }
.kpis { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin: 8px 0; }
.kpi { border: 1px solid var(--line); border-radius: 6px; padding: 6px 8px; }
.kpi b { display: block; font-size: 15pt; } .kpi span { font-size: 8.5pt; color: var(--ink-2); }
table { border-collapse: collapse; width: 100%; font-size: 9pt; margin: 6px 0; font-variant-numeric: tabular-nums; }
th { text-align: left; background: #10243C; color: #fff; padding: 4px 6px; font-weight: 600; }
td { padding: 3px 6px; border-bottom: 1px solid var(--line); }
td.n, th.n { text-align: right; }
tr.fc td { font-style: italic; color: var(--ink-2); }
.drv { display: grid; grid-template-columns: 130px 120px 1fr; gap: 8px; align-items: center; margin: 3px 0; font-size: 9.5pt; }
.drv .bar { height: 9px; background: var(--sunk); border-radius: 5px; overflow: hidden; } .drv .bar i { display: block; height: 100%; background: var(--s1); }
.drv small { display: block; color: var(--ink-2); font-size: 8.5pt; }
ul { margin: 4px 0; padding-left: 18px; } li { margin: 2px 0; }
.warn li::marker { content: "⚠ "; }
.chart-svg { width: 100%; height: auto; display: block; stroke: none; fill: currentColor; font-family: var(--ui); overflow: visible; }
.chart-svg text { fill: var(--ink-2); font-size: 12px; }
.chart-svg .grid line { stroke: var(--line); stroke-width: 1; }
.chart-svg .axis { stroke: var(--line-2); }
.chart-svg .val { fill: var(--ink); font-size: 11.5px; }
.chart-svg .hit { fill: transparent; } .chart-svg .cross { display: none; }
.chart-svg .dot { stroke: var(--surface); stroke-width: 2; }
.chart-svg .fc-split { stroke: var(--line-2); stroke-dasharray: 2 3; } .chart-svg .fc-label { fill: var(--ink-3); font-size: 11.5px; }
.finding { border-left: 3px solid #1F3A5F; padding: 4px 10px; margin: 8px 0; } .finding p { margin: 3px 0; } .finding .mean { color: #555; }
.legend { display: flex; flex-wrap: wrap; gap: 4px 14px; font-size: 9.5pt; margin: 2px 0 6px; }
.legend span { display: inline-flex; align-items: center; gap: 6px; } .legend i { width: 9px; height: 9px; border-radius: 2px; display: inline-block; }
footer { color: var(--ink-3); font-size: 8.5pt; border-top: 1px solid var(--line); padding-top: 6px; margin-top: 10px; }
@media screen { body { max-width: 860px; margin: 24px auto; padding: 0 16px; } .printbar { position: sticky; top: 0; background: #fff; padding: 8px 0; border-bottom: 1px solid var(--line); margin-bottom: 12px; } }
@media print { .printbar { display: none; } }
`;

function reportCharts(useCurrent, useDash) {
  const list = [];
  if (useCurrent && A.spec && A.doc === S.active && A.view === 'chart') list.push(clone(A.spec));
  if (useDash) list.push(...charts().map(clone));
  return list;
}

async function openReport() {
  if (!S.meta) return;
  const d = await attempt(() => api('report_defaults', { doc: S.active }));
  if (!d) return;
  const current = S.mode === 'analyze' && A.spec && A.view === 'chart' && A.doc === S.active;
  const dash = charts().length;
  const pred = d.has_model && P.report && P.doc === S.active;
  const sep = d.folder.includes('\\') ? '\\' : '/';
  modal(`<header><h2>Export a report</h2><p>Charts, dashboard and prediction results in one file you can send. Uses the rows that pass the current filters.</p></header>
    <div class="body">
      <div class="field"><span class="label">Include</span>
        <label class="check"><input type="checkbox" id="rpCurrent" ${current ? 'checked' : 'disabled'}> The chart on screen${current ? '' : ' (open one in Analyze)'}</label>
        <label class="check"><input type="checkbox" id="rpDash" ${dash ? 'checked' : 'disabled'}> Dashboard (${plural(dash, 'pinned chart')})</label>
        <label class="check"><input type="checkbox" id="rpPred" ${pred ? 'checked' : 'disabled'}> Prediction results${pred ? ` (${esc(outcomeLabel(P.report.target, P.report.outcome, ((P.opts && P.opts.targets.find(x => x.name === P.report.target)) || {}).values || []))})` : ' (build a model in Predict first)'}</label>
        <label class="check"><input type="checkbox" id="rpBrief" checked> The Insights briefing: most important findings, groups to watch and trends (Excel: its own workbook, with what each column holds and unusual values)</label>
        <label class="check"><input type="checkbox" id="rpData"> The ${fmt(d.rows)} rows themselves, as a Data sheet (Excel only)</label>
      </div>
      <div class="field"><span class="label">Make</span>
        <label class="check"><input type="checkbox" id="rpXlsx" checked> Excel workbook with real Excel charts you can restyle</label>
        <label class="check"><input type="checkbox" id="rpPdf" ${d.browser ? 'checked' : 'disabled'}> PDF${d.browser ? '' : d.demo ? ' (use Print below to save a PDF)' : ' (needs Edge or Chrome; use Print below)'}</label>
      </div>
      ${d.demo ? `<div class="field"><label for="rpPath">File name</label><input type="text" id="rpPath" value="${esc(d.name)}"><div class="help">The report downloads to your computer. For a PDF, use Print below.</div></div>`
        : `<div class="field"><label for="rpPath">Save to (no extension; .xlsx and .pdf are added)</label><input type="text" id="rpPath" value="${esc(d.folder + sep + d.name)}"></div>`}
      <div class="field"><span class="label">Or</span><button class="btn small" id="rpPrint">Print or save as PDF yourself…</button></div>
    </div>
    <footer><button class="btn" data-close>Cancel</button><button class="btn primary" id="rpGo">Export</button></footer>`, m => {
    const pick = () => ({ charts: reportCharts($('#rpCurrent', m).checked, $('#rpDash', m).checked), prediction: $('#rpPred', m).checked, data: $('#rpData', m).checked, briefing: $('#rpBrief', m).checked });
    $('#rpPrint', m).onclick = async () => {
      const w = window.open('', '_blank');
      const html = await reportHtml(pick(), d, true);
      if (!html) { if (w) w.close(); return; }
      if (w) { w.document.open(); w.document.write(html); w.document.close(); setTimeout(() => w.print(), 400); }
    };
    $('#rpGo', m).onclick = async () => {
      const what = pick(), base = $('#rpPath', m).value.trim().replace(/\.(xlsx|pdf)$/i, '');
      if (!what.charts.length && !what.prediction && !what.data && !what.briefing) return toast('Choose at least one thing to include.', 'warn');
      if (!base) return toast('Enter where to save the report.', 'warn');
      const btn = $('#rpGo', m); btn.disabled = true; btn.innerHTML = '<span class="spin"></span> Making the report…';
      const saved = [];
      try {
        if ($('#rpXlsx', m).checked) {
          if (what.charts.length || what.prediction || what.data) {
            const r = await attempt(() => api('report_excel', { doc: S.active, path: base + '.xlsx', ...what }));
            if (r) saved.push(r);
          }
          if (what.briefing) {
            const r = await attempt(() => api('briefing_export', { doc: S.active, path: base + ' briefing.xlsx' }));
            if (r) saved.push(r);
          }
        }
        if ($('#rpPdf', m).checked && (what.charts.length || what.prediction || what.briefing)) {
          const html = await reportHtml(what, d, false);
          const r = html && await attempt(() => api('report_pdf', { html, path: base + '.pdf' }));
          if (r) saved.push(r);
        }
      } finally { btn.disabled = false; btn.textContent = 'Export'; }
      if (saved.length) {
        closeModal();
        const names = saved.map(r => r.path.split(/[\\/]/).pop()).join(' and ');
        if (d.demo) { saved.forEach((r, i) => setTimeout(() => download(r.download), i * 400)); toast(`Downloading ${names}`); }
        else toast(`Saved ${names}`, '', { label: 'Show in folder', run: () => api('reveal', { path: saved[0].path }) });
      }
    };
  });
}

/* A self-contained, printable page: inline SVG charts, light theme, no scripts. */
async function reportHtml(what, info, withPrintBar) {
  const parts = [];
  const host = document.createElement('div');
  host.style.cssText = 'position:fixed;left:-10000px;top:0;width:900px';
  document.body.appendChild(host);
  try {
    if (what.briefing) {
      // the briefing first: it is the summary a reader wants before any chart
      const b = await api('briefing', { doc: S.active }).catch(() => null);
      if (b) {
        const card = f => `<div class="finding"><b>${esc(f.title)}</b>${f.text ? `<p>${esc(f.text)}</p>` : ''}${f.meaning ? `<p class="mean">${esc(f.meaning)}</p>` : ''}</div>`;
        parts.push(`<section><h2>The most important things</h2>${b.top.map(card).join('') || '<p>Nothing stands out.</p>'}</section>`);
        const one = new Set(b.populations.map(p => p.metric.label)).size === 1;
        if (b.populations.length) parts.push(`<section><h2>Groups to watch</h2><table><tr><th>Group</th>${one ? '' : '<th>Measure</th>'}<th class="n">${one ? esc(b.populations[0].metric.label) : 'This group'}</th><th class="n">Overall</th><th>Lately</th></tr>
          ${b.populations.map(p => `<tr><td>${esc(p.label)}</td>${one ? '' : `<td>${esc(p.metric.label)}</td>`}<td class="n">${esc(p.value_text)}</td><td class="n">${esc(p.base_text)}</td><td>${({ worse: 'Getting worse', better: 'Improving' })[p.way] || 'Steady'}</td></tr>`).join('')}</table></section>`);
      }
    }
    for (const spec of what.charts) {
      let r;
      try { r = spec.forecast ? await api('forecast', { doc: S.active, spec, horizon: spec.horizon || 2 }) : await api('analyze', { doc: S.active, spec }); }
      catch (e) { try { r = await api('analyze', { doc: S.active, spec }); } catch (e2) { continue; } }
      const type = r.forecast ? 'line' : (spec.pinnedType || (r.kind === 'time' && r.groups.length > 2 ? 'line' : 'bar'));
      host.innerHTML = '';
      drawChart(host, { ...r, groups: r.groups.map(nice), forecast: r.forecast ? { ...r.forecast, labels: r.forecast.labels.map(nice) } : r.forecast }, { type, height: 300, width: 900 });
      const fc = r.forecast;
      const head = `<tr><th>${esc(spec.group ? (/ \(month\)$/.test(spec.group) ? 'Month' : spec.group) : 'Group')}</th>${r.series.map(s => `<th class="n">${esc(r.series.length > 1 ? s.name : r.label)}</th><th class="n">Rows</th>`).join('')}</tr>`;
      const u = r.unit || '', v = x => short(x, u);
      const rows = r.groups.map((g, i) => `<tr><td>${esc(nice(g))}</td>${r.series.map(s => `<td class="n">${s.values[i] === null && s.counts[i] && spec.measure === 'rate' ? '<span class="muted">not in yet</span>' : v(s.values[i])}</td><td class="n">${fmt(s.counts[i])}</td>`).join('')}</tr>`).join('')
        + (fc ? fc.labels.map((g, j) => `<tr class="fc"><td>${esc(nice(g))} (forecast)</td>${fc.series.map(f => `<td class="n">${v(f.values[j])}</td><td class="n">${v(f.lo[j])}–${v(f.hi[j])}</td>`).join('')}</tr>`).join('') : '');
      parts.push(`<section><h2>${esc(spec.title || titleFor(r))}</h2>
        <p class="sub">${fmt(r.rows)} ${esc(W().n)}${r.skipped_non_numbers ? ` · ${fmt(r.skipped_non_numbers)} cells weren't numbers and were left out` : ''}</p>
        ${fc ? `<p class="sub">${esc(fc.note)}</p>` : ''}
        ${host.innerHTML}
        <table>${head}${rows}</table></section>`);
    }
    if (what.prediction && P.report) {
      const r = P.report, tv = (P.opts && P.opts.targets.find(x => x.name === r.target)) || {};
      const what2 = esc(outcomeLabel(r.target, r.outcome, tv.values || []));
      const top = r.top.find(x => x.percent === r.flag_top) || r.top[1];
      const maxShare = Math.max(...r.drivers.map(x => x.share), 0.01);
      host.innerHTML = '';
      drawChart(host, {
        groups: r.calibration.map(c => String(c.group)),
        series: [{ name: 'Predicted', values: r.calibration.map(c => +(100 * c.predicted).toFixed(1)) }, { name: 'Actually happened', values: r.calibration.map(c => +(100 * c.actual).toFixed(1)) }],
        label: '% with the outcome',
      }, { type: 'bar', height: 240, width: 900 });
      parts.push(`<section><h2>Prediction: ${what2}</h2>
        <p class="lead"><b>${esc(r.grade)}.</b> ${esc(r.advice)} Reaching out to the top ${r.flag_top}% it ranks highest (${fmt(top.rows)} ${esc(W().n)}) reaches <b>${pctOf(top.caught)}</b> of everyone marked “${what2}”: ${top.lift.toFixed(1)}× better than random.</p>
        <div class="kpis"><div class="kpi"><b>${r.auc.toFixed(2)}</b><span>ranking quality (0.5 = guessing, 1 = perfect)</span></div><div class="kpi"><b>${pctOf(r.base_rate)}</b><span>overall: ${what2}</span></div><div class="kpi"><b>${pctOf(top.rate)}</b><span>of the top ${r.flag_top}% had it</span></div><div class="kpi"><b>${fmt(r.rows)}</b><span>${esc(W().n)} learned from</span></div></div>
        <p class="sub">Checked on ${esc(W().n)} it hadn't learned from, five times over with a different part held back each time.</p>
        <h3>What drives it (patterns, not causes)</h3>
        ${r.drivers.map(x => `<div class="drv"><b>${esc(x.column)}</b><div class="bar"><i style="width:${(100 * x.share / maxShare).toFixed(1)}%"></i></div><div>${esc(x.text)}<small>${esc(x.detail || '')}</small></div></div>`).join('')}</section>
        <section><h3>Can you trust the percentages?</h3><p class="sub">${esc(W().n[0].toUpperCase() + W().n.slice(1))} in 10 groups from lowest to highest predicted chance. When each pair of bars matches, the percentages can be taken at face value.</p>${host.innerHTML}</section>`);
      for (const f of r.fairness) {
        parts.push(`<section><h3>Fairness across ${esc(f.column)}</h3>
          ${f.notes.length ? `<ul class="warn">${f.notes.map(n => `<li>${esc(n)}</li>`).join('')}</ul>` : '<p class="sub">No large gaps between groups.</p>'}
          <table><tr><th>${esc(f.column)}</th><th class="n">${esc(W().n[0].toUpperCase() + W().n.slice(1))}</th><th class="n">Actually had it</th><th class="n">Average predicted</th><th class="n">Marked High</th><th class="n">Caught</th><th class="n">False alarms</th></tr>
          ${f.groups.map(g => `<tr><td>${esc(g.group)}</td><td class="n">${fmt(g.rows)}</td>${['actual', 'predicted', 'flagged', 'caught', 'false_alarm'].map(k => `<td class="n">${pctOf(g[k])}</td>`).join('')}</tr>`).join('')}</table></section>`);
      }
      parts.push(`<section><h3>Before you use it</h3><ul>${r.caveats.map(c => `<li>${esc(c)}</li>`).join('')}</ul></section>`);
    }
  } finally { host.remove(); }
  if (!parts.length) { toast('Nothing to put in the PDF: choose a chart, the dashboard or prediction results.', 'warn'); return null; }
  return `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>${esc(info.table)} report</title><style>${REPORT_CSS}</style></head><body>
    ${withPrintBar ? '<div class="printbar"><button onclick="print()">Print or save as PDF</button></div>' : ''}
    <header class="cover"><h1>${esc(info.table)} report</h1><dl>
      <dt>${esc(W().n[0].toUpperCase() + W().n.slice(1))} included</dt><dd>${fmt(info.rows)}</dd><dt>Filters</dt><dd>${esc((info.filters || []).join('; ') || 'none (all rows)')}</dd><dt>Created</dt><dd>${esc(info.created)}</dd></dl></header>
    ${parts.join('\n')}
    <footer>Made on this computer with Data Workbench.</footer></body></html>`;
}
