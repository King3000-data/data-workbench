"""Predict each person's next-period number (for example next term's GPA) from their history.

The table needs one row per person per period: an ID column, a time column (Term) and the number.
It learns from every pair "this term → their next term" in the past, using the number now, how it
changed since their previous term, how many terms they have, and any other columns you choose
(credits, holds, major...). Then it predicts the next term for each person's latest row.

Honest checks: people are split into 5 groups; each group is predicted by a model that never saw
them. The result is compared with the simple guess "next term = this term".
"""
import math
import re
import numpy as np
import pandas as pd
from . import analyze, predict
from .predict import Design, PredictError
from .text import texts

FOLDS = 5
NOW, CHANGE, TERMS, GAP = '{m} now', 'Change since their previous term', 'Terms so far', 'Terms since last'
RANGE_Q = (0.1, 0.9)
OUTCOME_LIKE = re.compile(r'retain|persist|return|graduat|drop|withdr|outcome|complet|stop|predict|churn|cancel|left|leav|default|readmit|denied|closed', re.I)


def _key(series):
    """Same person whatever the formatting: ' l-1000-0111 ', 'L10000111' and '10000111' match."""
    raw = texts(series).str.upper()
    v = raw.str.replace(r'[^0-9A-Z]', '', regex=True)
    v = v.str.replace(r'^[A-Z](?=\d{5,}$)', '', regex=True)
    return v.where(~raw.str.contains('INVALID', regex=False), '')  # a "could not fix" marker is never one person


def options(frame):
    from . import briefing
    setup = briefing.detect(frame)
    n = len(frame)
    ids = []
    from .smartclean import label_columns
    labels = label_columns(frame)
    for c in frame.columns:
        named = re.search(r'(^|[^a-z])(id|l#|lnumber|number|no|code|key|account|acct|customer|client|member|employee|student|patient|'
                          r'mrn|subscriber|policy|user)([^a-z]|$)', str(c), re.I)
        if not named and labels.get(c) not in ('identifier', 'code', 'id', 'email') or labels.get(c) == 'name':
            continue
        k = _key(frame[c])
        k = k[k.ne('')]
        if len(k) < 0.5 * n:
            continue
        ratio = k.nunique() / len(k)
        if 0.05 <= ratio <= 0.95:  # repeats across periods
            ids.append(c)
    ids.sort(key=lambda c: (not re.search(r'student|id', c, re.I), len(c)))
    # a next-period number only makes sense when the same people come back period after period (accounts each
    # month, students each term), not when a few patients happen to return
    tv = briefing.time_values(frame, setup['time']) if setup['time'] else None
    def returns(c):
        if tv is None:
            return 0.0
        df = pd.DataFrame({'k': _key(frame[c]).to_numpy(), 't': tv.to_numpy()})
        df = df[df.k.ne('') & df.t.ne('')].drop_duplicates()
        order = {l: i for i, l in enumerate(analyze.order(df.t.unique())[0])}
        df['i'] = df.t.map(order)
        nxt = set(zip(df.k, df.i - 1))
        return float(np.mean([(k, i) in nxt for k, i in zip(df.k, df.i)])) if len(df) else 0.0
    ids = [c for c in ids if returns(c) >= 0.3]
    measures = setup['measure_options']
    # what's worth predicting: things that move (GPA, spend, charges, hours, revenue), never age or a year
    worth = lambda m: (0 if re.search(r'gpa|grade|score', m, re.I) else 1 if re.search(
        r'spend|sales|revenue|mrr|arr|charge|cost|amount|balance|los\b|length of stay|hours|login|usage|visits|tickets|salary|income', m, re.I)
        else 3 if re.search(r'\bage\b|birth|\byear|tenure|zip|price', m, re.I) else 2)
    measures = sorted(measures, key=worth)
    target = measures[0] if measures and worth(measures[0]) < 3 else (measures[0] if measures else None)
    feats = [c for c in frame.columns if c not in ids and c != setup['time'] and c != target and not predict.IDLIKE.search(str(c))
             and not OUTCOME_LIKE.search(str(c))  # these describe what happens next, so they'd peek at the answer
             and c not in ('Source file', 'Source sheet') and predict.column_kind(frame[c])[0] in ('number', 'category')
             and (predict.column_kind(frame[c])[0] == 'number' or 2 <= texts(frame[c]).str.strip().replace('', np.nan).nunique() <= 25)]
    return {'ids': ids, 'id': ids[0] if ids else None, 'times': setup['time_options'], 'time': setup['time'],
            'targets': measures, 'target': target, 'features': [{'name': f, 'use': True} for f in feats],
            'threshold': 2.0 if target and re.search(r'gpa', target, re.I) else None}


def _history(frame, id_col, time_col, target, use):
    df = pd.DataFrame({'key': _key(frame[id_col]).to_numpy(), 't': texts(frame[time_col]).str.strip().to_numpy(),
                       'y': analyze.numbers(frame[target]).to_numpy(float), 'row': np.arange(len(frame))})
    df = df[df.key.ne('') & df.t.ne('')]
    labels = [l for l in analyze.order(df.t.unique())[0] if l not in ('(blank)', 'Other')]
    if len(labels) < 2:
        raise PredictError(f'Need at least two {time_col} values in time order.')
    pos = {l: i for i, l in enumerate(labels)}
    df['ti'] = df.t.map(pos)
    df = df.dropna(subset=['ti']).sort_values(['key', 'ti', 'row']).drop_duplicates(['key', 'ti'], keep='last')
    df['ti'] = df.ti.astype(int)
    g = df.groupby('key')
    df['prev_y'] = g.y.shift(1)
    df['prev_ti'] = g.ti.shift(1)
    df['next_y'] = g.y.shift(-1)
    df['next_ti'] = g.ti.shift(-1)
    df['n_terms'] = g.cumcount() + 1
    feats = pd.DataFrame(index=df.index)
    m = target
    feats[NOW.format(m=m)] = df.y.map(lambda v: '' if np.isnan(v) else f'{v:.6g}')
    feats[CHANGE] = (df.y - df.prev_y).map(lambda v: '' if np.isnan(v) else f'{v:.6g}')
    feats[TERMS] = df.n_terms.astype(str)
    for c in use:
        feats[c] = texts(frame[c]).str.strip().to_numpy()[df.row.to_numpy()]
    return df, feats, labels


def build(frame, id_col, time_col, target, use=(), threshold=None):
    from .briefing import with_time
    frame = with_time(frame, time_col)  # 'Discharge Date (month)': followed month by month
    for c in (id_col, time_col, target):
        if c not in frame:
            raise PredictError(f'There is no column called {c}.')
    use = [c for c in use if c in frame and c not in (id_col, time_col, target)]
    df, feats, labels = _history(frame, id_col, time_col, target, use)
    train = df.next_y.notna() & df.y.notna()
    if train.sum() < 60:
        raise PredictError(f'Only {int(train.sum())} "this period → next period" pairs to learn from; at least 60 are needed. '
                           f'Each person needs rows in two or more {time_col} values.')
    cols = [NOW.format(m=target), CHANGE, TERMS] + use
    X_frame = feats[train]
    design = Design(X_frame, cols)
    X = design.matrix(X_frame)
    y = df.next_y[train].to_numpy(float)
    now = df.y[train].to_numpy(float)
    keys = df.key[train].to_numpy()
    lam = max(1.0, X.shape[1] / 5)

    def fit(Xa, ya):
        A = np.column_stack([np.ones(len(Xa)), Xa])
        P = lam * np.eye(A.shape[1]); P[0, 0] = 0
        return np.linalg.solve(A.T @ A + P, A.T @ ya)

    # honest check: every person is predicted by a model that never saw them
    uniq = np.unique(keys)
    rng = np.random.default_rng(11)
    fold_of = dict(zip(uniq, rng.permutation(len(uniq)) % FOLDS))
    f = np.array([fold_of[k] for k in keys])
    oof = np.empty(len(y))
    for k in range(FOLDS):
        tr, te = f != k, f == k
        if te.any() and tr.sum() > X.shape[1] + 5:
            b = fit(X[tr], y[tr])
            oof[te] = b[0] + X[te] @ b[1:]
        else:
            oof[te] = now[te]
    err = y - oof
    mae, mae_naive = float(np.mean(np.abs(err))), float(np.mean(np.abs(y - now)))
    ss_res, ss_tot = float(np.sum(err ** 2)), float(np.sum((y - y.mean()) ** 2)) or 1.0
    q_lo, q_hi = (float(v) for v in np.quantile(err, RANGE_Q))
    sd = float(np.std(err)) or 1e-9
    b = fit(X, y)

    # drivers: how much each input moves the prediction across its usual range
    drivers = []
    from .briefing import period_word, nice, group_part, _note_binary
    unit = period_word(labels)
    word = {'terms': 'term', 'months': 'month', 'quarters': 'quarter'}.get(unit, 'period')
    shown = {CHANGE: f'Change since their previous {word}', TERMS: f'{word.capitalize()}s so far', GAP: f'{word.capitalize()}s since last'}
    money = bool(re.search(r'amount|price|cost|salary|income|revenue|mrr|arr|spend|charge|balance|\$', target, re.I))
    pts = lambda v: f'${abs(v):,.0f}' if money else f'{abs(v):.2f} {target} points' if abs(v) < 100 else f'{abs(v):,.0f}'
    contrib = X * b[1:]
    contrib = contrib - contrib.mean(axis=0)
    for p in design.parts:
        idx = [i for i, o in enumerate(design.owner) if o == p['col']]
        imp = float(np.abs(contrib[:, idx].sum(axis=1)).mean())
        name = shown.get(p['col'], p['col'])
        d = {'column': name, 'importance': imp}
        if p['kind'] == 'number':
            coef = float(b[1 + idx[0]]) / p['sd']
            move = coef * (p['p90'] - p['p10'])
            from .predict import _number_words
            d['text'] = f"{_number_words(name, coef > 0)}: higher next {target}" if abs(move) >= 0.005 else f"{name}: little effect"
            d['detail'] = f"{_n(p['p10'])} against {_n(p['p90'])}: about {pts(move)} apart next {word}"
            if p['col'] == CHANGE and coef < 0:
                d['text'] = 'Big swings partly even out next time'
                d['detail'] = f'a jump in {target} tends to fall back a little, and a drop tends to recover a little'
        else:
            levels = p['levels'][1:] + (['Other'] if p['other'] else [])
            eff = sorted(((lv, float(b[1 + i])) for lv, i in zip(levels, idx)), key=lambda e: -abs(e[1]))
            if eff:
                lv, e = eff[0]
                _note_binary(frame, [p['col']])
                d['text'] = f"{group_part(p['col'], lv)}: {'higher' if e > 0 else 'lower'} next {target}"
                d['detail'] = f"about {pts(e)} {'above' if e > 0 else 'below'} {group_part(p['col'], p['ref'])}"
            else:
                d['text'], d['detail'] = p['col'], ''
        drivers.append(d)
    drivers.sort(key=lambda d: -d['importance'])
    total = sum(d['importance'] for d in drivers) or 1
    for d in drivers:
        d['share'] = d['importance'] / total

    last_ti = df.ti.max()
    latest = df[df.next_y.isna() & (df.ti == last_ti)]  # people in the latest period
    report = {
        'target': target, 'id': id_col, 'time': time_col, 'pairs': int(train.sum()), 'people': int(len(uniq)),
        'mae': mae, 'mae_naive': mae_naive, 'better': (1 - mae / mae_naive) if mae_naive else 0.0, 'r2': 1 - ss_res / ss_tot,
        'within': float(np.mean(np.abs(err) <= max(0.25, 2 * mae / 2))), 'within_band': max(0.25, mae),
        'range': [q_lo, q_hi], 'drivers': drivers, 'columns_used': use, 'threshold': threshold,
        'to_score': int(len(latest)), 'next_label': nice(_next_label(labels)), 'latest_label': nice(labels[-1]),
    }
    report['grade'], report['advice'] = _grade(report)
    model = {'design': design, 'coef': b, 'cols': cols, 'q': (q_lo, q_hi), 'sd': sd, 'target': target, 'id': id_col, 'time': time_col,
             'use': use, 'labels': labels, 'means': X.mean(axis=0)}
    return model, report


def thr_text(t):
    return f'{t:.1f}' if abs(t) < 10 else _n(t)


def _n(v):
    return f'{v:.2f}'.rstrip('0').rstrip('.') if abs(v) < 100 else f'{v:,.0f}'


def _next_label(labels):
    try:
        from .predict import next_labels
        return next_labels(labels, 1)[0]
    except Exception:
        return 'next period'


def _grade(r):
    b = r['better']
    if r['mae_naive'] and b >= 0.2:
        return 'Strong', 'Clearly more accurate than assuming nothing changes. Use the ranges, not just the single number.'
    if b >= 0.08:
        return 'Good', 'More accurate than assuming nothing changes; useful for spotting who is likely to slip.'
    if b >= 0.02:
        return 'Fair', 'Only a little better than assuming nothing changes. More columns about each one usually help.'
    return 'Weak', 'No better than assuming next time equals this time. The columns chosen don\'t say much about the change.'


def _phi(z):
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def score(model, frame, only_latest=True, threshold=None):
    """One row per person: their latest period, the prediction for next period, a likely range and reasons."""
    from .briefing import with_time
    frame = with_time(frame, model['time'])
    df, feats, labels = _history(frame, model['id'], model['time'], model['target'], [c for c in model['use'] if c in frame])
    for c in model['use']:
        if c not in feats:
            feats[c] = ''
    rows = df[df.next_y.isna() & (df.ti == df.ti.max())] if only_latest else df[df.next_y.isna()]
    F = feats.loc[rows.index]
    X = model['design'].matrix(F)
    b = model['coef']
    pred = b[0] + X @ b[1:]
    contrib = (X - model['means']) * b[1:]
    owner = model['design'].owner
    target = model['target']
    out = pd.DataFrame({
        model['id']: texts(frame[model['id']]).str.strip().to_numpy()[rows.row.to_numpy()],
        f'Latest {model["time"]}': rows.t.to_numpy(),
        f'{target} now': [('' if np.isnan(v) else f'{v:.2f}') for v in rows.y.to_numpy()],
    })
    lo, hi = pred + model['q'][0], pred + model['q'][1]
    if re.search(r'gpa', target, re.I):
        pred, lo, hi = np.clip(pred, 0, 4), np.clip(lo, 0, 4), np.clip(hi, 0, 4)
    out[f'Predicted {target}'] = [f'{v:.2f}' for v in pred]
    out['Likely range'] = [f'{a:.2f} to {c:.2f}' for a, c in zip(lo, hi)]
    out['Expected change'] = [('' if np.isnan(n) else f'{p - n:+.2f}') for p, n in zip(pred, rows.y.to_numpy())]
    if threshold is not None:
        out[f'Chance below {thr_text(threshold)} (%)'] = [f'{100 * _phi((threshold - p) / model["sd"]):.0f}' for p in pred]
    reasons = []
    for i in range(len(rows)):
        per = {}
        for j, o in enumerate(owner):
            per[o] = per.get(o, 0) + contrib[i, j]
        top = sorted(per.items(), key=lambda kv: kv[1])[:2]
        parts = []
        for col, val in top:
            if val >= -0.03:
                continue
            raw = F.iloc[i][col] if col in F else ''
            parts.append(f"{col} {raw}".strip() + f" ({val:+.2f})")
        reasons.append('; '.join(parts) or 'nothing unusual')
    out['Pulling it down'] = reasons
    if threshold is not None:
        out[f'Projected below {thr_text(threshold)}'] = np.where(pred < threshold, 'Yes', 'No')
    for c in model['use']:  # the group columns, so Insights can say which groups are projected to slip
        if c in frame and c not in out:
            out[c] = texts(frame[c]).str.strip().to_numpy()[rows.row.to_numpy()]
    for c in frame.columns:  # keep names so the list is usable
        if re.search(r'^name$|first|last|email', str(c), re.I) and c not in out:
            out.insert(1, c, texts(frame[c]).str.strip().to_numpy()[rows.row.to_numpy()])
    sort_col = f'Chance below {thr_text(threshold)} (%)' if threshold is not None else f'Predicted {target}'
    out = out.iloc[np.argsort(-pd.to_numeric(out[sort_col]).to_numpy()) if threshold is not None else np.argsort(pd.to_numeric(out[sort_col]).to_numpy())].reset_index(drop=True)
    out.attrs['workbench_numeric_columns'] = [c for c in out.columns if c.startswith(('Predicted', 'Chance', 'Expected')) or c == f'{target} now']
    summary = {'rows': len(out), 'below': int((pd.to_numeric(out[f'Chance below {thr_text(threshold)} (%)']) >= 50).sum()) if threshold is not None else None,
               'missing_columns': model['design'].missing_columns}
    return out, summary
