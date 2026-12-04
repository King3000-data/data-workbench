/* Data Workbench: Predict view. A guided flow: 1 choose the outcome, 2 choose what it learns from,
   3 see how good it is and why, 4 score the rows that don't have an answer yet. */
'use strict';

const P = { doc: null, opts: null, report: null, busy: false, dirty: false, kind: 'outcome', next: null, nextDoc: null };

function kindSwitch() {
  if (P.opts && P.opts.next_ok === false && P.kind !== 'next') return '';  // no repeat visitors: nothing to forecast per person
  return `<div class="pd-kind" role="tablist">
    <button class="${P.kind === 'outcome' ? 'on' : ''}" data-kind="outcome"><b>Who is at risk</b><small>For example: who will churn, default, be readmitted or not come back</small></button>
    <button class="${P.kind === 'next' ? 'on' : ''}" data-kind="next"><b>Next ${W().p}'s number</b><small>Each ${W().one}'s value (spend, score, GPA…) next ${W().p}</small></button>
  </div>`;
}
function bindKind(host) {
  $$('[data-kind]', host).forEach(b => b.onclick = () => { P.kind = b.dataset.kind; renderPredict(true); });
}
// Readmitted = Y -> 'Readmitted'; Retained = No -> 'Not retained'; Status = Denied -> 'Status: Denied'
const YESNO = /^(y|n|yes|no|true|false|t|f|0|1)$/i;
function valueChoice(target, v, values) {
  // 'Readmitted within 30 days (Y, 932 rows)' for yes/no columns; 'Denied (1,106 rows)' otherwise
  const binary = (values || []).every(x => YESNO.test(String(x.value ?? x)));
  return binary ? `${outcomeLabel(target, v.value, values)} (${v.value}, ${fmt(v.rows)} rows)` : `${v.value} (${fmt(v.rows)} rows)`;
}

function outcomeLabel(target, value, values) {
  const binary = (values || []).every(v => YESNO.test(String(v.value ?? v)));
  const low = String(target).split(' ').map(w => (w.length > 1 && w === w.toUpperCase()) || /\d/.test(w) ? w : w.toLowerCase()).join(' ');
  if (binary && /^(y|yes|true|t|1)$/i.test(value)) return target;
  if (binary && /^(n|no|false|f|0)$/i.test(value)) return 'Not ' + low;
  return `${target}: ${value}`;
}
const pctOf = (v, d = 0) => v === null || v === undefined ? '–' : (100 * v).toFixed(d) + '%';
const AUTO_OUT = /ID or name|ID number|which file|term or date|date or period|a date|date of birth|too many different|always the same|mostly blank|says the same/;

function stepHead(n, title, state, sub) {
  return `<div class="step-head ${state}"><span class="step-n">${state === 'done' ? '✓' : n}</span><div><h3>${title}</h3>${sub ? `<div class="sub">${sub}</div>` : ''}</div></div>`;
}

async function renderPredict(reload, extra = {}) {
  const host = $('#predict');
  if (!S.meta) { host.innerHTML = '<div class="empty"><div><h1>Open a table to predict from it</h1></div></div>'; return; }
  if (extra.target) P.kind = 'outcome';
  if (P.kindDoc !== S.active) { P.kind = 'outcome'; P.kindDoc = S.active; }  // a different table starts on "Who is at risk"
  if (P.kind === 'next') return renderNext(reload);
  if (reload || !P.opts || P.doc !== S.active) {
    const fresh = P.doc !== S.active;
    busy(host, 'Reading the table');
    const o = await attempt(() => api('predict_options', { doc: S.active, with_report: true, ...extra }));
    if (!o) return failCard(host, 'Predict', () => renderPredict(true, extra));
    P.opts = o; P.doc = S.active;
    if (fresh || extra.target || extra.outcome) { P.report = o.report; P.dirty = false; }
  }
  const o = P.opts;
  if (!o.targets.length) {
    host.innerHTML = kindSwitch() + `<div class="chart-card"><h3>Nothing to predict yet</h3><p class="sub">Predictions need a column with the outcome you care about, holding 2 to 6 different values (for example Churned, Returned, Readmitted or Retained: Yes / No). Add one, or open a table that has it. No data handy? Try the sample data from Home.</p></div>`;
    bindKind(host);
    return;
  }
  const t = o.targets.find(x => x.name === o.target);
  const known = t.values.reduce((a, v) => a + v.rows, 0);
  const label = outcomeLabel(o.target, o.outcome, t.values);
  const usable = o.features.filter(f => !AUTO_OUT.test(f.reason || '') && !f.leak);
  const auto = o.features.filter(f => !usable.includes(f));
  const groups = o.features.filter(f => f.kind === 'category' && !f.leak && !AUTO_OUT.test(f.reason || ''));
  const used = o.features.filter(f => f.use).length;
  const r = P.report;
  host.innerHTML = kindSwitch() + `
    <div class="pd-intro">
      <h2>Who is at risk: ${esc(label)}</h2>
      <p>It learns the warning signs from past ${W().n} whose outcome is known, then ranks the rest by risk and says why. Use it to decide who to contact first.</p>
      <ol class="pd-steps">${['Pick what to predict', 'Pick what it looks at', 'Can you trust it?', 'Get your list'].map((s, i) => `<li class="${i < (r ? 4 : 2) ? 'on' : ''}">${s}</li>`).join('')}</ol>
    </div>

    <div class="chart-card step">
      ${stepHead(1, 'Pick what to predict', 'done')}
      <div class="builder">Outcome column
        <select id="pdTarget">${o.targets.map(x => `<option ${x.name === o.target ? 'selected' : ''}>${esc(x.name)}</option>`).join('')}</select>
        watching for
        <select id="pdOutcome">${t.values.map(v => `<option value="${esc(v.value)}" ${v.value === o.outcome ? 'selected' : ''}>${esc(valueChoice(o.target, v, t.values))}</option>`).join('')}</select>
      </div>
      <p class="plain">Learns from the <b>${fmt(known)}</b> ${esc(S.meta.noun || 'rows')} whose answer is known${t.blank ? `, then ranks the <b>${fmt(t.blank)}</b> that don't have one yet` : ''}.${Object.keys(S.meta.filters || {}).length ? ' Only rows that pass the current filters are used.' : ''}</p>
    </div>

    <div class="chart-card step">
      ${stepHead(2, 'Pick what it looks at', r && !P.dirty ? 'done' : 'now', 'Click a column to turn it on or off. Columns that would give away the answer are already left out.')}
      <div class="chips-pick big">${usable.map(f => `<label class="pick ${f.use ? 'on' : ''}" title="${esc(f.reason || (f.kind === 'number' ? 'number' : 'category'))}"><input type="checkbox" data-feat="${esc(f.name)}" ${f.use ? 'checked' : ''}>${esc(f.name)}${f.sensitive ? ' <small>(personal)</small>' : ''}</label>`).join('') || '<span class="muted">No usable columns.</span>'}</div>
      ${auto.length ? `<details class="pd-more"><summary>Left out for you (${auto.length}): ${esc(auto.map(f => f.name).join(', '))}</summary>
        <ul>${auto.map(f => `<li><b>${esc(f.name)}</b>: ${esc(f.reason || 'not usable')}${f.leak ? ' <label class="inline"><input type="checkbox" data-feat="' + esc(f.name) + '"> use anyway</label>' : ''}</li>`).join('')}</ul></details>` : ''}
      <details class="pd-more"><summary>Check it's fair to every group (optional)</summary>
        <p class="sub">Compares how it treats each group. Personal characteristics are kept out of the model by default but belong here.</p>
        <div class="chips-pick">${groups.map(f => `<label class="pick ${o.fairness.includes(f.name) ? 'on' : ''}"><input type="checkbox" data-fair="${esc(f.name)}" ${o.fairness.includes(f.name) ? 'checked' : ''}>${esc(f.name)}</label>`).join('') || '<span class="muted">No group columns.</span>'}</div>
      </details>
      ${o.history ? `<label class="toggle pd-link"><input type="checkbox" id="pdLink" ${o.link !== false ? 'checked' : ''}><span><b>Also look at each ${W().one}'s past ${W().p}s</b> (matched by ${esc(o.history.id)}, even if it's typed differently): how their numbers changed since last time, how many ${W().p}s they've had, past flags. This usually makes it smarter.</span></label>
      <div class="pd-when"><span class="lbl">When do you want the list?</span>
        <label class="when ${o.timing !== 'start' ? 'on' : ''}"><input type="radio" name="pdWhen" value="end" ${o.timing !== 'start' ? 'checked' : ''}><b>At the end of the ${W().p}</b><small>Uses this ${W().p}'s numbers. More accurate, but you find out later.</small></label>
        <label class="when ${o.timing === 'start' ? 'on' : ''}"><input type="radio" name="pdWhen" value="start" ${o.timing === 'start' ? 'checked' : ''}><b>At the start of the ${W().p}</b><small>Uses last ${W().p}'s info only, so you can reach out sooner. Less accurate.</small></label>
      </div>` : ''}
      <div class="build-row">
        <button class="btn primary" id="pdBuild" ${used ? '' : 'disabled'}>${r ? 'Rebuild' : 'Make predictions'}</button>
        <span class="muted" id="pdUsed">${plural(used, 'column')} selected · takes a few seconds · runs on this computer only</span>
      </div>
    </div>
    <div id="pdResult"></div>`;
  bindKind(host);
  $('#pdTarget').onchange = e => renderPredict(true, { target: e.target.value });
  $('#pdOutcome').onchange = e => renderPredict(true, { target: o.target, outcome: e.target.value });
  $$('[data-feat]', host).forEach(c => c.onchange = () => {
    o.features.find(f => f.name === c.dataset.feat).use = c.checked;
    const pick = c.closest('.pick'); if (pick) pick.classList.toggle('on', c.checked);
    const n = o.features.filter(f => f.use).length;
    $('#pdBuild').disabled = !n;
    $('#pdUsed').textContent = `${plural(n, 'column')} selected · takes a few seconds · runs on this computer only`;
    if (P.report) { P.dirty = true; $('#pdBuild').textContent = 'Rebuild with these columns'; }
  });
  $$('[data-fair]', host).forEach(c => c.onchange = () => {
    const n = c.dataset.fair;
    o.fairness = c.checked ? [...o.fairness, n] : o.fairness.filter(x => x !== n);
    c.closest('.pick').classList.toggle('on', c.checked);
    if (P.report) P.dirty = true;
  });
  if ($('#pdLink')) $('#pdLink').onchange = e => { o.link = e.target.checked; if (P.report) { P.dirty = true; $('#pdBuild').textContent = 'Rebuild'; } };
  $$('[name=pdWhen]', host).forEach(x => x.onchange = () => { o.timing = x.value; $$('.pd-when .when', host).forEach(l => l.classList.toggle('on', l.contains(x) )); if (P.report) { P.dirty = true; $('#pdBuild').textContent = 'Rebuild for this timing'; } });
  $('#pdBuild').onclick = () => buildModel();
  if (r) renderReport(r);
}

async function buildModel(scroll = true) {
  const o = P.opts, btn = $('#pdBuild');
  btn.disabled = true; btn.innerHTML = '<span class="spin"></span> Learning and checking…';
  const spec = { target: o.target, outcome: o.outcome, use: o.features.filter(f => f.use).map(f => f.name), fairness: o.fairness, flag_top: o.flag_top,
    history: o.history || null, timing: o.history ? (o.timing || 'end') : 'end', link: o.link !== false };
  const r = await attempt(() => api('predict_build', { doc: S.active, spec }));
  if (r && typeof guideDone === 'function') guideDone('predict');
  btn.disabled = false; btn.textContent = 'Rebuild';
  if (!r) return;
  P.report = r.report; P.dirty = false;
  renderPredict(false);
  if (scroll) $('#pdResult').scrollIntoView({ behavior: 'smooth', block: 'start' });
}

function renderReport(r) {
  const box = $('#pdResult');
  if (!box) return;
  const tv = (P.opts && P.opts.targets.find(x => x.name === r.target)) || {};
  const label = esc(outcomeLabel(r.target, r.outcome, tv.values || [])), what = `marked “${label}”`;
  const top = r.top.find(x => x.percent === r.flag_top) || r.top[1];
  const maxShare = Math.max(...r.drivers.map(d => d.share), 0.01);
  const level = r.grade.split(' ')[0].toLowerCase();
  const rt = r.realistic;
  const meter = Math.max(0, Math.min(1, ((rt ? rt.auc : r.auc) - 0.5) / 0.5));
  const who = r.people ? `${fmt(r.rows)} records from ${fmt(r.people)} ${W().n}` : `${fmt(r.rows)} rows`;
  box.innerHTML = `
    <div class="chart-card step verdict">
      ${stepHead(3, 'Can you trust it?', 'done', rt ? `Tested fairly: it learned from <b>${esc(rt.learned_from)}</b> only, then predicted <b>${esc(rt.term)}</b> without seeing the answers.` : `Tested on ${W().n} it had not learned from.`)}
      ${rt ? `<div class="pd-answer">
        <div class="pd-big"><b>${pctOf(rt.caught)}</b><span>of the ${W().n} ${what} in ${esc(rt.term)} were in the top ${r.flag_top}% of its list</span></div>
        <p class="lead">Contacting the top ${r.flag_top}% of its list in ${esc(rt.term)} would have reached <b>${pctOf(rt.caught)}</b> of them. Picking at random reaches about ${r.flag_top}%, so the list is <b>${rt.lift.toFixed(1)}× better than chance</b>. It expected ${pctOf(rt.predicted_rate)}; the real figure was ${pctOf(rt.actual_rate)}.</p>
      </div>` : `<div class="pd-answer">
        <div class="pd-big"><b>${pctOf(top.caught)}</b><span>of the ${W().n} ${what} were in the top ${r.flag_top}% of its list</span></div>
        <p class="lead">Contacting the <b>${fmt(top.rows)}</b> at the top of its list (the top ${r.flag_top}%) reaches <b>${pctOf(top.caught)}</b> of them. Picking at random reaches about ${r.flag_top}%, so the list is <b>${top.lift.toFixed(1)}× better than chance</b>.</p>
      </div>`}
      ${rt && rt.misses.length ? `<div class="pd-miss"><b>Too low in ${esc(rt.term)}:</b> ${rt.misses.map(m => `${esc(m.group)} (expected ${pctOf(m.predicted)}, really ${pctOf(m.actual)})`).join('; ')}. Something changed for these groups; Insights shows what.</div>` : ''}
      <div class="pd-rating">
        <span class="grade g-${level}">${esc(r.grade)}</span>
        <div class="rating-bar" title="Score ${r.auc.toFixed(2)} out of 1 (0.5 is no better than a coin flip)"><i style="width:${(100 * meter).toFixed(0)}%"></i><em style="left:0">just guessing</em><em style="right:0">perfect</em></div>
        <span class="muted">${esc(r.advice)}</span>
      </div>
      <div class="stats-row">
        <div class="kpi"><b>${pctOf(r.base_rate)}</b><span>overall rate of “${label}” across ${who}</span></div>
        ${rt ? `<div class="kpi"><b>${pctOf(top.caught)}</b><span>caught when tested across every ${W().p} (usually a little higher)</span></div>` : `<div class="kpi"><b>${pctOf(top.rate)}</b><span>of the top of its list really were “${label}”: ${(top.rate / (r.base_rate || 1)).toFixed(1)}× the overall rate</span></div>`}
        <div class="kpi"><b>${(rt ? rt.auc : r.auc).toFixed(2)}</b><span>overall score${rt ? ' for ' + esc(rt.term) : ''} (0.5 = chance, 1 = perfect)</span></div>
      </div>
    </div>

    <div class="chart-card">
      <h3>Why it picks someone</h3>
      <div class="sub">What the high-risk ${W().n} have in common. Longer bar = matters more. These are patterns, not causes.</div>
      ${r.linked ? `<div class="sub">It matched up each ${W().one}'s records by ${esc(r.linked.id)}${r.people ? ` (${fmt(r.people)} ${W().n})` : ''} and also looked at their history: ${esc(r.linked.added.join(', '))}.</div>` : ''}
      ${r.timing === 'start' ? `<div class="sub">Start-of-${W().p} model: ${esc(r.lagged.join(', '))} come from each ${W().one}'s previous ${W().p}.</div>` : ''}
      <div class="drivers">${r.drivers.map(d => `<div class="driver ${d.weak ? 'weak' : ''}">
        <div class="dname">${esc(d.column)}</div>
        <div class="dbar"><i style="width:${(100 * d.share / maxShare).toFixed(1)}%"></i></div>
        <div class="dtext"><b>${esc(d.text)}</b><small>${esc(d.detail || '')}${(() => { const more = (d.levels || []).filter(l => l.level !== d.top_level && l.direction === 'raises' && l.odds >= 1.1).slice(0, 3);
          return more.length ? ' · also higher: ' + more.map(l => esc(l.level)).join(', ') : ''; })()}</small></div>
      </div>`).join('')}</div>
    </div>

    <div class="chart-card step use">
      ${stepHead(4, 'Get your list', 'now', `A risk score and the reasons for ${r.unknown_rows ? 'the ' + fmt(r.unknown_rows) + ' ' + W().n + ' with no answer yet' : 'the rows you choose'}.`)}
      <div class="build-row">
        <span>Use the table <select id="pdInto">${S.docs.map(d => `<option value="${d.id}" ${d.id === S.active ? 'selected' : ''}>${esc(d.label)}</option>`).join('')}</select></span>
        <span>for <select id="pdScope"><option value="unknown">${esc(W().n)} with no “${esc(r.target)}” answer yet${r.unknown_rows ? ` (${fmt(r.unknown_rows)} here)` : ''}</option><option value="all">all ${esc(W().n)}</option></select></span>
        <span>Call the top <select id="pdTop">${[10, 20, 30].map(v => `<option ${v === r.flag_top ? 'selected' : ''}>${v}</option>`).join('')}</select>% "High risk"</span>
      </div>
      <div class="build-row">
        <button class="btn primary" id="pdList">Open the outreach list</button>
        <label class="inline"><input type="checkbox" id="pdHigh" checked> High risk only</label>
        <button class="btn" id="pdScore">Add prediction columns to the table</button>
        <button class="btn" id="pdReport">Export report…</button>
      </div>
      <p class="sub">The outreach list opens as a new table, highest risk first. The prediction columns are <i>Predicted chance (%)</i>, <i>Prediction level</i> (High, Medium, Low) and <i>Prediction reasons</i>. Undo removes them.</p>
    </div>

    <details class="chart-card pd-check" id="pdCheck">
      <summary><h3>More details</h3><span class="sub">Are its percentages right? Is it fair to every group? Things to remember.</span></summary>
      <h4>Are its percentages right?</h4>
      <div class="sub">Everyone sorted into 10 equal groups, lowest risk to highest. When each pair of bars is about the same height, its percentages can be taken at face value: 40% means about 4 in 10.</div>
      <div class="chart-host" id="pdCalib"></div>
      ${r.fairness.map(f => `<h4>Is it fair to every ${esc(f.column)} group?</h4>
        <div class="sub">${f.in_model ? `It uses ${esc(f.column)}.` : `It doesn't use ${esc(f.column)}, but other columns can stand in for it, so it's checked anyway.`} Caught = how many of that group's ${W().n} ${what} made its list.</div>
        ${f.notes.length ? `<ul class="warn">${f.notes.map(n => `<li>${esc(n)}</li>`).join('')}</ul>` : '<p class="ok">Looks fair: no big differences between groups.</p>'}
        <table class="summary-table"><tr><th>${esc(f.column)}</th><th>Rows</th><th>Actual</th><th>Predicted</th><th>Flagged</th><th>Caught</th><th>False alarms</th></tr>
        ${f.groups.map(g => `<tr><td>${esc(g.group)}</td><td>${fmt(g.rows)}</td><td>${pctOf(g.actual)}</td><td>${pctOf(g.predicted)}</td><td>${pctOf(g.flagged)}</td><td>${pctOf(g.caught)}</td><td>${pctOf(g.false_alarm)}</td></tr>`).join('')}</table>`).join('')
        || '<p class="sub">To check fairness, open "Check it\'s fair to every group" in step 2 and pick groups such as Level or Gender.</p>'}
      <h4>Things to remember</h4>
      <ul class="caveats">${r.caveats.map(c => `<li>${esc(c)}</li>`).join('')}</ul>
      <p class="sub">How it was tested: the past was split into 5 parts; it learned from 4 and was checked on the 5th, five times over, so every row was predicted by a version that hadn't seen it.</p>
    </details>`;
  const drawCalib = () => drawChart($('#pdCalib'), {
    groups: r.calibration.map(c => c.group === 1 ? '1 lowest' : c.group === 10 ? '10 highest' : String(c.group)),
    series: [{ name: 'Predicted', values: r.calibration.map(c => +(100 * c.predicted).toFixed(1)), counts: r.calibration.map(c => c.rows) },
             { name: 'Actually happened', values: r.calibration.map(c => +(100 * c.actual).toFixed(1)), counts: r.calibration.map(c => c.rows) }],
    label: '% with the outcome',
  }, { type: 'bar', height: 240 });
  $('#pdCheck').ontoggle = () => { if ($('#pdCheck').open) drawCalib(); };
  const req = () => ({ doc: S.active, into: $('#pdInto').value, scope: $('#pdScope').value });
  $('#pdTop').onchange = e => { P.opts.flag_top = +e.target.value; buildModel(false); };
  $('#pdScore').onclick = async () => {
    const x = await attempt(() => api('predict_score', req()));
    if (!x) return;
    await refreshDocs();
    if (x.target === S.active) await reloadMeta();
    const miss = x.missing_columns.length ? ` Not in that table, treated as blank: ${x.missing_columns.join(', ')}.` : '';
    toast(`Scored ${fmt(x.rows)} rows; ${fmt(x.high)} are High.${miss}`, miss ? 'warn' : '', { label: 'Show', run: async () => { await activate(x.target); setMode('table'); } });
  };
  $('#pdReport').onclick = openReport;
  $('#pdList').onclick = async () => {
    const x = await attempt(() => api('predict_list', { ...req(), only_high: $('#pdHigh').checked }));
    if (!x) return;
    await refreshDocs();
    toast(`Opened ${fmt(x.rows)} rows, highest chance first.`, '', { label: 'Show', run: async () => { await activate(x.opened[0]); setMode('table'); } });
  };
}


/* ----------------------------------------------------- next term's number (e.g. GPA) */
async function renderNext(reload) {
  const host = $('#predict');
  if (reload || !P.next || P.nextDoc !== S.active) {
    busy(host, 'Reading the table');
    const o = await attempt(() => api('next_options', { doc: S.active }));
    if (!o) return failCard(host, 'Predict', () => renderNext(true));
    P.next = o; P.nextDoc = S.active;
  }
  const o = P.next, r = o.report;
  if (!o.ids.length || !o.times.length || !o.targets.length) {
    host.innerHTML = kindSwitch() + `<div class="chart-card"><h3>This needs history</h3><p class="sub">To predict next period's number, the table needs one row per person (or account) per period: an ID column (like Customer ID or Student ID), a period column (month, quarter or term) and a number column (like spend or GPA). Combining several monthly or term files into one table (Home › Combine a folder) gives exactly that.</p></div>`;
    bindKind(host); return;
  }
  const sel = (id, opts, cur) => `<select id="${id}">${opts.map(x => `<option ${x === cur ? 'selected' : ''}>${esc(x)}</option>`).join('')}</select>`;
  const used = o.features.filter(f => f.use).length;
  host.innerHTML = kindSwitch() + `
    <div class="pd-intro">
      <h2>What will each ${W().one}'s ${esc(o.target)} be next ${W().p}?</h2>
      <p>It looks at how each ${W().one}'s number changed from one ${W().p} to the next in the past, then guesses the next ${W().p}'s number for everyone, with a likely range and what is pulling it down.</p>
    </div>
    <div class="chart-card step">
      ${stepHead(1, 'Pick what to predict', 'done')}
      <div class="builder">Predict next ${sel('nxTarget', o.targets, o.target)} for each ${sel('nxId', o.ids, o.id)} across ${sel('nxTime', o.times, o.time)}</div>
      <p class="plain">Flag anyone likely to fall below <input type="number" id="nxThr" step="0.1" value="${o.threshold ?? ''}" placeholder="e.g. 2.0"> <span class="muted">(leave blank for no flag; for example 2.0 for a GPA probation line)</span></p>
    </div>
    <div class="chart-card step">
      ${stepHead(2, 'What else it learns from', r ? 'done' : 'now', `Always used: ${esc(o.target)} now, how it changed since their previous ${W().p}, and how many ${W().p}s they have. Add other columns:`)}
      <div class="chips-pick big">${o.features.map(f => `<label class="pick ${f.use ? 'on' : ''}"><input type="checkbox" data-nfeat="${esc(f.name)}" ${f.use ? 'checked' : ''}>${esc(f.name)}</label>`).join('') || '<span class="muted">No other usable columns.</span>'}</div>
      <div class="build-row"><button class="btn primary" id="nxBuild">${r ? 'Rebuild' : 'Make predictions'}</button><span class="muted">${plural(used, 'extra column')} · runs on this computer only</span></div>
    </div>
    <div id="nxResult"></div>`;
  bindKind(host);
  const sync = () => { o.target = $('#nxTarget').value; o.id = $('#nxId').value; o.time = $('#nxTime').value; const t = $('#nxThr').value; o.threshold = t === '' ? null : +t; };
  ['nxTarget', 'nxId', 'nxTime', 'nxThr'].forEach(id => { $('#' + id).onchange = sync; });
  $$('[data-nfeat]', host).forEach(c => c.onchange = () => { o.features.find(f => f.name === c.dataset.nfeat).use = c.checked; c.closest('.pick').classList.toggle('on', c.checked); });
  $('#nxBuild').onclick = async () => {
    sync();
    const b = $('#nxBuild'); b.disabled = true; b.innerHTML = '<span class="spin"></span> Learning and checking…';
    const x = await attempt(() => api('next_build', { doc: S.active, spec: { id: o.id, time: o.time, target: o.target, threshold: o.threshold, use: o.features.filter(f => f.use).map(f => f.name) } }));
    b.disabled = false; b.textContent = 'Rebuild';
    if (!x) return;
    o.report = x.report;
    renderNext(false);
    $('#nxResult').scrollIntoView({ behavior: 'smooth', block: 'start' });
  };
  if (r) renderNextReport(r);
}

function renderNextReport(r) {
  const box = $('#nxResult');
  const t = esc(r.target), maxShare = Math.max(...r.drivers.map(d => d.share), 0.01);
  const level = r.grade.split(' ')[0].toLowerCase();
  const thr = r.threshold !== null && r.threshold !== undefined;
  box.innerHTML = `
    <div class="chart-card step verdict">
      ${stepHead(3, 'How good is it?', 'done', `Checked on ${W().n} it did <b>not</b> learn from (${fmt(r.people)} ${W().n}, ${fmt(r.pairs)} ${W().p}-to-${W().p} changes).`)}
      <div class="pd-answer">
        <div class="pd-big"><b>±${r.mae.toFixed(2)}</b><span>typical miss, in ${t} points</span></div>
        <p class="lead">Its predictions are usually within <b>${r.mae.toFixed(2)}</b> of the real next-${W().p} ${t}. Assuming "next ${W().p} = this ${W().p}" misses by ${r.mae_naive.toFixed(2)}, so this is <b>${Math.round(100 * r.better)}% more accurate</b>. Eight in ten real results fall inside the likely range it gives for each person.</p>
      </div>
      <div class="pd-rating"><span class="grade g-${level}">${esc(r.grade)}</span><span class="muted">${esc(r.advice)}</span></div>
    </div>
    <div class="chart-card">
      <h3>What moves next ${W().p}'s ${t}</h3>
      <div class="sub">Longer bar = matters more. Patterns in past ${W().p}s, not causes.</div>
      <div class="drivers">${r.drivers.filter(d => d.share > 0.005).map(d => `<div class="driver"><div class="dname">${esc(d.column)}</div><div class="dbar"><i style="width:${(100 * d.share / maxShare).toFixed(1)}%"></i></div><div class="dtext"><b>${esc(d.text)}</b><small>${esc(d.detail || '')}</small></div></div>`).join('')}</div>
    </div>
    <div class="chart-card step use">
      ${stepHead(4, 'Use it', 'now', `Predict ${esc(r.next_label)} for the ${fmt(r.to_score)} ${W().n} in ${esc(r.latest_label)}.`)}
      <div class="build-row"><button class="btn primary" id="nxList">Open the predictions</button><button class="btn" id="nxInsights">Then: a briefing on who is projected low</button></div>
      <p class="sub">A new table with each ${W().one}'s ${t} now, predicted ${t}, likely range, expected change${thr ? `, <b>chance of falling below ${(+r.threshold).toFixed(1)}</b> (sorted highest first)` : ''} and what is pulling it down.</p>
    </div>`;
  const open = async () => {
    const x = await attempt(() => api('next_list', { doc: S.active }));
    if (!x) return null;
    await refreshDocs();
    toast(`Predicted ${r.target} for ${fmt(x.rows)} ${W().n}${x.below !== null ? `; ${fmt(x.below)} are more likely than not to fall below ${(+r.threshold).toFixed(1)}` : ''}.`, '', { label: 'Show', run: async () => { await activate(x.opened[0]); setMode('table'); } });
    return x;
  };
  $('#nxList').onclick = open;
  $('#nxInsights').onclick = async () => { const x = await open(); if (x) { await activate(x.opened[0]); setMode('insights'); } };
}
