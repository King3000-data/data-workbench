"""Predictions you can explain: who is likely to have an outcome (e.g. not be retained), why, how
accurate that is, and whether it treats groups the same. Plus forecasts of a measure by term.

Only numpy and pandas: a regularised logistic regression (transparent, fast, hard to overfit),
checked with 5-fold cross-validation so every accuracy number is measured on rows the model did
not learn from.
"""
import math
import re
import numpy as np
import pandas as pd
from .text import text
from . import analyze

SENSITIVE = re.compile(r'gender|\bsex\b|race|ethnic|hispanic|latin|religio|disab|veteran|citizen|immigra|visa|'
                       r'\bage\b|birth|dob|pell|first.?gen|income|marital|orientation|pronoun', re.I)
BIRTH = re.compile(r'\bdob\b|birth', re.I)
IDLIKE = re.compile(r'(^|[^a-z])(id|l#|lnumber|l number|email|e-mail|phone|name|address|ssn|banner)([^a-z]|$)', re.I)
MAX_LEVELS = 20
FOLDS = 5
MIN_ROWS = 60


class PredictError(ValueError):
    pass


# ----------------------------------------------------------------------------- columns
def _clean(series):
    from .text import stripped
    return stripped(series)  # whole-column, each distinct value once (same result)


# columns that usually hold an outcome to watch, in school, healthcare, business and finance data
OUTCOME_WORDS = re.compile(r'retain|persist|return|came back|come back|enroll|graduat|drop|withdr|outcome|complet|pass|stop|'
                           r'readmi|churn|cancel|attrit|left\b|leav|renew|convert|default|delinq|late\b|no.?show|denied|'
                           r'approved|resolved|reopen|fraud|won\b|lost\b|closed|success|repaid|paid off|discharg', re.I)


def targets(frame):
    """Columns that can be an outcome: 2-6 different values."""
    out = []
    for c in frame.columns:
        vals = _clean(frame[c])
        counts = vals[vals.ne('')].value_counts()
        if 2 <= len(counts) <= 6 and counts.sum() >= 10:
            out.append({'name': c, 'values': [{'value': str(k), 'rows': int(v)} for k, v in counts.items()],
                        'blank': int(vals.eq('').sum()), 'likely': bool(OUTCOME_WORDS.search(str(c)))})
    out.sort(key=lambda t: (not t['likely'], t['name']))
    return out


BAD_EVENT = re.compile(r'churn|cancel|attrit|default|delinq|denied|denial|readmi|return(ed)?\b|\bleft\b|drop|withdr|fail|'
                       r'late\b|no.?show|fraud|lost\b|reopen|escalat|complain|terminat|quit|lapse', re.I)


def default_outcome(target):
    """The value that most likely means 'at risk' (No, Not retained, Dropped, 0 ...)."""
    vals = [v['value'] for v in target['values']]
    if BAD_EVENT.search(str(target.get('name', ''))):  # Churned, Denied, Readmitted: 'Yes' is the one to watch
        yes = [v for v in vals if re.fullmatch(r'y|yes|true|t|1', v.strip(), re.I)]
        if yes:
            return yes[0]
    bad = [v for v in vals if re.search(r'^(n|no|false|0|not\b)|not |drop|withdr|left|stop|fail|lost|inactive', v, re.I)]
    if bad:
        return bad[0]
    return min(target['values'], key=lambda v: v['rows'])['value']


CODE_NAME = re.compile(r'(^|[^a-z])(zip|postal|npi|mrn|drg|cpt|icd|hcpcs|naics|sic|code|id|acct|account|sku|upc|tracking)([^a-z]|$)', re.I)


_KINDS = {}


def column_kind(series):
    """('number' | 'category' | 'empty', distinct values). Big columns are judged on 20,000 of their values
    (plenty to tell numbers from categories); the distinct count is always exact. Remembered per column contents:
    Insights, Predict and Next value all ask about the same columns."""
    from .smartclean import _fingerprint
    try:
        key = (str(series.name), len(series), _fingerprint(series))
    except Exception:
        key = None
    if key is not None and key in _KINDS:
        return _KINDS[key]
    out = _column_kind(series)
    if key is not None:
        if len(_KINDS) > 4000:
            _KINDS.clear()
        _KINDS[key] = out
    return out


def _column_kind(series):
    raw = series
    if len(series) > 20000:
        series = series.sample(20000, random_state=11)
    vals = _clean(series)
    exact = lambda: int(_clean(raw.drop_duplicates()).replace('', None).dropna().nunique()) if len(raw) > 20000 else int(vals[vals.ne('')].nunique())
    if CODE_NAME.search(str(series.name)):  # ZIP, DRG, NPI, account: numbers that are labels, never amounts
        filled = vals[vals.ne('')]
        return ('category' if len(filled) else 'empty'), exact()
    filled = vals[vals.ne('')]
    if not len(filled):
        return ('empty', 0) if len(raw) <= 20000 or not _clean(raw).ne('').any() else ('category', exact())
    nums = analyze.numbers(filled)
    distinct = exact()
    if nums.notna().mean() >= 0.8 and nums.nunique() > 6:
        return 'number', distinct
    if nums.notna().mean() >= 0.95 and str(series.name).startswith(('Terms with ', 'Terms so far')):
        return 'number', distinct  # counts that linking adds: 3 terms is more than 2, not a separate category
    return 'category', distinct


def features(frame, target=None, outcome=None):
    """Every possible input column, with whether it is used by default and why not."""
    out = []
    n = len(frame)
    known = None
    if target and target in frame:
        t = _clean(frame[target])
        known = t.ne('')
        y = (t == str(outcome)).astype(float)
    from .smartclean import label_columns
    labels = label_columns(frame)
    for c in frame.columns:
        if c == target:
            continue
        kind, distinct = column_kind(frame[c])
        if c in labels and kind == 'number':
            kind = 'category'  # a ZIP, DRG or code is a label: 77001 isn't 'more' than 10001
        item = {'name': c, 'kind': kind, 'use': True, 'reason': '', 'sensitive': bool(SENSITIVE.search(c))}
        filled = int(_clean(frame[c]).ne('').sum())
        if kind == 'category' and distinct == 1 and 0.05 * n <= filled <= 0.95 * n:
            distinct = 2  # filled vs blank is itself information (e.g. a withdrawal date)
        leak = None
        idlike = (kind == 'category' and (IDLIKE.search(c) or distinct > max(50, 0.5 * filled))) or (kind == 'number' and IDLIKE.search(c) and distinct > 0.5 * filled)
        if kind != 'empty' and distinct >= 2 and not idlike and known is not None and known.sum() >= 20 and 0 < y[known].mean() < 1:
            leak = _single_auc(frame.loc[known, c], y[known], kind)
        if kind == 'empty' or distinct < 2:
            item.update(use=False, reason='always the same value')
        elif BIRTH.search(c):
            item.update(use=False, sensitive=True, reason='a date of birth: personal, so it is kept out of the predictions')
        elif leak is not None and leak >= 0.97:
            item.update(use=False, leak=True, reason='matches the outcome almost exactly, so it probably records the answer itself')
        elif kind == 'category' and labels.get(c) not in ('identifier', 'name') and analyze.order(_clean(frame[c]).unique()[:300])[1] == 'time':
            item.update(use=False, reason="a date: new rows have new dates, so it can't help predict them")
        elif labels.get(c) in ('identifier', 'email', 'phone', 'name', 'url') or kind == 'category' and (IDLIKE.search(c) or distinct > 0.9 * filled) or kind == 'number' and IDLIKE.search(c) and distinct > 0.5 * filled:
            item.update(use=False, reason="an ID or name: it says who, not what they're like")
        elif kind == 'category' and distinct > max(50, 0.5 * filled):
            item.update(use=False, reason=f'too many different values to learn from ({distinct:,})')
        elif c in ('Source file', 'Source sheet'):
            item.update(use=False, reason="which file a row came from (usually a term): new rows come from new files")
        elif item['sensitive']:
            item.update(use=False, reason="a personal characteristic: kept out of the predictions, used only to check they're fair")
        elif filled < 0.3 * n:
            item.update(use=False, reason=f'mostly blank ({filled:,} of {n:,} filled)')
        out.append(item)
    # the same fact written twice (Principal Dx I50.9 and Dx Description Heart failure): learn from it once,
    # keeping the readable one, so the list of reasons doesn't repeat itself
    cats = [i for i in out if i['use'] and i['kind'] == 'category']
    vals = {i['name']: _clean(frame[i['name']]) for i in cats}
    kept = []
    codeish = lambda name: not re.search(r'desc|name|title|label|reason', name, re.I) and (
        labels.get(name) in ('medcode', 'code') or bool(re.search(r'code|drg|\bdx\b|icd|cpt|id\b', name, re.I)))
    for i in cats:
        def same(k):
            # one column decides the other: I50.9 and I50.23 are both 'Heart failure'. The same fact, written twice,
            # when the counts match or when one of them is a code and the other its description
            a, b = vals[k['name']], vals[i['name']]
            na, nb = a.nunique(), b.nunique()
            if min(na, nb) < 2 or pd.DataFrame({'a': a.to_numpy(), 'b': b.to_numpy()}).drop_duplicates().shape[0] != max(na, nb):
                return False
            return na == nb or codeish(k['name']) != codeish(i['name'])
        twin = next((k for k in kept if same(k)), None)
        if twin is None:
            kept.append(i)
            continue
        drop, keep = (twin, i) if codeish(twin['name']) and not codeish(i['name']) else (i, twin)
        drop.update(use=False, reason=f"says the same thing as {keep['name']}")
        if keep is i:
            kept[kept.index(twin)] = i
    return out


def _single_auc(series, y, kind):
    try:
        if kind == 'number':
            x = analyze.numbers(series).astype(float)
            x = x.fillna(x.median() if x.notna().any() else 0)
        else:
            v = _clean(series)
            x = v.map(y.groupby(v).mean())
        a = auc(y.to_numpy(), x.to_numpy())
        return max(a, 1 - a)
    except Exception:
        return None


# ----------------------------------------------------------------------------- design matrix
class Design:
    """Turns raw columns into numbers the same way for training and for scoring new rows."""

    def __init__(self, frame, columns):
        self.parts = []
        for c in columns:
            kind, _ = column_kind(frame[c])
            if kind == 'number':
                x = analyze.numbers(frame[c]).astype(float)
                med = float(x.median()) if x.notna().any() else 0.0
                missing = float(x.isna().mean())
                filled = x.fillna(med)
                mean, sd = float(filled.mean()), float(filled.std() or 1.0)
                self.parts.append({'col': c, 'kind': 'number', 'median': med, 'mean': mean, 'sd': sd,
                                   'flag': missing >= 0.02, 'p10': float(filled.quantile(.1)), 'p90': float(filled.quantile(.9))})
            elif kind == 'category':
                raw = _clean(frame[c])
                from .briefing import _one_spelling
                v = _one_spelling(raw).replace('', '(blank)')  # MEDICARE and Medicare are one payer
                spell = dict(zip(_spell_key(raw), v))
                counts = v.value_counts()
                floor = max(10, int(0.01 * len(v)))
                levels = [k for k, n in counts.items() if n >= floor][:MAX_LEVELS]
                if len(levels) < 1:
                    continue
                ref = levels[0]
                self.parts.append({'col': c, 'kind': 'category', 'levels': levels, 'ref': ref, 'other': len(levels) < len(counts), 'spell': spell})
        self.names, self.owner = [], []
        for p in self.parts:
            if p['kind'] == 'number':
                self.names.append(p['col']); self.owner.append(p['col'])
                if p['flag']:
                    self.names.append(f"{p['col']} (blank)"); self.owner.append(p['col'])
            else:
                for lv in p['levels'][1:] + (['Other'] if p['other'] else []):
                    self.names.append(f"{p['col']} = {lv}"); self.owner.append(p['col'])
        self.missing_columns = []

    def matrix(self, frame):
        cols, self.missing_columns = [], []
        n = len(frame)
        for p in self.parts:
            present = p['col'] in frame
            if not present:
                self.missing_columns.append(p['col'])
            if p['kind'] == 'number':
                x = analyze.numbers(frame[p['col']]).astype(float) if present else pd.Series(np.nan, index=frame.index)
                cols.append(((x.fillna(p['median']) - p['mean']) / p['sd']).to_numpy())
                if p['flag']:
                    cols.append(x.isna().astype(float).to_numpy())
            else:
                if present:
                    raw = _clean(frame[p['col']])
                    v = _spell_key(raw).map(p.get('spell') or {}).fillna(raw).replace('', '(blank)')
                else:
                    v = pd.Series(p['ref'], index=frame.index)
                known = set(p['levels'])
                for lv in p['levels'][1:]:
                    cols.append((v == lv).astype(float).to_numpy())
                if p['other']:
                    cols.append((~v.isin(known)).astype(float).to_numpy())
        return np.column_stack(cols) if cols else np.zeros((n, 0))


def _spell_key(v):
    """How a value is matched to a level: case and spacing don't matter (the levels themselves merge M and Male)."""
    return v.str.casefold().str.replace(r'\s+', ' ', regex=True).str.strip()


# ----------------------------------------------------------------------------- model
def fit_logistic(X, y, l2=1.0, iters=30):
    """Newton/IRLS with ridge penalty (intercept not penalised). Returns (intercept, coefs)."""
    n, p = X.shape
    A = np.column_stack([np.ones(n), X])
    beta = np.zeros(p + 1)
    rate = min(max(y.mean(), 1e-4), 1 - 1e-4)
    beta[0] = math.log(rate / (1 - rate))
    pen = np.full(p + 1, l2); pen[0] = 0.0
    for _ in range(iters):
        z = np.clip(A @ beta, -30, 30)
        mu = 1 / (1 + np.exp(-z))
        w = np.maximum(mu * (1 - mu), 1e-6)
        grad = A.T @ (y - mu) - pen * beta
        H = (A * w[:, None]).T @ A + np.diag(pen + 1e-8)
        step = np.linalg.solve(H, grad)
        beta += step
        if np.max(np.abs(step)) < 1e-6:
            break
    return beta[0], beta[1:]


def prob(X, b0, b):
    return 1 / (1 + np.exp(-np.clip(b0 + X @ b, -30, 30)))


def auc(y, s):
    y = np.asarray(y, float); s = np.asarray(s, float)
    pos = y == 1
    npos, nneg = pos.sum(), (~pos).sum()
    if not npos or not nneg:
        return 0.5
    ranks = pd.Series(s).rank(method='average').to_numpy()
    return float((ranks[pos].sum() - npos * (npos + 1) / 2) / (npos * nneg))


def folds(y, k=FOLDS, seed=7):
    rng = np.random.default_rng(seed)
    out = np.empty(len(y), int)
    for cls in (0, 1):
        idx = np.flatnonzero(y == cls)
        rng.shuffle(idx)
        out[idx] = np.arange(len(idx)) % k
    return out


def folds_by_group(groups, y, k=FOLDS, seed=7):
    """Every person in one fold only, so the check never sees another term of someone it is tested on."""
    rng = np.random.default_rng(seed)
    uniq = pd.unique(groups)
    fold_of = dict(zip(uniq, rng.permutation(len(uniq)) % k))
    return np.array([fold_of[g] for g in groups])


def _time_index(frame, time_col):
    t = _clean(frame[time_col])
    labels = [l for l in analyze.order(t[t.ne('')].unique())[0] if l not in ('(blank)', 'Other')]
    pos = {l: i for i, l in enumerate(labels)}
    return t.map(pos).to_numpy(dtype=float), labels


def history_columns(frame, id_col, time_col, use):
    """Which chosen columns change from term to term for the same person (those must come from last term)."""
    from .nextvalue import _key
    key = _key(frame[id_col]).to_numpy()
    ti, _ = _time_index(frame, time_col)
    order = np.lexsort((ti, key))
    same = np.r_[False, key[order][1:] == key[order][:-1]] & (key[order] != '')
    out = []
    for c in use:
        kind, _ = column_kind(frame[c])
        v = _clean(frame[c]).to_numpy()[order]
        changed = (v[1:] != v[:-1])[same[1:]]
        if kind == 'number' or (len(changed) and changed.mean() > 0.05):
            out.append(c)
    return out


def history_spec(frame, id_col, time_col, use, mode='end'):
    """How to link each person's records: which chosen columns change term to term, which are numbers,
    and which are yes/no style flags (counted over time)."""
    from .briefing import with_time
    frame = with_time(frame, time_col)
    lagged = history_columns(frame, id_col, time_col, use)

    def is_number(c):
        v = _clean(frame[c])
        filled = v[v.ne('')]
        return len(filled) > 0 and analyze.numbers(filled).notna().mean() >= 0.9 and filled.nunique() > 2
    numeric = [c for c in lagged if is_number(c)]
    flags = {}
    for c in lagged:
        if c in numeric:
            continue
        counts = _clean(frame[c]).replace('', np.nan).value_counts()
        if len(counts) == 2:
            flags[c] = str(counts.index[-1])  # the less common value, e.g. Hold = Yes
    from .briefing import period_word, time_values
    tv = time_values(frame, time_col)
    unit = period_word([x for x in pd.unique(tv) if x]) if tv is not None else 'terms'
    word = {'terms': 'term', 'months': 'month', 'quarters': 'quarter'}.get(unit, 'period')
    return {'id': id_col, 'time': time_col, 'lagged': lagged, 'numeric': numeric, 'flags': flags, 'mode': mode, 'word': word}


def _flag_name(spec, w, c, v):
    """'Terms with a hold' style names for counted flags; models saved before 7.22 keep 'Terms with Hold = Yes'."""
    if 'word' not in spec:
        return f'{w.capitalize()}s with {c} = {v}'
    low = ' '.join(x if x.isupper() and len(x) > 1 else x.lower() for x in str(c).split())
    if re.fullmatch(r'y|yes|true|t|1', str(v), re.I):
        return f'{w.capitalize()}s with {low}'
    if re.fullmatch(r'n|no|false|f|0', str(v), re.I):
        return f'{w.capitalize()}s without {low}'
    return f'{w.capitalize()}s with {c}: {v}'


def history_names(spec):
    """The inputs that linking adds, in the order they are added."""
    out = []
    start = spec.get('mode', 'start') == 'start'
    w = spec.get('word', 'term')  # models saved before this was recorded keep their 'term' names
    for c in spec['lagged']:
        if start:
            out.append('Previous ' + c)
        if c in spec.get('numeric', []):
            out += [f'Average {c} before this {w}'] if start else [f'{c} change since last {w}', f'Average {c} so far']
        if c in spec.get('flags', {}):
            v = spec['flags'][c]
            out.append(_flag_name(spec, w, c, v) + (f' before this {w}' if start else ''))
    return out + [f'{w.capitalize()}s so far']


def with_history(frame, spec):
    """Link each person's records by ID (in term order) and add their history as columns."""
    from .nextvalue import _key
    from .briefing import with_time
    out = frame.copy()
    frame = with_time(frame, spec.get('time'))  # read a 'Visit Date (month)' time without adding it to the result
    names = history_names(spec)
    if spec.get('id') not in frame or spec.get('time') not in frame:
        for n in names:
            out[n] = ''
        return out
    start = spec.get('mode', 'start') == 'start'
    key = _key(frame[spec['id']]).to_numpy()
    ti, _ = _time_index(frame, spec['time'])
    order = np.lexsort((np.nan_to_num(ti, nan=1e9), key))
    k = pd.Series(key[order])
    k = k.where(k.ne(''), pd.Series([f'__row{i}' for i in range(len(k))]))  # blank IDs are never linked
    g = k.groupby(k.to_numpy())

    def put(name, sorted_values):
        col = np.empty(len(frame), dtype=object)
        col[order] = np.asarray(sorted_values, dtype=object)
        out[name] = col

    fmt = lambda v: '' if v is None or (isinstance(v, float) and np.isnan(v)) else f'{v:.4g}'
    w = spec.get('word', 'term')
    for c in spec['lagged']:
        raw = pd.Series(_clean(frame[c]).to_numpy()[order])
        if start:
            put('Previous ' + c, raw.groupby(k.to_numpy()).shift(1).fillna(''))
        if c in spec.get('numeric', []):
            x = pd.Series(analyze.numbers(raw).to_numpy(float))
            cnt = x.notna().astype(float).groupby(k.to_numpy()).cumsum()
            tot = x.fillna(0).groupby(k.to_numpy()).cumsum()
            if start:
                before_n, before_t = cnt - x.notna(), tot - x.fillna(0)
                put(f'Average {c} before this {w}', (before_t / before_n.replace(0, np.nan)).map(fmt))
            else:
                put(f'{c} change since last {w}', (x - x.groupby(k.to_numpy()).shift(1)).map(fmt))
                put(f'Average {c} so far', (tot / cnt.replace(0, np.nan)).map(fmt))
        if c in spec.get('flags', {}):
            v = spec['flags'][c]
            hit = raw.eq(v).astype(int)
            n = hit.groupby(k.to_numpy()).cumsum() - (hit if start else 0)
            put(_flag_name(spec, w, c, v) + (f' before this {w}' if start else ''), n.astype(str))
    put(f'{w.capitalize()}s so far', (g.cumcount() + 1).astype(str))
    return out


def _number_words(col, up):
    """How a number column reads when it raises the risk: 'Lower GPA', 'Falling GPA since last term', 'More terms so far'."""
    m = re.fullmatch(r'(.+) change since last (\w+)', col)
    if m:
        return f"{'Rising' if up else 'Falling'} {m[1]} since last {m[2]}"
    if re.match(r'(terms|months|quarters|periods|years|times|visits|orders|tickets|logins|days)\b', col, re.I):
        return f"{'More' if up else 'Fewer'} {col[:1].lower() + col[1:]}"
    return f"{'Higher' if up else 'Lower'} {col}"


def _cap(t):
    return t[:1].upper() + t[1:]


def grade(a):
    if a >= 0.9:
        return 'Very strong', 'Almost too good. Make sure none of the columns it uses gives away the answer (for example a withdrawal date).'
    if a >= 0.8:
        return 'Strong', 'It picks out at-risk people well. Good for deciding who to contact first.'
    if a >= 0.7:
        return 'Good', 'Much better than guessing. Good for deciding who to contact first, not for judging one person.'
    if a >= 0.6:
        return 'Fair', 'Somewhat better than guessing. More columns about each row usually help.'
    return 'Weak', 'Not much better than guessing. These columns don\'t say much about this outcome.'


def build(frame, target, outcome, use, fairness=(), flag_top=20, history=None, timing='end', link=True):
    """history: {'id', 'time'} when rows are people-by-term. timing='start' uses only what is known
    before a term's grades exist (each changing column is taken from the person's previous term)."""
    if target not in frame:
        raise PredictError(f'There is no column called {target}.')
    history = history if history and history.get('id') in frame and history.get('time') in frame else None
    spec = None
    if history and (link or timing == 'start'):
        chosen = [c for c in use if c in frame and c != target]
        spec = history_spec(frame, history['id'], history['time'], chosen, 'start' if timing == 'start' else 'end')
        frame = with_history(frame, spec)
        added = history_names(spec)
        use = ([c for c in chosen if c not in spec['lagged']] if timing == 'start' else chosen) + added
    t = _clean(frame[target])
    known = t.ne('')
    data = frame[known]
    y = (t[known] == str(outcome)).to_numpy(float)
    n, pos = len(y), int(y.sum())
    if n < MIN_ROWS:
        raise PredictError(f'Only {n} rows have a {target} value; at least {MIN_ROWS} are needed to learn anything reliable.')
    if pos < 10 or n - pos < 10:
        raise PredictError(f'It needs at least 10 rows with {target} {outcome} and 10 without to learn from; this table has {pos} and {n - pos}.')
    use = [c for c in use if c in frame and c != target]
    if not use:
        raise PredictError('Pick at least one column to learn from.')
    design = Design(data, use)
    if not design.names:
        raise PredictError('None of the chosen columns has usable values.')
    X = design.matrix(data)
    l2 = max(1.0, X.shape[1] / 10)
    people = None
    if history:
        from .nextvalue import _key
        people = _key(data[history['id']]).to_numpy()
    f = folds_by_group(people, y) if people is not None else folds(y)
    oof = np.empty(n)
    fold_coefs = []
    for k in range(FOLDS):
        tr, te = f != k, f == k
        b0, b = fit_logistic(X[tr], y[tr], l2)
        oof[te] = prob(X[te], b0, b)
        fold_coefs.append(b)
    realistic = _realistic_test(data, X, y, l2, history, flag_top, design, fairness) if history else None
    b0, b = fit_logistic(X, y, l2)
    full = prob(X, b0, b)

    base = float(y.mean())
    a = auc(y, oof)
    order_ = np.argsort(-oof, kind='stable')
    def top(pct):
        m = max(1, int(round(n * pct / 100)))
        hit = y[order_[:m]]
        return {'percent': pct, 'rows': m, 'rate': float(hit.mean()), 'caught': float(hit.sum() / max(pos, 1)), 'lift': float(hit.mean() / base) if base else 0}
    cut_high = float(np.quantile(full, 1 - flag_top / 100)) if flag_top else 1.0
    cut_med = float(np.quantile(full, max(0.0, 1 - (flag_top + 30) / 100)))
    flagged_oof = oof >= np.quantile(oof, 1 - flag_top / 100)
    tp = int((flagged_oof & (y == 1)).sum()); fp = int((flagged_oof & (y == 0)).sum())
    calib = []
    qs = pd.qcut(pd.Series(oof).rank(method='first'), 10, labels=False)
    for g in range(10):
        m = (qs == g).to_numpy()
        if m.any():
            calib.append({'group': g + 1, 'predicted': float(oof[m].mean()), 'actual': float(y[m].mean()), 'rows': int(m.sum())})

    from .briefing import outcome_words, group_part, _note_binary
    _note_binary(data, [target] + [p['col'] for p in design.parts if p['kind'] == 'category'])
    what = outcome_words(target, outcome)[1]
    contrib = X * b  # per row, per design column (log-odds, relative to an average row)
    contrib = contrib - contrib.mean(axis=0)
    drivers = []
    for p in design.parts:
        idx = [i for i, o in enumerate(design.owner) if o == p['col']]
        imp = float(np.abs(contrib[:, idx].sum(axis=1)).mean())
        d = {'column': p['col'], 'kind': p['kind'], 'importance': imp}
        if p['kind'] == 'number':
            coef = float(b[idx[0]])
            d['direction'] = 'raises' if coef > 0 else 'lowers'
            spread = p['p90'] - p['p10']
            d['per_spread'] = float(math.exp(coef * spread / p['sd'])) if p['sd'] else 1.0
            risky, safe = (p['p90'], p['p10']) if coef > 0 else (p['p10'], p['p90'])
            times = d['per_spread'] if coef > 0 else (1 / d['per_spread'] if d['per_spread'] else 1.0)
            d['text'] = f"{_number_words(p['col'], coef > 0)}: higher risk"
            from .briefing import MONEY_HEAD
            from .smartclean import NOT_MONEY
            from .briefing import PERCENT_HEAD
            if MONEY_HEAD.search(p['col']) and not NOT_MONEY.search(p['col']):
                show = lambda v: f'${v:,.0f}' if abs(v) >= 1000 else f'${v:,.2f}'
            elif PERCENT_HEAD.search(p['col']) and 0 <= p['p10'] and p['p90'] <= 100:
                show = lambda v: f'{_num(v * 100 if p["p90"] <= 1 else v)}%'
            else:
                show = _num
            d['detail'] = f"{p['col']} {show(risky)} against {show(safe)}: about {times:.1f}× the risk"
            if p['flag']:
                fc = float(b[idx[1]])
                d['detail'] += f". If {p['col']} is missing, the risk goes {'up' if fc > 0 else 'down'}"
        else:
            levels = p['levels'][1:] + (['Other'] if p['other'] else [])
            effects = sorted(((lv, float(b[i])) for lv, i in zip(levels, idx)), key=lambda e: -abs(e[1]))
            d['levels'] = [{'level': lv, 'odds': float(math.exp(e)), 'direction': 'raises' if e > 0 else 'lowers'} for lv, e in effects[:6]]
            effects = [x for x in effects if x[0] not in ('(blank)', 'Other')] or effects
            d['levels'] = [l for l in d['levels'] if l['level'] not in ('(blank)', 'Other')]
            if effects:
                raising = [x for x in effects if x[1] > 0]
                ref = group_part(p['col'], p['ref'])
                if raising:  # what raises the risk is what people act on
                    lv, e = raising[0]
                    d['top_level'] = lv
                    d['text'] = f"{_cap(group_part(p['col'], lv))}: higher risk"
                    d['detail'] = f"about {math.exp(e):.1f}× the risk of “{ref}”"
                else:  # everything else is lower: the comparison group itself is the risky one
                    lv, e = effects[0]
                    d['top_level'] = p['ref']
                    d['text'] = f"{_cap(ref)}: higher risk"
                    d['detail'] = f"about {math.exp(-e):.1f}× the risk of “{group_part(p['col'], lv)}”"
            else:
                d['text'] = p['col']; d['detail'] = ''
        drivers.append(d)
    drivers.sort(key=lambda d: -d['importance'])
    total = sum(d['importance'] for d in drivers) or 1
    for d in drivers:
        d['share'] = d['importance'] / total
        # does the direction hold up when it learns from different parts of the data?
        idx = [i for i, o in enumerate(design.owner) if o == d['column']]
        main = idx[0] if d['kind'] == 'number' else max(idx, key=lambda i: abs(b[i]))
        signs = [np.sign(fc[main]) for fc in fold_coefs]
        steady = all(sg == np.sign(b[main]) for sg in signs) and b[main] != 0
        d['weak'] = bool(d['share'] < 0.04 or not steady)
        if d['weak']:
            d['detail'] = (d.get('detail', '') + ' · small effect: could be chance, don\'t read much into it').lstrip(' ·')

    fair = []
    flagged_full = oof >= np.quantile(oof, 1 - flag_top / 100)
    for col in fairness:
        if col not in data:
            continue
        v = _clean(data[col]).replace('', '(blank)').to_numpy()
        rows = []
        for g, cnt in pd.Series(v).value_counts().items():
            if cnt < 20:
                continue
            m = v == g
            yp = y[m]
            rows.append({'group': str(g), 'rows': int(m.sum()), 'actual': float(yp.mean()), 'predicted': float(oof[m].mean()),
                         'flagged': float(flagged_full[m].mean()),
                         'caught': float((flagged_full[m] & (yp == 1)).sum() / yp.sum()) if yp.sum() else None,
                         'false_alarm': float((flagged_full[m] & (yp == 0)).sum() / (len(yp) - yp.sum())) if len(yp) - yp.sum() else None})
        notes = []
        caught = [r for r in rows if r['caught'] is not None and r['actual'] * r['rows'] >= 10]
        if len(caught) >= 2:
            hi, lo = max(caught, key=lambda r: r['caught']), min(caught, key=lambda r: r['caught'])
            if hi['caught'] - lo['caught'] > 0.15:
                notes.append(f"Among rows that really had the outcome, the model flags {hi['caught']:.0%} of {hi['group']} but only {lo['caught']:.0%} of {lo['group']}. Outreach based on it would miss more of {lo['group']}.")
        for r in rows:
            if r['rows'] >= 50 and abs(r['predicted'] - r['actual']) > 0.05:
                notes.append(f"For {r['group']} the average predicted chance ({r['predicted']:.0%}) is off from what happened ({r['actual']:.0%}).")
        small = sum(1 for g, c in pd.Series(v).value_counts().items() if c < 20)
        if small:
            notes.append(f'{small} group(s) with fewer than 20 rows are not shown: too small to judge.')
        fair.append({'column': col, 'groups': rows, 'notes': notes, 'in_model': col in use})

    caveats = [
        'It shows what often goes together in the past, not what causes it. Something that raises the chance is a reason to look closer, not proof.',
        'Use it to decide who to help first. Never use it to say no to someone.',
    ]
    if n < 500 or min(pos, n - pos) < 50:
        caveats.insert(0, f'There isn\'t much data ({n:,} rows, only {pos:,} with the outcome), so treat the numbers as rough.')
    if a >= 0.9:
        caveats.insert(0, grade(a)[1])
    used_sensitive = [c for c in use if SENSITIVE.search(c)]
    if used_sensitive:
        caveats.append(f"It is using personal details ({', '.join(used_sensitive)}). Its guesses will partly depend on which group someone is in, so check the fairness table.")
    if not fairness:
        caveats.append('Fairness hasn\'t been checked yet. In step 2, open the fairness check and pick groups such as gender or age.')

    label, advice = grade(a)
    model = {'target': target, 'outcome': str(outcome), 'use': use, 'design': design, 'b0': float(b0), 'b': b,
             'cut_high': cut_high, 'cut_med': cut_med, 'flag_top': flag_top, 'history': spec}
    report = {
        'target': target, 'outcome': str(outcome), 'rows': n, 'positives': pos, 'base_rate': base,
        'unknown_rows': int((~known).sum()), 'auc': a, 'grade': label, 'advice': advice,
        'top': [top(10), top(20), top(30)], 'flag_top': flag_top,
        'confusion': {'flagged': tp + fp, 'right': tp, 'false_alarms': fp, 'missed': pos - tp},
        'calibration': calib, 'drivers': drivers, 'fairness': fair, 'caveats': caveats,
        'columns_used': use, 'inputs': len(design.names),
        'realistic': realistic, 'timing': 'start' if spec and spec['mode'] == 'start' else 'end', 'lagged': spec['lagged'] if spec else [],
        'linked': {'id': spec['id'], 'added': history_names(spec)} if spec else None,
        'people': int(len(pd.unique(people))) if people is not None else None, 'history': bool(history),
    }
    if realistic and realistic['caught'] is not None and top(flag_top)['caught'] - realistic['caught'] > 0.05:
        caveats.insert(0, f"Predicting a period it hasn't seen is harder: for {realistic['term']} its list found "
                          f"{realistic['caught']:.0%}, not {top(flag_top)['caught']:.0%}. Expect about {realistic['caught']:.0%} in real use.")
    if realistic and realistic['misses']:
        m = realistic['misses'][0]
        caveats.insert(0, f"Some groups changed in a way it couldn't see coming: for {m['group']} it said "
                          f"{m['predicted']:.0%} in {realistic['term']}, but it was really {m['actual']:.0%}. Don't fully trust its numbers for that group.")
    if realistic and abs(realistic['actual_rate'] - realistic['predicted_rate']) >= 0.03:
        low = realistic['actual_rate'] > realistic['predicted_rate']
        caveats.insert(0, f"For {realistic['term']} it said {realistic['predicted_rate']:.0%} would have {what}; it was really {realistic['actual_rate']:.0%}. "
                          f"Its percentages may be a bit {'low' if low else 'high'}. Trust the order of its list more than the exact %.")
    return model, report


def _realistic_test(data, X, y, l2, history, flag_top, design, fairness):
    """Learn from earlier terms only and predict the latest finished term, as if it were the future."""
    ti, labels = _time_index(data, history['time'])
    if np.all(np.isnan(ti)):
        return None
    last = np.nanmax(ti)
    tr, te = ti < last, ti == last
    if tr.sum() < MIN_ROWS or te.sum() < 30 or y[te].sum() < 5 or y[tr].sum() < 10:
        return None
    b0, b = fit_logistic(X[tr], y[tr], l2)
    s = prob(X[te], b0, b)
    yt = y[te]
    m = max(1, int(round(len(yt) * flag_top / 100)))
    o = np.argsort(-s, kind='stable')
    caught = float(yt[o[:m]].sum() / yt.sum()) if yt.sum() else None
    rate = float(yt.mean())
    misses = []
    cols = [p['col'] for p in design.parts if p['kind'] == 'category'] + [c for c in fairness if c in data]
    for col in dict.fromkeys(cols):
        v = _clean(data[col]).to_numpy()[te]
        for g in pd.unique(v):
            sel = v == g
            if sel.sum() < 30 or g == '':
                continue
            pr, ac = float(s[sel].mean()), float(yt[sel].mean())
            se = math.sqrt(max(ac * (1 - ac), 0.01) / sel.sum())
            extra = (ac - pr) - (rate - float(s.mean()))  # beyond the miss everyone shares
            if abs(extra) >= 0.05 and abs(extra) / se >= 2:
                from .briefing import group_part
                misses.append({'group': group_part(col, g), 'rows': int(sel.sum()), 'predicted': pr, 'actual': ac})
    misses.sort(key=lambda x: -abs(x['actual'] - x['predicted']))
    return {'term': labels[int(last)], 'learned_from': f"{labels[0]} – {labels[int(last) - 1]}", 'rows': int(te.sum()),
            'auc': auc(yt, s), 'caught': caught, 'lift': (caught / (flag_top / 100)) if caught is not None else None,
            'predicted_rate': float(s.mean()), 'actual_rate': rate, 'misses': misses[:4]}


def _num(v):
    return f'{v:,.2f}'.rstrip('0').rstrip('.') if abs(v) < 1000 else f'{v:,.0f}'


def score(model, frame, reasons=3, full=None):
    """Chance (%), level and the main reasons for each row of frame (full: the whole table, for history)."""
    if model.get('history'):
        frame = with_history(full if full is not None else frame, model['history']).loc[frame.index]
    d = model['design']
    X = d.matrix(frame)
    p = prob(X, model['b0'], model['b'])
    contrib = X * model['b']
    # reasons: per original column, how much this row's value raises the chance vs a typical row
    names = [pt['col'] for pt in d.parts]
    per = np.zeros((len(frame), len(names)))
    centre = np.zeros(len(d.names))
    i = 0
    for k, pt in enumerate(d.parts):
        idx = [j for j, o in enumerate(d.owner) if o == pt['col']]
        per[:, k] = contrib[:, idx].sum(axis=1)
    if len(frame):
        # typical row: numbers at their average (0 after scaling), categories at the reference level
        per = per - np.median(per, axis=0)
    level = np.where(p >= model['cut_high'], 'High', np.where(p >= model['cut_med'], 'Medium', 'Low'))
    why = []
    vals = {pt['col']: (frame[pt['col']].map(text).str.strip() if pt['col'] in frame else pd.Series('', index=frame.index)).to_numpy() for pt in d.parts}
    for r in range(len(frame)):
        order_ = np.argsort(-per[r])[:reasons]
        parts = []
        for k in order_:
            if per[r, k] <= 0.15:
                break
            pt = d.parts[k]
            v = vals[pt['col']][r]
            if pt['kind'] == 'number':
                parts.append(f"{pt['col']} {v if v else 'blank'} (typical {_num(pt['median'])})")
            else:
                parts.append(f"{pt['col']}: {v or 'blank'}")
        why.append('; '.join(parts))
    return pd.DataFrame({'chance': np.round(p * 100, 1), 'level': level, 'reasons': why}, index=frame.index)


# ----------------------------------------------------------------------------- forecasting
MONTH_NAMES = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']


def _next_calendar(labels, h):
    """Next labels for quarters (2025 Q3 -> 2025 Q4) and months (2025-09 -> 2025-10, Sep-2025 -> Oct-2025), in the same style."""
    last = str(labels[-1]).strip()
    q = re.fullmatch(r'((?:19|20)\d{2})(\s*[-/ ]?\s*)[Qq]([1-4])', last) or re.fullmatch(r'[Qq]([1-4])(\s*[-/ ]?\s*)((?:19|20)\d{2})', last)
    if q:
        year_first = last[0].isdigit()
        y, sep, n = (int(q[1]), q[2], int(q[3])) if year_first else (int(q[3]), q[2], int(q[1]))
        out = []
        for _ in range(h):
            y, n = (y + 1, 1) if n == 4 else (y, n + 1)
            out.append(f'{y}{sep}Q{n}' if year_first else f'Q{n}{sep}{y}')
        return out
    m = re.fullmatch(r'((?:19|20)\d{2})-(\d{1,2})', last)
    w = re.fullmatch(r'([A-Za-z]{3})[a-z]*\.?([\s\-/]+)((?:19|20)\d{2})', last)
    if m or w and w[1].title() in MONTH_NAMES:
        y, mo = (int(m[1]), int(m[2])) if m else (int(w[3]), MONTH_NAMES.index(w[1].title()) + 1)
        out = []
        for _ in range(h):
            y, mo = (y + 1, 1) if mo == 12 else (y, mo + 1)
            out.append(f'{y}-{mo:02d}' if m else f'{MONTH_NAMES[mo - 1]}{w[2]}{y}')
        return out
    return None


def next_labels(labels, h):
    keys = [analyze.term_key(l) for l in labels]
    last = labels[-1]
    calendar = _next_calendar(labels, h)
    if calendar:
        return calendar
    if all(keys):
        m = re.fullmatch(r'((?:19|20)\d{2})(\d0)', str(last).strip())
        if m:  # Banner-style codes
            sufs = sorted({k[1] for k in keys})
            year, suf = int(m[1]), int(m[2])
            out = []
            for _ in range(h):
                i = sufs.index(suf) if suf in sufs else len(sufs) - 1
                if i + 1 < len(sufs):
                    suf = sufs[i + 1]
                else:
                    year, suf = year + 1, sufs[0]
                out.append(f'{year}{suf}')
            return out
        seasons = sorted({k[1] for k in keys})
        names = {}
        for l, k in zip(labels, keys):
            word = re.search(r'[A-Za-z]+', str(l))
            names.setdefault(k[1], word[0] if word else '')
        year, s = keys[-1]
        season_first = bool(re.match(r'\s*[A-Za-z]', str(last)))
        out = []
        for _ in range(h):
            i = seasons.index(s)
            if i + 1 < len(seasons):
                s = seasons[i + 1]
            else:
                year, s = year + 1, seasons[0]
            out.append(f'{names[s]} {year}' if season_first else f'{year} {names[s]}')
        return out
    try:
        nums = [float(l) for l in labels]
        step = nums[-1] - nums[-2] if len(nums) > 1 else 1
        nxt = [nums[-1] + step * (i + 1) for i in range(h)]
        return [str(int(v)) if float(v).is_integer() else f'{v:g}' for v in nxt]
    except ValueError:
        return [f'Next {i + 1}' for i in range(h)]


def _season_of(labels):
    keys = [analyze.term_key(l) for l in labels]
    if all(keys) and len({k[1] for k in keys}) > 1:
        return [k[1] for k in keys]
    return None


def _one_step(values, seasons, phi=0.8):
    """Forecast the next value from history: damped trend, compared like-for-like season."""
    vals = [v for v in values]
    if seasons is not None:
        s_next = seasons[-1]
        cycle = sorted(set(seasons))
        s_next = cycle[(cycle.index(seasons[-1]) + 1) % len(cycle)]
        same = [v for v, s in zip(vals, seasons) if s == s_next and v is not None]
        if len(same) >= 2:
            diffs = np.diff(same[-4:])
            return same[-1] + phi * float(np.mean(diffs))
        if len(same) == 1:
            return same[0]
    clean = [v for v in vals if v is not None]
    if len(clean) >= 2:
        return clean[-1] + phi * float(np.mean(np.diff(clean[-4:])))
    return clean[-1] if clean else None


def forecast(summary, horizon=2):
    labels = summary['groups']
    if summary.get('kind') != 'time' or len(labels) < 3:
        raise PredictError('A forecast needs at least three periods (months, quarters, terms or dates) in time order.')
    horizon = max(1, min(int(horizon), 4))
    seasons = _season_of(labels)
    future = next_labels(labels, horizon)
    fut_seasons = None
    if seasons is not None:
        fut_seasons = [analyze.term_key(l)[1] if analyze.term_key(l) else None for l in future]
    out = []
    for s in summary['series']:
        vals = [None if v is None or (isinstance(v, float) and math.isnan(v)) else float(v) for v in s['values']]
        errs = []
        for i in range(3, len(vals)):
            if vals[i] is None:
                continue
            guess = _one_step(vals[:i], seasons[:i] if seasons else None)
            if guess is not None:
                errs.append((guess - vals[i], abs(vals[i])))
        hist, hs = list(vals), list(seasons) if seasons else None
        preds = []
        for k in range(horizon):
            g = _one_step(hist, hs)
            preds.append(g)
            hist.append(g)
            if hs is not None:
                hs.append(fut_seasons[k])
        rmse = math.sqrt(sum(e * e for e, _ in errs) / len(errs)) if errs else None
        scale = [abs(p) for p in preds if p is not None]
        if rmse is None:
            rmse = 0.1 * (sum(scale) / len(scale)) if scale else 0
        lo = [None if p is None else p - 1.28 * rmse * math.sqrt(k + 1) for k, p in enumerate(preds)]
        hi = [None if p is None else p + 1.28 * rmse * math.sqrt(k + 1) for k, p in enumerate(preds)]
        if summary['spec'].get('measure') in ('count', 'distinct', 'share', 'sum') or all(v is None or v >= 0 for v in vals):
            lo = [None if v is None else max(0.0, v) for v in lo]
        pct = [abs(e) / a for e, a in errs if a]
        out.append({'name': s['name'], 'values': [None if p is None else round(p, 4) for p in preds],
                    'lo': [None if v is None else round(v, 4) for v in lo], 'hi': [None if v is None else round(v, 4) for v in hi],
                    'typical_error_pct': round(100 * float(np.median(pct)), 1) if pct else None, 'checked': len(errs)})
    from .briefing import period_word
    unit = period_word(labels)
    one = {'terms': 'term', 'months': 'month', 'quarters': 'quarter'}.get(unit, 'period')
    example = {'term': ' (Fall from past Falls)', 'month': ' (December from past Decembers)', 'quarter': ' (Q4 from past Q4s)'}.get(one, '')
    note = (f'Each future {one} is based on the same {one} in earlier years{example}, adjusted for the recent trend.' if seasons else
            'Based on the recent trend, leaning toward the latest value.')
    note += f' The shaded band is where about 8 in 10 results landed when this was tested on past {unit}.'
    return {'labels': future, 'series': out, 'note': note, 'seasonal': bool(seasons)}
