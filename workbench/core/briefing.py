"""Automatic briefing for any table: what's in it, what's changing, which groups to watch, what to do.

``detect`` finds the roles (time column such as Term, outcomes such as Retained = No, measures such
as GPA, and groups such as Major or Level); the person can change any of them. ``build`` then:

* follows every measure over time (with a projection for the next period),
* finds populations (one group, or two groups combined) that are clearly worse than average, or
  that are getting worse term after term, and projects where they're heading,
* writes each finding in plain language with what it means and what to do next.

Only rows, counts and averages are used; nothing is uploaded and nothing about a person is inferred.
"""
import math
import re
import numpy as np
import pandas as pd
from . import analyze, predict
from .text import texts

GOOD_HIGH = re.compile(r'gpa|grade|score|credit|hour|attend|pass|award|complet|persist|retain|income|revenue|sales|satisf|enroll', re.I)
BAD_HIGH = re.compile(r'absen|hold|debt|balance|late|fail|drop|withdr|cost|complain|error|defect|incident|days?\s*out', re.I)
POSITIVE = re.compile(r'^(y|yes|true|1|retained|returned|pass|passed|complete|completed|graduated|enrolled|active)$', re.I)
NEGATIVE = re.compile(r'^(n|no|false|0|not\b)|not |drop|withdr|left|stop|fail|lost|inactive', re.I)
MAX_GROUPS = 8
MAX_POPULATIONS = 12
EXCLUDE = ('Source file', 'Source sheet')

YES = re.compile(r'^(y|yes|true|t|1)$', re.I)
NO = re.compile(r'^(n|no|false|f|0)$', re.I)
PERCENT_HEAD = re.compile(r'\brate\b|%|percent|\bpct\b|\bapr\b|\byield\b|utili[sz]ation|margin', re.I)
MONEY_HEAD = re.compile(r'amount|\bamt\b|price|cost|salary|wage|income|balance|charge|billed|paid|payment|premium|revenue|fee|mrr|arr|spend|sales|\$', re.I)
MONTH_NAMES = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']


def _lower(text):
    """'Readmitted within 30 days' -> 'readmitted within 30 days'; acronyms (DFW, EMEA) keep their capitals."""
    return ' '.join(w if (w.isupper() and len(w) > 1) or re.search(r'\d', w) else w.lower() for w in str(text).split())


def _cap(text):
    return text[:1].upper() + text[1:]


def nice(label):
    """Time labels for reading: 2025-10 -> Oct 2025, 2025-Q2 -> 2025 Q2. Others as they are."""
    l = str(label)
    m = re.fullmatch(r'((?:19|20)\d{2})-(\d{1,2})', l)
    if m and 1 <= int(m[2]) <= 12:
        return f'{MONTH_NAMES[int(m[2]) - 1]} {m[1]}'
    m = re.fullmatch(r'((?:19|20)\d{2})\s*-?\s*[Qq]([1-4])', l)
    if m:
        return f'{m[1]} Q{m[2]}'
    m = re.fullmatch(r'([A-Za-z]{3,9})\.?[\-/]((?:19|20)\d{2})', l)  # May-2021
    if m:
        return f'{m[1]} {m[2]}'
    return l


import threading
_LOCAL = threading.local()  # what this request worked out; requests run side by side
_SEEN = {}  # last answer from any request, for callers that only have a column name (exports, menus)


def _is_binary(col):
    """True when the column (by name) holds only yes/no answers, so 'N' reads as 'no' (and Grade N stays Grade N)."""
    mine = getattr(_LOCAL, 'binary', None)
    if mine is not None and col in mine:
        return mine[col]
    return _SEEN.get(col, False)


YESNO = {'y', 'n', 'yes', 'no', 'true', 'false', 't', 'f', '0', '1'}


def _note_binary(frame, cols):
    for c in cols:
        if c in frame.columns:
            vals = set(_vals(frame, c).str.casefold().unique()) - {''}
            yes = bool(vals) and vals <= YESNO
            if getattr(_LOCAL, 'binary', None) is None:
                _LOCAL.binary = {}
            _LOCAL.binary[c] = _SEEN[c] = yes


def outcome_words(col, val):
    """(label, phrase) for an outcome: Readmitted = Y -> ('Readmitted', 'readmitted'); Retained = No ->
    ('Not retained', 'not retained'); Status = Denied -> ('Status: Denied', 'with Status Denied')."""
    binary = _is_binary(col)
    col, val = str(col).strip(), str(val).strip()
    if binary and YES.match(val):
        return col, _lower(col)
    if binary and NO.match(val):
        return 'Not ' + _lower(col), 'not ' + _lower(col)
    return f'{col}: {val}', f'with {col} {val}'


def group_part(col, val):
    """How one group reads: Overtime = Yes -> 'Overtime'; In Network = N -> 'Not in network'; Grade = D -> 'Grade D';
    Dx Description = Heart failure -> 'Heart failure (Dx Description)'."""
    binary = _is_binary(col)
    col, val = str(col).strip(), str(val).strip().replace('_', ' ')
    if val in ('(blank)', ''):
        return 'No ' + _lower(col)
    if binary and YES.match(val):
        words = col.split()
        status = words and (words[0].casefold() in ('in', 'on', 'at', 'is', 'was', 'has', 'had', 'active', 'eligible', 'prime', 'first')
                            or words[-1].casefold().endswith(('ed', 'er', 'ing', 'ble', 'ive')))
        return _cap(_lower(col)) if status else 'With ' + _lower(col)  # Hold = Yes -> 'With hold'; Defaulted, Prime Member stay as they are
    if binary and NO.match(val):
        first = col.split()[0].casefold() if col.split() else ''
        return ('Not ' if first in ('in', 'on', 'at', 'is', 'was', 'has', 'had', 'active', 'eligible') else 'No ') + _lower(col)
    code = bool(re.fullmatch(r'[A-Z0-9][A-Z0-9.\-/]{1,11}', val)) and any(ch.isdigit() for ch in val)  # G43.909, CO-16
    if re.fullmatch(r'[\d.,%$ -]+', val) or len(val) <= 3 or val.isupper() and len(val) <= 6 or code:
        return f'{col} {val}'  # Grade D, Origin Hub DFW, Qty 2
    return f'{val} ({col})'


GLOSSARY = [
    ('Overall', 'The number for everyone together. Each group is compared with it.'),
    ('1.5×', 'The group has it 1.5 times as often as everyone overall.'),
    ('Getting worse / better', 'The direction over several periods in a row, not one good or bad period.'),
    ('Best guess', 'Where the number will probably land next if nothing changes. The range shows how sure it is: wider means less sure.'),
    ('New problem', 'A group that used to be in line with everyone else and has slipped recently.'),
    ('Where to look, not why', 'A group standing out tells you where to look first. It does not explain the cause, and it is never a reason to treat one person differently.'),
]


_GONE = None


def _vals(frame, c):
    """The column as trimmed text, with placeholders (N/A, NULL, -) read as blank. Remembered for the table being
    read in this request: the briefing asks for the same column many times."""
    global _GONE
    if not len(frame):
        return pd.Series([], dtype=object, index=frame.index)
    memo = getattr(_LOCAL, 'vals', None)
    if memo is None or memo[0]() is not frame or memo[1] != frame.shape:
        import weakref
        try:
            memo = _LOCAL.vals = (weakref.ref(frame), frame.shape, {})
        except TypeError:
            memo = (lambda: frame, frame.shape, {})
    if c in memo[2]:
        return memo[2][c]
    if _GONE is None:
        from .smartclean import PLACEHOLDERS
        _GONE = {w for p in PLACEHOLDERS for w in (p, p.upper(), p.title(), p.capitalize())}
    from .text import stripped
    v = stripped(frame[c])
    gone = v.isin(_GONE)
    out = v.mask(gone, '') if gone.any() else v
    memo[2][c] = out
    return out


def _idlike(c):
    return bool(predict.IDLIKE.search(str(c))) or c in EXCLUDE


NOUNS = {'pt': 'patients', 'mrn': 'patients', 'patient': 'patients', 'tracking': 'shipments', 'shipment': 'shipments',
         'parcel': 'parcels', 'package': 'packages', 'person': 'people', 'staff': 'staff', 'emp': 'employees', 'acct': 'accounts',
         'txn': 'transactions', 'sku': 'products', 'upc': 'products', 'npi': 'providers', 'policy': 'policies', 'case': 'cases'}


def noun_for(frame):
    """What one row is about, in plain words: students, patients, orders, accounts… (from the ID column), else records."""
    if any(re.search(r'student|l#|lnumber|enroll|gpa', str(c), re.I) for c in frame.columns):
        return 'students'
    for c in frame.columns:
        m = re.fullmatch(r'\s*([A-Za-z]+)(?:[\s_\-]*(?:id|#|number|no\.?|num|identifier|key))?\s*', str(c), re.I)
        if not m or not re.search(r'(id|#|number|no\.?|num|identifier|key)\s*$', str(c), re.I) and str(c).strip().casefold() not in ('encounter', 'visit', 'order', 'claim', 'account', 'ticket', 'case', 'invoice', 'transaction'):
            continue
        word = m.group(1).casefold()
        if word in ('id', 'record', 'row'):
            return 'records'
        if word in NOUNS:
            return NOUNS[word]
        return word if word.endswith('s') else word + ('es' if word.endswith(('ch', 'sh', 'x')) else 's')
    return 'records'


def singular(noun):
    """patients -> patient, addresses -> address, records -> record."""
    if noun.endswith(('ches', 'shes', 'xes', 'sses')):
        return noun[:-2]
    return noun[:-1] if noun.endswith('s') and not noun.endswith('ss') else noun


def period_word(labels):
    """'terms', 'quarters', 'months' or 'periods', from what the time labels look like."""
    ls = [str(l).strip().casefold() for l in labels]
    if ls and all(re.search(r'q[1-4]', l) for l in ls):
        return 'quarters'
    if ls and all(re.fullmatch(r'(19|20)\d{2}-\d{1,2}|[a-z]{3,9}\.?[\s\-/]+(19|20)\d{2}', l) and not re.match(r'(spring|summer|fall|winter|autumn)', l) for l in ls):
        return 'months'
    if ls and all(analyze.term_key(l) for l in ls):
        return 'terms'
    return 'periods'


def with_time(frame, time):
    """The frame with its time column present: 'Visit Date (month)' is added from Visit Date when asked for."""
    if not time or time in frame.columns:
        return frame
    v = time_values(frame, time)
    return frame if v is None else frame.assign(**{time: v.to_numpy()})


def span_label(a, b):
    """'Jul to Sep 2025' (one year), 'Nov 2024 to Jan 2025' (two)."""
    a, b = nice(a), nice(b)
    m1, m2 = re.fullmatch(r'(\w+) ((?:19|20)\d\d)', a), re.fullmatch(r'(\w+) ((?:19|20)\d\d)', b)
    if m1 and m2 and m1[2] == m2[2]:
        return f'{m1[1]} to {b}'
    m1, m2 = re.fullmatch(r'((?:19|20)\d\d) (Q\d)', a), re.fullmatch(r'((?:19|20)\d\d) (Q\d)', b)
    if m1 and m2 and m1[1] == m2[1]:
        return f'{m1[2]} to {m2[2]} {m1[1]}'
    return f'{a} to {b}'


def _canonical_time(v):
    """One spelling per period: '2025-Q2', '2025 Q2' and 'Q2 2025' become '2025 Q2'; 'Jan 2025' and '2025-01' become
    '2025-01'. Left as it is when every period is already written one way."""
    u = [x for x in pd.unique(v) if x]
    keys = {x: analyze.term_key(x) for x in u}
    if not u or not all(keys.values()):
        return v
    spellings = {}
    for x, k in keys.items():
        spellings.setdefault(k, set()).add(x)
    if all(len(s) == 1 for s in spellings.values()):
        return v
    seasons = {0: 'Winter', 1: 'Spring', 2: 'Summer', 3: 'Fall'}
    counts = v.value_counts()
    def canon(x):
        y, n = keys[x]
        low = x.casefold()
        if re.search(r'q[1-4]', low):
            return f'{y} Q{n}'
        if re.search(r'(19|20)\d{2}-\d{1,2}$', low) or re.search(r'jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec', low):
            return f'{y}-{n:02d}'
        if re.search(r'winter|spring|summer|fall|autumn|sp|su|fa', low) and n in seasons:
            return f'{seasons[n]} {y}'
        return max(spellings[keys[x]], key=lambda s: counts.get(s, 0))
    return v.map({x: canon(x) for x in u}).fillna('')


def time_values(frame, time):
    """The time labels for each row: a column as it is, or 'Visit Date (month)' = that date column's month (2025-01)."""
    if time in frame.columns:
        return _canonical_time(_vals(frame, time))
    base = str(time)[:-len(' (month)')] if str(time).endswith(' (month)') else None
    if base in frame.columns:
        d = pd.to_datetime(_vals(frame, base).replace('', None), errors='coerce', format='mixed')
        return d.dt.strftime('%Y-%m').fillna('')
    return None


NOT_TIMELINE = re.compile(r'birth|\bdob\b|hire|since|start|opened|expir|joined|signup|sign.?up|admit', re.I)


def _date_columns(frame, info, n):
    """Date columns worth following month by month: when things happened (order, discharge, service), not birthdays
    or start dates. The most recent, tightest-spanning one comes first."""
    found = []
    for c in frame.columns:
        if info[c]['distinct'] <= 80 or info[c]['filled'] < 0.5 * n or _idlike(c) or NOT_TIMELINE.search(str(c)):
            continue
        sample = pd.Series(info[c]['sample'][:300])
        if not sample.str.contains(r'\d{4}|\d{1,2}/\d{1,2}/\d{2}').mean() >= 0.9:
            continue
        d = pd.to_datetime(sample, errors='coerce', format='mixed')
        if d.notna().mean() < 0.9 or d.dt.to_period('M').nunique() < 3:
            continue
        span = (d.max() - d.min()).days / 365.25
        if span > 15:  # decades of dates are birthdays or history, not a reporting period
            continue
        found.append((-d.max().value, span, f'{c} (month)'))
    return [c for _, _, c in sorted(found)]


def _useful_groups(frame, opts, outcomes, labels):
    """Drop groups that only restate an outcome (Loan Status = Charged Off is the default itself, not a finding) and
    the second spelling of a group said twice (Principal Dx I50.9 and Dx Description Heart failure)."""
    vals = {c: _vals(frame, c) for c in opts}
    keep = []
    for c in opts:
        restates = False
        for o in outcomes:
            y = _vals(frame, o['column'])
            known = y.ne('')
            if known.sum() < 20:
                continue
            rate = (y[known] == o['value']).groupby(vals[c][known]).mean()
            size = vals[c][known].value_counts()
            pure = size[rate.reindex(size.index).isin([0.0, 1.0])].sum()
            if pure >= 0.95 * known.sum() and rate.nunique() > 1:
                restates = True
        if not restates:
            keep.append(c)
    out = []
    for c in keep:
        twin = next((d for d in out if vals[c].nunique() == vals[d].nunique()
                     and pd.DataFrame({'a': vals[c], 'b': vals[d]}).drop_duplicates().shape[0] == vals[c].nunique()), None)
        if twin is None:
            out.append(c)
        elif labels.get(twin) in ('medcode', 'code') and labels.get(c) not in ('medcode', 'code'):
            out[out.index(twin)] = c  # keep the readable one: 'Heart failure' rather than 'I50.9'
    return out


_DETECTED = {}


def detect(frame, setup=None):
    """Roles and the choices for each. setup may hold time, outcomes [{column, value}], measures, groups.
    Remembered for the same table object, so Predict, Next value and Insights don't each work it out again."""
    import json
    import weakref
    if not len(frame):
        return {'time': None, 'time_options': [], 'outcomes': [], 'outcome_options': [], 'measures': [], 'measure_options': [],
                'groups': [], 'group_options': [], 'noun': 'rows', 'rows': 0}
    try:  # the same table edited in place (a cleaned column) must be read again
        step = max(1, len(frame) // 4000)  # every nth row: fast on big tables, still sees a cleaned column
        stamp = (frame.shape, tuple(frame.columns), int(pd.util.hash_pandas_object(frame.iloc[::step], index=False).sum()))
    except Exception:
        stamp = (frame.shape, tuple(frame.columns))
    key = json.dumps(setup or {}, sort_keys=True, default=str)
    hit = _DETECTED.get(id(frame))
    if hit and hit[0]() is frame and hit[1] == key and hit[2] == stamp:
        import copy
        return copy.deepcopy(hit[3])
    out = _detect(frame, setup)
    if len(_DETECTED) > 16:
        _DETECTED.clear()
    try:
        _DETECTED[id(frame)] = (weakref.ref(frame), key, stamp, out)
    except TypeError:
        pass
    return out


def _detect(frame, setup=None):
    setup = setup or {}
    cols, n = list(frame.columns), len(frame)
    info = {}
    for c in cols:
        v = _vals(frame, c)
        filled = v[v.ne('')]
        info[c] = {'filled': int(len(filled)), 'distinct': int(filled.nunique()), 'sample': filled.unique()[:300]}
    times = [c for c in cols if 3 <= info[c]['distinct'] <= 80 and info[c]['filled'] >= 0.5 * n and not _idlike(c)
             and analyze.order(info[c]['sample'])[1] == 'time']
    times.sort(key=lambda c: not re.search(r'term|semester|session|period|quarter|year|month|date', c, re.I))
    times += _date_columns(frame, info, n)  # daily dates are followed month by month
    valid = lambda t: t in cols or str(t).endswith(' (month)') and str(t)[:-8] in cols
    time = setup['time'] if valid(setup.get('time')) else (None if 'time' in setup else (times[0] if times else None))
    time_base = str(time)[:-8] if time and str(time).endswith(' (month)') else time

    targets = [t for t in predict.targets(frame) if t['name'] != time_base and not _idlike(t['name'])]
    tv = time_values(frame, time) if time else None
    if tv is not None and tv.ne('').any():
        latest = analyze.order(tv[tv.ne('')].unique())[0][-1]
        for t in targets:
            # a yes/no column whose answers are missing mostly in the latest period is an outcome not known yet
            blank = _vals(frame, t['name']).eq('')
            if not t['likely'] and len(t['values']) == 2 and blank.sum() >= 10 and (tv[blank] == latest).mean() >= 0.8:
                t['likely'] = True
    def risk_value(t):
        guess = predict.default_outcome(t)
        total = sum(v['rows'] for v in t['values'])
        rows = next(v['rows'] for v in t['values'] if v['value'] == guess)
        if predict.BAD_EVENT.search(t['name']) and re.fullmatch(r'y|yes|true|t|1', guess, re.I):
            return guess  # Churned = Yes even when most churned (a sample, a bad year)
        return guess if rows <= 0.5 * total else min(t['values'], key=lambda v: v['rows'])['value']
    outcome_opts = [{'column': t['name'], 'values': [v['value'] for v in t['values']], 'default': risk_value(t), 'likely': t['likely']} for t in targets]
    if 'outcomes' in setup:
        outcomes = [{'column': o['column'], 'value': str(o['value']), **({'good': o['good']} if o.get('good') in ('low', 'high') else {})}
                    for o in setup['outcomes'] if o.get('column') in cols]
    else:
        # yes/no outcomes first (Readmitted, Returned, Churned); a many-valued column only if nothing else fits, and
        # never one that is mostly blank (a 'Return Reason' is only filled in when the outcome happened)
        fill = {t['name']: 1 - t['blank'] / max(1, n) for t in targets}
        likely = [o for o in outcome_opts if o['likely'] and fill.get(o['column'], 0) >= 0.5]
        likely.sort(key=lambda o: (len(o['values']) != 2, len(o['values'])))
        outcomes = [{'column': o['column'], 'value': o['default']} for o in likely if len(o['values']) == 2][:2] or \
                   [{'column': o['column'], 'value': o['default']} for o in likely if len(o['values']) <= 3][:1]

    from .smartclean import label_columns
    labels = label_columns(frame)
    measure_opts = [c for c in cols if c != time_base and not _idlike(c) and c not in labels and info[c]['filled'] >= 0.3 * n
                    and predict.column_kind(frame[c])[0] == 'number']
    measure_opts.sort(key=lambda c: (not re.match(r'predicted|chance', c, re.I), not GOOD_HIGH.search(c), cols.index(c)))
    measures = [m for m in setup['measures'] if m in cols] if 'measures' in setup else measure_opts[:3]

    chosen_outcomes = {o['column'] for o in outcomes}
    group_opts = [c for c in cols if c != time_base and c not in chosen_outcomes and labels.get(c) not in ('identifier', 'email', 'phone', 'name', 'url', 'zip') and c not in measure_opts and not _idlike(c)
                  and 2 <= info[c]['distinct'] <= 25 and info[c]['filled'] >= 0.5 * n]
    group_opts = _useful_groups(frame, group_opts, outcomes, labels)
    groups = [g for g in setup['groups'] if g in cols] if 'groups' in setup else group_opts[:MAX_GROUPS]
    return {'time': time, 'time_options': times, 'outcomes': outcomes, 'outcome_options': outcome_opts,
            'measures': measures, 'measure_options': measure_opts, 'groups': groups, 'group_options': group_opts,
            'noun': noun_for(frame), 'rows': n}


def metrics(setup):
    out = []
    for o in setup['outcomes']:
        col, val = o['column'], o['value']
        # the value being watched is normally the risk (No, Dropped, Yes for a hold or a return); say otherwise in setup
        good = o.get('good') or 'low'
        label, phrase = outcome_words(col, val)
        # as a measure it reads as a percentage: '% readmitted within 30 days', '% not retained'
        out.append({'id': f'rate:{col}', 'kind': 'rate', 'column': col, 'value': val, 'label': '% ' + phrase.removeprefix('with '),
                    'name': label, 'phrase': phrase, 'good': good})
    units = setup.get('units', {})
    for m in setup['measures']:
        good = 'low' if BAD_HIGH.search(m) else 'high' if GOOD_HIGH.search(m) else None
        out.append({'id': f'mean:{m}', 'kind': 'mean', 'column': m, 'label': f'Average {m}', 'good': good, 'unit': units.get(m, '')})
    if setup['time']:
        per = setup.get('period') or 'period'
        out.append({'id': 'count', 'kind': 'count', 'column': '', 'label': f"{setup['noun'].capitalize()} per {per}", 'good': None})
    return out


def fmt(metric, v, signed=False):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return '–'
    if metric['kind'] == 'rate':
        s = f'{100 * v:+.0f} pts' if signed else f'{100 * v:.0f}%'
        return s.replace('+-', '-')
    if metric['kind'] == 'count':
        return f'{v:+,.0f}' if signed else f'{v:,.0f}'
    sign = ('+' if v > 0 else '-' if v < 0 else '') if signed else ('-' if v < 0 else '')
    a = abs(v)
    body = f'{a:,.0f}' if a >= 100 else f'{a:.1f}' if a >= 10 else f'{a:.2f}'
    if metric.get('unit') == 'money':
        body = f'{a:,.0f}' if a >= 1000 else f'{a:.2f}'  # $14.20 and $108.40 side by side, $22,198 without cents
        return f'{sign}${body}'
    if metric.get('unit') in ('percent', 'share'):
        a = 100 * a if metric['unit'] == 'share' else a
        return f"{sign}{a:.1f}{' pts' if signed else '%'}"
    return sign + body


SAME_WORD = {'m': 'male', 'f': 'female', 'y': 'yes', 'n': 'no', 't': 'true'}


def _one_spelling(v):
    """'apparel' and 'Apparel ' count as one group, written the way most rows write it. M and Male are one group
    too when both appear, written out in full."""
    counts = v.value_counts()
    keys = {x: re.sub(r'\s+', ' ', x).strip().casefold() for x in counts.index}
    present = set(keys.values())
    keys = {x: (SAME_WORD[k] if SAME_WORD.get(k) in present else k) for x, k in keys.items()}
    best = {}
    for x, c in counts.items():
        k = keys[x]
        long = len(x.strip()) > 1  # 'Male' over 'M', even when M is more common
        if k not in best or (long, c) > (len(best[k].strip()) > 1, counts[best[k]]):
            best[k] = x
    m = {x: best[keys[x]] for x in counts.index}
    return v.map(m).fillna('') if any(a != b for a, b in m.items()) else v


class Data:
    """The table reduced to what the briefing needs: time labels and one array per metric."""

    def __init__(self, frame, setup):
        self.frame, self.setup, self.n = frame, setup, len(frame)
        self.time = time_values(frame, setup['time']) if setup['time'] else None
        self.labels = analyze.order(self.time[self.time.ne('')].unique())[0] if self.time is not None else []
        self.labels = [l for l in self.labels if l not in ('(blank)', 'Other')]
        self.partial = None
        if len(self.labels) >= 4:
            sizes = self.time.value_counts()
            usual = float(np.median([sizes.get(l, 0) for l in self.labels[:-1]]))
            if sizes.get(self.labels[-1], 0) < 0.4 * usual:
                # the newest month has only just started (21 claims against the usual 460): leave it out of trends
                self.partial = self.labels.pop()
        self.groups = {g: _one_spelling(_vals(frame, g)).replace('', '(blank)') for g in setup['groups']}
        self.x = {}
        for m in metrics(setup):
            if m['kind'] == 'rate':
                v = _vals(frame, m['column'])
                self.x[m['id']] = np.where(v.eq(''), np.nan, v.eq(m['value']).astype(float))
            elif m['kind'] == 'mean':
                self.x[m['id']] = analyze.numbers(frame[m['column']]).to_numpy(float)
            else:
                self.x[m['id']] = np.ones(self.n)

    def series(self, metric, mask=None, min_n=1):
        """Values and counts per time label (numpy counting: this runs for every group and pair of groups)."""
        if self.time is None:
            return [], []
        if getattr(self, '_codes', None) is None or len(self._codes) != self.n:
            pos = {l: i for i, l in enumerate(self.labels)}
            self._codes = self.time.map(pos).fillna(-1).astype(int).to_numpy()
        k = len(self.labels)
        codes = self._codes
        x = np.asarray(self.x[metric['id']], float)
        if mask is not None:
            m = np.asarray(mask, bool)
            codes, x = codes[m], x[m]
        inside = codes >= 0
        codes, x = codes[inside], x[inside]
        rows = np.bincount(codes, minlength=k)
        if metric['kind'] == 'count':
            return [float(r) if r else None for r in rows], [int(r) for r in rows]
        ok = ~np.isnan(x)
        cnt = np.bincount(codes[ok], minlength=k)
        tot = np.bincount(codes[ok], weights=x[ok], minlength=k)
        vals, counts = [], []
        for i in range(k):
            c = int(cnt[i])
            counts.append(c)
            # an outcome still mostly unknown in that period (the 30-day window hasn't closed yet) isn't a rate yet
            maturing = metric['kind'] == 'rate' and c < 0.5 * int(rows[i])
            vals.append(float(tot[i] / c) if c >= min_n and c and not maturing else None)
        return vals, counts


def trend(metric, labels, vals, counts, min_n=10, scale=None, sd=None):
    """Direction over the last six usable periods, change vs previous and same period last year, projection."""
    idx = [i for i, (v, c) in enumerate(zip(vals, counts)) if v is not None and c >= min_n]
    if len(idx) < 2:
        return None
    win = idx[-12:] if len(idx) >= 12 else idx[-6:]  # a year of months, else the last six periods
    xs, ys = np.array(win, float), np.array([vals[i] for i in win])
    slope = float(np.polyfit(xs, ys, 1)[0]) if len(win) >= 3 else float(ys[-1] - ys[0])
    last, prev = idx[-1], idx[-2]
    out = {'first_label': labels[win[0]], 'first': vals[win[0]], 'last_label': labels[last], 'last': vals[last],
           'prev_label': labels[prev], 'prev': vals[prev], 'slope': slope, 'span': len(win), 'moved': slope * (len(win) - 1)}
    if scale:
        out['scale'] = scale
    wts = [max(counts[i], 1) if metric['kind'] != 'count' else 1 for i in win]
    out['level'] = sum(vals[i] * k for i, k in zip(win, wts)) / sum(wts)  # where it sits over the window, for 'steady at about'
    if len(win) >= 6:
        # month to month numbers jump around: compare the first three periods with the last three, not two single points
        def block(ix):
            w = [max(counts[i], 1) for i in ix]
            return sum(vals[i] * k for i, k in zip(ix, w)) / sum(w), span_label(labels[ix[0]], labels[ix[-1]])
        (out['from'], out['from_label']), (out['to'], out['to_label']) = block(win[:3]), block(win[-3:])
        # a year of months or more: compare the last three months with the same three months a year earlier, so a
        # season (winter readmissions, holiday returns) is never reported as a trend
        keys = {analyze.term_key(labels[i]): i for i in idx}
        ago = [keys.get((k[0] - 1, k[1])) if k else None for k in (analyze.term_key(labels[i]) for i in win[-3:])]
        if len(win) >= 12 and all(a is not None for a in ago):
            out['from'], out['from_label'] = block(ago)
            out['yoy_block'] = True
        out['moved'] = out['to'] - out['from']  # the direction everything else reports, so the words never disagree
    else:
        out.update({'from': vals[win[0]], 'from_label': nice(labels[win[0]]), 'to': vals[last], 'to_label': nice(labels[last])})
    key = analyze.term_key(labels[last])
    if key:
        same = [i for i in idx[:-1] if analyze.term_key(labels[i]) and analyze.term_key(labels[i])[1] == key[1]]
        if same:
            out.update(yoy_label=labels[same[-1]], yoy=vals[same[-1]])
            gap = vals[last] - vals[same[-1]]
            if len(win) >= 6:
                pass  # months: the three-against-three comparison above already evens out the season
            elif analyze.term_key(labels[win[0]]) and analyze.term_key(labels[win[0]])[1] != key[1]:
                # Fall and Spring differ (more students in Fall, Spring → Fall retention is lower...): "from 19% in
                # Fall 2023 to 42% in Spring 2025" compares unlike terms. Say it like for like: the same term a year
                # earlier, and let that decide the direction too.
                out.update({'from': vals[same[-1]], 'from_label': nice(labels[same[-1]])})
                # every like-for-like pair in the window (Fall to Fall, Spring to Spring) decides the direction
                # together: one Spring pair alone is often too few to tell anything
                k_of = {i: analyze.term_key(labels[i]) for i in win}
                pairs = [(i, j) for j in win for i in win
                         if k_of[i] and k_of[j] and k_of[i] == (k_of[j][0] - 1, k_of[j][1])]
                if pairs and metric['kind'] == 'rate':
                    # inverse-variance weights: a pair of big terms counts for more than a pair of small ones
                    var = [max(((vals[i] + vals[j]) / 2) * (1 - (vals[i] + vals[j]) / 2), 1e-4) * (1 / max(counts[i], 1) + 1 / max(counts[j], 1))
                           for i, j in pairs]
                    w = [1 / v for v in var]
                    out['moved'] = sum((vals[j] - vals[i]) * k for (i, j), k in zip(pairs, w)) / sum(w)
                    out['pooled_se'] = math.sqrt(1 / sum(w))
                elif pairs:
                    w = [max(min(counts[i], counts[j]), 1) for i, j in pairs]
                    out['moved'] = sum((vals[j] - vals[i]) * k for (i, j), k in zip(pairs, w)) / sum(w)
                else:
                    out['moved'] = gap
            elif 'scale' in out and abs(gap) < out['scale']:
                out['moved'] = gap  # back where it was a year ago: a seasonal swing, not a trend
                out.update({'from': vals[same[-1]], 'from_label': nice(labels[same[-1]])})
            elif gap * out['moved'] < 0:
                out.update({'from': vals[same[-1]], 'from_label': nice(labels[same[-1]])})
                # a straight line can point the wrong way: when it disagrees with the same term last year, trust the
                # like-for-like comparison
                out['moved'] = gap
    # is the move bigger than chance? 30 orders a month can swing 5 points of returns by luck alone
    k = 3 if len(win) >= 6 else 1
    n_each = max(1.0, float(np.mean([counts[i] for i in win[-k:]])) * k)
    if metric['kind'] == 'rate':
        p_ = min(max((out['from'] + out['to']) / 2, 0.01), 0.99)
        se = math.sqrt(p_ * (1 - p_) * 2 / n_each)
    elif metric['kind'] == 'count':
        se = math.sqrt(2 * max((out['from'] + out['to']) / 2, 1) / k)
    else:
        se = (sd or 0) * math.sqrt(2 / n_each)
    if out.get('pooled_se'):
        se = out['pooled_se']   # like-for-like pairs: their own uncertainty, not two single terms'
    if se and abs(out['moved']) < 2 * se:
        # the two ends alone don't settle it: ask the whole window, month by month (a steady climb is real even
        # when any three months against three others could be luck)
        xs_ = np.array(win, float)
        ys_ = np.array([vals[i] for i in win], float)
        ns_ = np.array([max(counts[i], 1) for i in win], float)
        if metric['kind'] == 'rate':
            pbar = min(max(float(np.average(ys_, weights=ns_)), 0.01), 0.99)
            w = ns_ / (pbar * (1 - pbar))
        elif metric['kind'] == 'count':
            w = 1 / np.maximum(ys_, 1)
        else:
            w = ns_ / max((sd or 1) ** 2, 1e-12)
        xm = np.average(xs_, weights=w)
        sxx = float(np.sum(w * (xs_ - xm) ** 2))
        b1 = float(np.sum(w * (xs_ - xm) * (ys_ - np.average(ys_, weights=w))) / sxx) if sxx else 0.0
        steady_climb = sxx and abs(b1) * math.sqrt(sxx) >= 2.5 and b1 * out['moved'] > 0
        if not steady_climb:
            out['quiet'] = True
    upto = last + 1
    usable = [v if (v is not None and c >= min_n) else None for v, c in zip(vals[:upto], counts[:upto])]
    if len(idx) >= 3:
        try:
            fc = predict.forecast({'groups': labels[:upto], 'kind': 'time', 'series': [{'name': 'All', 'values': usable}],
                                   'spec': {'measure': 'count' if metric['kind'] == 'count' else 'mean'}}, horizon=1)
            s = fc['series'][0]
            if s['values'][0] is not None:
                lo, hi = s['lo'][0], s['hi'][0]
                if metric['kind'] == 'rate':
                    v0 = min(1.0, max(0.0, s['values'][0]))
                    n_recent = np.mean([counts[i] for i in idx[-3:]])
                    floor = 1.28 * math.sqrt(max(v0 * (1 - v0), 0.01) / max(n_recent, 1)) * 1.5  # small groups wobble more
                    lo, hi = min(lo, v0 - floor), max(hi, v0 + floor)
                    clip = lambda v: None if v is None else min(1.0, max(0.0, v))
                    lo, hi = clip(lo), clip(hi)
                value = s['values'][0]
                # don't let a few terms of a small group swing the projection: pull it halfway towards simply
                # continuing the recent trend line, and never further from the last value than the biggest
                # term-to-term move this series has made
                if metric['kind'] != 'count':
                    level = vals[last] + slope
                    steps = [abs(vals[b] - vals[a]) for a, b in zip(idx[-6:], idx[-6:][1:])]
                    cap = max(steps) if steps else abs(value - vals[last])
                    damped = 0.5 * (value + level)
                    damped = vals[last] + max(-cap, min(cap, damped - vals[last]))
                    lo, hi = (None if lo is None else lo + damped - value), (None if hi is None else hi + damped - value)
                    value = damped
                    if lo is not None and hi is not None:
                        lo, hi = min(lo, value), max(hi, value)
                if metric['kind'] == 'rate':
                    value = min(1.0, max(0.0, value))
                    lo, hi = (None if lo is None else max(0.0, lo)), (None if hi is None else min(1.0, hi))
                out['projection'] = {'label': fc['labels'][0], 'value': value, 'lo': lo, 'hi': hi}
        except Exception:
            pass
    return out


def direction(metric, moved, scale):
    """'worse', 'better' or 'steady' given the metric's good direction and how much it moved."""
    if scale and abs(moved) < scale:
        return 'steady'
    if metric['good'] is None:
        return 'up' if moved > 0 else 'down'
    bad_up = metric['good'] == 'low'
    return 'worse' if (moved > 0) == bad_up else 'better'


def _scale(metric, base, spread):
    if metric['kind'] == 'rate':
        # 2 points is noise at 30% but a 50% jump at 4% churn: rare outcomes get a finer scale
        return max(0.01, min(0.25 * base, max(0.02, 0.1 * base)))
    if metric['kind'] == 'count':
        return 0.05 * base
    return 0.1 * spread if spread else 0.05 * abs(base)


def _members(data, filters):
    mask = np.ones(data.n, bool)
    for c, v in filters.items():
        mask &= (data.groups[c] == v).to_numpy()
    return mask


def populations(data, metric, base, spread, min_n):
    """Groups (and pairs of groups) that are clearly worse than average or getting worse."""
    if metric['good'] is None or metric['kind'] == 'count':
        return []
    x = data.x[metric['id']]
    ok = ~np.isnan(x)
    sign = 1 if metric['good'] == 'low' else -1  # +gap = worse
    cands = []
    singles = {}
    overall_vals, overall_counts = data.series(metric, min_n=1)
    cols = list(data.groups)
    keys = [(c,) for c in cols]
    small = [c for c in cols if data.groups[c].nunique() <= 12][:5]
    keys += [(a, b) for i, a in enumerate(small) for b in small[i + 1:]]
    for key in keys:
        lab = data.groups[key[0]] if len(key) == 1 else data.groups[key[0]] + '\x1f' + data.groups[key[1]]
        df = pd.DataFrame({'g': lab.to_numpy()[ok], 'x': x[ok]})
        agg = df.groupby('g')['x'].agg(['mean', 'count'])
        for g, row in agg.iterrows():
            n = int(row['count'])
            if n < min_n or '(blank)' in g.split('\x1f'):
                continue
            v = float(row['mean'])
            se = math.sqrt(base * (1 - base) / n) if metric['kind'] == 'rate' else (spread / math.sqrt(n) if spread else 0)
            z = sign * (v - base) / se if se else 0.0
            filters = dict(zip(key, g.split('\x1f')))
            if len(key) == 1:
                singles[(key[0], g)] = z
            cands.append({'filters': filters, 'n': n, 'value': v, 'z': z})
    out = []
    for c in cands:
        if len(c['filters']) == 2:  # a pair must add something beyond its parts
            parts = [singles.get((k, v), 0) for k, v in c['filters'].items()]
            if c['z'] < 1.25 * max(parts + [0]) or c['z'] < 3:
                continue
        mask = _members(data, c['filters'])
        vals, counts = data.series(metric, mask, min_n=1)
        t = trend(metric, data.labels, vals, counts, min_n=max(8, min_n // 4), scale=_scale(metric, base, spread), sd=spread)
        recent = [i for i, (v, k) in enumerate(zip(vals, counts)) if v is not None and k >= 8][-2:]
        z_recent, gap_recent = 0.0, 0.0
        if recent:
            rv = sum(vals[i] * counts[i] for i in recent) / sum(counts[i] for i in recent)
            rn = sum(counts[i] for i in recent)
            # compared with everyone over the same periods: when everything rose lately, a group that rose with it isn't new
            ok_recent = [i for i in recent if overall_vals[i] is not None]
            rb = (sum(overall_vals[i] * overall_counts[i] for i in ok_recent) / max(1, sum(overall_counts[i] for i in ok_recent))) if ok_recent else base
            se = math.sqrt(max(rb * (1 - rb), 1e-6) / rn) if metric['kind'] == 'rate' else (spread / math.sqrt(rn) if spread else 0)
            z_recent = sign * (rv - rb) / se if se else 0.0
            gap_recent = sign * (rv - rb)
        way = direction(metric, 0 if t.get('quiet') else t['moved'], _scale(metric, base, spread)) if t else 'steady'
        ratio = c['value'] / base if base else None
        gap = sign * (c['value'] - base)
        # big enough to matter: 3 points for common outcomes, a quarter of the rate for rare ones (4% churn -> 1 point)
        need = max(0.01, min(0.03, 0.25 * base)) if metric['kind'] == 'rate' else 0.1 * (spread or 1)
        meaningful = gap >= need
        if c['z'] >= 2.6 and meaningful:
            status = 'high' if metric['kind'] == 'rate' and c['z'] >= 4 and (ratio or 0) >= 1.4 else 'watch'
        elif way == 'worse' and z_recent >= 2 and gap_recent >= 1.5 * need:
            status = 'emerging'
        else:
            continue
        if status == 'emerging' and recent:  # a new problem: what it is lately against everyone lately, not all-time
            c['value'] = sum(vals[i] * counts[i] for i in recent) / sum(counts[i] for i in recent)
            c['base_recent'] = rb
            ratio = c['value'] / rb if rb else None
        c.update(series=vals, counts=counts, trend=t, way=way, z_recent=z_recent, ratio=ratio, gap=gap, status=status,
                 score=max(c['z'], z_recent) * (1.35 if way == 'worse' else 0.85 if way == 'better' else 1) * math.log10(max(c['n'], 10))
                 * (1.0 if metric['kind'] == 'rate' else 0.35))  # outcomes first; differences in averages are often structural
        out.append(c)
    out.sort(key=lambda c: -c['score'])
    # keep the strongest per filter set, and don't let one column crowd out the rest
    seen, kept, per_col = set(), [], {}
    for c in out:
        k = tuple(sorted(c['filters'].items()))
        col = '+'.join(sorted(c['filters']))
        if k in seen or per_col.get(col, 0) >= 3:
            continue
        seen.add(k)
        per_col[col] = per_col.get(col, 0) + 1
        kept.append(c)
    return kept


def group_label(filters):
    return ' and '.join(group_part(c, v) for c, v in filters.items())


def _times(ratio):
    """2.06 -> '2×', 1.43 -> '1.4×'."""
    r = round(ratio, 1)
    return f'{r:g}×'


def _moved_text(metric, t, way):
    """'up from 18% (Apr to Jun 2025) to 21% (Jul to Sep 2025)', or '' when it hasn't really moved."""
    if not t or way not in ('worse', 'better', 'up', 'down') or fmt(metric, t['to']) == fmt(metric, t['from']):
        return ''
    d = 'up' if t['to'] > t['from'] else 'down'
    if way in ('worse', 'better') and (d == 'up') != ((way == 'worse') == (metric.get('good') == 'low')):
        return ''  # never say 'worse' next to numbers that went the good way
    return f"{d} from {fmt(metric, t['from'])} ({t['from_label']}) to {fmt(metric, t['to'])} ({t['to_label']})"


def _describe_population(metric, c, base, noun, latest):
    who = group_label(c['filters'])
    t = c['trend']
    lately = 'lately ' if c['status'] == 'emerging' else ''
    base = c.get('base_recent', base)
    if metric['kind'] == 'rate':
        v = c['value']
        times = f" ({_times(c['ratio'])})" if c['ratio'] and base < 0.5 and c['ratio'] >= 1.25 else ''
        headline = f"{who}: {lately}{fmt(metric, v)} {metric['phrase']}, vs {fmt(metric, base)} overall{times}"
        what = ''  # the headline already gives both numbers
        extra = round(c['n'] * c['gap'])
        meaning = f"That's about {extra:,} more {noun} than if this group matched everyone else." if extra > 0 else ''
    else:
        headline = f"{who}: {metric['label'].lower()} {lately}{fmt(metric, c['value'])}, vs {fmt(metric, base)} overall"
        what = ''
        meaning = 'This can simply be how the group is (part-time staff work fewer hours), so check before acting.'
    moved = _moved_text(metric, t, c['way'])
    if moved:
        what = (what + ' ' if what else '') + f"{'Worse' if c['way'] == 'worse' else 'Better' if c['way'] == 'better' else 'Moving'} lately: {moved}."
    if c['status'] == 'emerging':
        meaning = (meaning + ' ' if meaning else '') + 'It was in line with everyone else before, so it may be easier to turn around now.'
    if c.get('also'):
        what = (what + ' ' if what else '') + c['also']
    return headline, what.strip(), meaning, []


def _also(data, filters, mask, min_n):
    """What else this group has in common, compared with everyone: 'More of them are Medicare (Payer): 62% vs 41% overall.'"""
    best = None
    n = int(mask.sum())
    if n < min_n:
        return ''
    for g, lab in data.groups.items():
        if g in filters or lab.nunique() > 25:
            continue
        inside = lab[mask].value_counts(normalize=True)
        overall = lab.value_counts(normalize=True)
        for v, share in inside.items():
            if v == '(blank)' or share < 0.3:
                continue
            lift = share / max(overall.get(v, 0), 1e-9)
            if lift >= 1.3 and (best is None or lift > best[0]):
                best = (lift, g, v, share, overall.get(v, 0))
    if not best:
        return ''
    _, g, v, share, base = best
    return f"Also common in this group: {group_part(g, v)}, {100 * share:.0f}% against {100 * base:.0f}% overall."


def _units(frame, measures):
    """'money' for amounts ($22,198), '' otherwise."""
    from . import smartclean
    out = {}
    prof = smartclean.profile(frame[[m for m in measures if m in frame.columns]]) if measures else {}
    for m in measures:
        if (prof.get(m, {}).get('kind') == 'money' or MONEY_HEAD.search(str(m))) and not smartclean.NOT_MONEY.search(str(m)):
            out[m] = 'money'
        elif prof.get(m, {}).get('kind') == 'percent' or PERCENT_HEAD.search(str(m)):
            x = pd.to_numeric(texts(frame[m]).str.replace('%', '', regex=False).str.strip(), errors='coerce').dropna()
            if len(x) and x.between(0, 100).mean() > 0.98:
                out[m] = 'share' if x.max() <= 1 else 'percent'  # 0.135 or 13.5, both shown as 13.5%
    return out


def _projection_text(metric, p):
    """'Best guess for Nov 2025: about 18% (likely 14% to 22%).' Left out when the range is too wide to help."""
    if not p or p.get('lo') is None or p.get('hi') is None:
        return ''
    width = p['hi'] - p['lo']
    if metric['kind'] == 'rate' and width > 0.15 or metric['kind'] != 'rate' and width > 0.5 * abs(p['value'] or 1):
        return ''
    return f" Best guess for {nice(p['label'])}: about {fmt(metric, p['value'])} (likely {fmt(metric, p['lo'])} to {fmt(metric, p['hi'])})."


def build(frame, setup=None):
    setup = detect(frame, setup)
    noun = setup['noun']
    _note_binary(frame, setup['groups'] + [o['column'] for o in setup['outcomes']])
    data = Data(frame, setup)
    unit = period_word(data.labels) if data.labels else 'periods'
    setup['period'] = {'terms': 'term', 'quarters': 'quarter', 'months': 'month'}.get(unit, 'period')
    setup['units'] = _units(frame, setup['measures'])
    ms = metrics(setup)
    trends, pops, findings = [], [], []
    min_n = max(20, int(0.01 * len(frame)))
    latest = data.labels[-1] if data.labels else None
    for m in ms:
        x = data.x[m['id']]
        valid = x[~np.isnan(x)]
        if not len(valid):
            continue
        base = float(valid.mean()) if m['kind'] != 'count' else (len(frame) / max(1, len(data.labels)))
        spread = float(valid.std()) if m['kind'] == 'mean' else 0.0
        vals, counts = data.series(m, min_n=1)
        t = trend(m, data.labels, vals, counts, scale=_scale(m, base, spread), sd=spread) if data.labels else None
        way = direction(m, 0 if t.get('quiet') else t['moved'], _scale(m, base, spread)) if t else 'steady'
        if t and t.get('projection'):
            p_ = t['projection']
            sc = _scale(m, base, spread)
            against = way != 'steady' and (p_['value'] - t['last']) * t['moved'] < 0 and abs(p_['value'] - t['last']) > 0.5 * sc
            # 'steady at about 17%' next to 'best guess 14%' contradicts itself
            off = way == 'steady' and abs(p_['value'] - t.get('level', t['last'])) > sc
            if against or off or way == 'steady' and m['kind'] == 'mean':
                t['projection'] = None  # a guess that contradicts the trend, or for a number that isn't moving, only adds noise
        trends.append({'metric': m, 'base': base, 'labels': data.labels, 'values': vals, 'counts': counts, 'trend': t, 'way': way, 'up': bool(t and t['moved'] > 0),
                       'base_text': fmt(m, base)})
        if t:
            sev = 'watch' if way == 'worse' else 'good' if way == 'better' else 'info'
            moved = _moved_text(m, t, way)
            over = f" over the last {t['span']} {unit}" if t['span'] >= 12 else ''
            title = f"{m['label']}: {moved}" if moved else f"{m['label']} is steady at about {fmt(m, t.get('level', t['last']))}{over}"
            text = f"Latest ({nice(t['last_label'])}): {fmt(m, t['last'])}. Before that ({nice(t['prev_label'])}): {fmt(m, t['prev'])}."
            if t.get('yoy_block') and not moved:  # like for like, so a season doesn't look like a change
                text += f" Last three {unit} ({t['to_label']}): {fmt(m, t['to'])}, against {fmt(m, t['from'])} for the same {unit} a year earlier."
            elif 'yoy' in t and not t.get('yoy_block'):
                text += f" A year earlier ({nice(t['yoy_label'])}): {fmt(m, t['yoy'])}."
            text += _projection_text(m, t.get('projection'))
            meaning = {'worse': f"It has been moving the wrong way for several {unit}, not just once.",
                       'better': f"It has been improving for several {unit}. Worth knowing what changed so you can keep it up."}.get(way, '')
            steps = ['The Groups to watch list below shows which groups are behind it.'] if way == 'worse' else []
            calm = (m['label'], fmt(m, t.get('level', t['last']))) if way == 'steady' and m['kind'] == 'mean' else None
            findings.append({'kind': 'trend', 'severity': sev, 'metric': m['id'], 'title': title, 'text': text, 'meaning': meaning, 'steps': steps, 'calm': calm})
        for c in populations(data, m, base, spread, min_n):
            c['also'] = _also(data, c['filters'], _members(data, c['filters']), min_n)
            head, what, meaning, steps = _describe_population(m, c, base, noun, latest)
            b = c.get('base_recent', base)
            pops.append({'metric': m, 'metric_id': m['id'], 'filters': c['filters'], 'label': group_label(c['filters']), 'n': c['n'],
                         'value': c['value'], 'value_text': fmt(m, c['value']), 'base': b, 'base_text': fmt(m, b),
                         'ratio': c['ratio'], 'status': c['status'], 'way': c['way'], 'up': bool(c['trend'] and c['trend']['moved'] > 0), 'score': c['score'],
                         'series': c['series'], 'counts': c['counts'], 'labels': data.labels,
                         'projection': None, 'headline': head, 'text': what, 'meaning': meaning, 'steps': steps})
    # groups that differ in an outcome (who leaves, who fails) always come before differences in averages,
    # which are often structural (graduate students simply take fewer credits)
    pops.sort(key=lambda p: (p['metric']['kind'] != 'rate', -p['score']))
    rates = [p for p in pops if p['metric']['kind'] == 'rate']
    # differences in averages are often just how a group is (Next Day costs more): shown only when outcomes say little
    pops = (rates + ([p for p in pops if p['metric']['kind'] != 'rate'][:4] if not rates else []))[:MAX_POPULATIONS]

    # composition: which groups make up a growing or shrinking share of rows
    if data.labels and len(data.labels) >= 3:
        for g, lab in list(data.groups.items())[:MAX_GROUPS]:
            if lab.nunique() > 12:
                continue
            k = 3 if len(data.labels) >= 6 else 1  # three periods each side: one month alone jumps around
            early, late = data.labels[:k], data.labels[-k:]
            first = early[0] if k == 1 else span_label(early[0], early[-1])
            last = late[0] if k == 1 else span_label(late[0], late[-1])
            a, b = lab[data.time.isin(early)], lab[data.time.isin(late)]
            if len(a) < 30 or len(b) < 30:
                continue
            sa, sb = a.value_counts(normalize=True), b.value_counts(normalize=True)
            for v in set(sa.index) | set(sb.index):
                d = float(sb.get(v, 0) - sa.get(v, 0))
                if abs(d) >= 0.06 and v != '(blank)':
                    findings.append({'kind': 'mix', 'severity': 'info', 'title': f"{_cap(group_part(g, v))}: {'up' if d > 0 else 'down'} from {100 * sa.get(v, 0):.0f}% to {100 * sb.get(v, 0):.0f}% of {noun}",
                                     'text': f"{nice(first)} compared with {nice(last)}.", 'meaning': "The mix is changing. That alone can move an overall number even when no group has changed.",
                                     'steps': [], 'filters': {g: v}, 'shift': abs(d)})

    # averages that aren't moving are worth one line together, not a card each
    calm = [f for f in findings if f['kind'] == 'trend' and f.get('calm')]
    if len(calm) >= 2:
        findings = [f for f in findings if not f.get('calm')]
        findings.append({'kind': 'steady', 'severity': 'info', 'title': 'No real change in ' + ', '.join(_lower(f['calm'][0]) for f in calm[:-1]) + ' or ' + _lower(calm[-1]['calm'][0]),
                         'text': ' '.join(f"{f['calm'][0]}: about {f['calm'][1]}." for f in calm), 'meaning': '', 'steps': []})
    mixes = sorted([f for f in findings if f['kind'] == 'mix'], key=lambda f: -f['shift'])[:3]
    findings = [f for f in findings if f['kind'] != 'mix'] + mixes

    # outcomes not known yet in the latest term(s): those are the rows to score
    for m in [m for m in ms if m['kind'] == 'rate']:
        col = m['column']
        blank = _vals(frame, col).eq('')
        if blank.sum() >= 10:
            where = ''
            if data.time is not None:
                terms = data.time[blank].value_counts()
                if len(terms):
                    where = f", mostly from {nice(terms.index[0])}"
            findings.append({'kind': 'score', 'severity': 'action', 'title': f"{int(blank.sum()):,} {noun} have no “{col}” answer yet{where}",
                             'text': "The result isn't in yet, so these are the ones you can still do something about.",
                             'meaning': f"Predict learns from the {noun} whose outcome is known and ranks these by risk, highest first.",
                             'steps': [], 'target': col, 'value': m['value']})
            break

    sev_rank = {'action': 0, 'watch': 1, 'good': 3, 'info': 4}
    top = []
    if pops:
        p = pops[0]
        top.append({'kind': 'population', 'severity': 'watch', 'title': p['headline'], 'text': p['text'], 'meaning': p['meaning'], 'steps': p['steps'], 'filters': p['filters'], 'metric': p['metric_id']})
    top += sorted([f for f in findings if f['severity'] in ('action', 'watch')], key=lambda f: sev_rank[f['severity']])
    rising = [p for p in pops[1:] if p['way'] == 'worse' or p['status'] == 'emerging']
    if rising:
        p = rising[0]
        prefix = 'New problem. ' if p['status'] == 'emerging' else 'Getting worse. '
        top.insert(1 if top else 0, {'kind': 'population', 'severity': 'watch', 'title': prefix + p['headline'], 'text': p['text'], 'meaning': p['meaning'],
                                     'steps': p['steps'], 'filters': p['filters'], 'metric': p['metric_id']})
    top += [f for f in findings if f['severity'] == 'good'][:1]
    top += [f for f in findings if f['severity'] == 'info' and f['kind'] == 'mix'][:1]
    top = top[:6]

    todo = []
    if pops:
        todo.append(f"Look at the “{pops[0]['label']}” group first: the Show these {noun} button lists them.")
    sc = next((f for f in findings if f['kind'] == 'score'), None)
    if sc:
        todo.append(f"Open Predict to rank the {noun} with no “{sc['target']}” answer yet, highest risk first.")
    worse = [f for f in findings if f['kind'] == 'trend' and f['severity'] == 'watch']
    if worse:
        name = next((m['label'] for m in ms if m['id'] == worse[0].get('metric')), 'A number')
        todo.append(f"{name} is moving the wrong way. Check which of the groups to watch are behind it.")
    if setup.get('time') and len(frame):
        todo.append(f"Next {setup['period']}, save this as a project (⋯ › Save project) and add the new file: this page rebuilds itself.")
    return {'setup': setup, 'metrics': ms, 'top': top, 'findings': findings, 'populations': pops, 'trends': trends,
            'todo': todo, 'glossary': [{'term': a, 'text': b} for a, b in GLOSSARY], 'latest': latest, 'rows': len(frame)}


def to_workbook(result, path, frame=None):
    """Briefing, Populations, Trends (with a chart), Next steps and Setup sheets; with the data itself also
    'Columns explained' (what each column holds) and 'Unusual values' (numbers far outside the rest)."""
    m_rows = []
    for t in result['trends']:
        row = {'Measure': t['metric']['label'], 'Overall': t['base_text']}
        for l, v in zip(t['labels'], t['values']):
            row[nice(l)] = '' if v is None else (round(100 * v, 1) if t['metric']['kind'] == 'rate' else round(v, 3))
        p = (t['trend'] or {}).get('projection')
        if p:
            row[f"Best guess {nice(p['label'])}"] = fmt(t['metric'], p['value'])
            row['Likely range'] = f"{fmt(t['metric'], p['lo'])} to {fmt(t['metric'], p['hi'])}"
        row['Direction'] = t['way']
        m_rows.append(row)
    briefing = pd.DataFrame([{'Finding': f['title'], 'Details': f['text'], 'Why it matters': f.get('meaning', '')}
                             for f in result['top'] + [f for f in result['findings'] if f not in result['top']]])
    status = {'high': 'Big gap', 'watch': 'Watch', 'emerging': 'New problem'}
    pops = pd.DataFrame([{'Group': p['label'], 'Measure': p['metric']['label'], 'Status': status.get(p['status'], p['status']), 'Rows': p['n'],
                          'This group': p['value_text'], 'Overall': p['base_text'], 'Times overall': round(p['ratio'], 1) if p['ratio'] else '',
                          'Lately': {'worse': 'Getting worse', 'better': 'Improving'}.get(p['way'], 'Steady'), 'Details': p['text'],
                          'Why it matters': p['meaning']} for p in result['populations']])
    s = result['setup']
    setup = pd.DataFrame([{'Role': 'Time', 'Columns': s['time'] or ''}, {'Role': 'Outcomes', 'Columns': ', '.join(outcome_words(o['column'], o['value'])[0] for o in s['outcomes'])},
                          {'Role': 'Measures', 'Columns': ', '.join(s['measures'])}, {'Role': 'Groups', 'Columns': ', '.join(s['groups'])},
                          {'Role': 'Rows', 'Columns': str(result['rows'])}])
    todo = pd.DataFrame({'Next steps': result['todo']})
    trends = pd.DataFrame(m_rows)
    # 'Next steps' are instructions for using this app, so they stay out of a file meant for other people
    sheets = [('Briefing', briefing), ('Groups to watch', pops), ('Trends', trends), ('Setup', setup)]
    if frame is not None and len(frame):
        from . import reportpack, smartclean
        prof = smartclean.profile(frame)
        odd, odd_summary = reportpack.unusual(frame, prof)
        sheets.insert(3, ('Columns explained', reportpack.dictionary(frame, prof)))
        sheets.insert(4, ('Unusual values', odd if len(odd) else pd.DataFrame({'Unusual values': ['None found: every number sits within the usual range of its column.']})))
        if len(odd_summary):
            sheets.insert(5, ('Unusual by column', odd_summary))
    try:
        import xlsxwriter  # noqa: F401
        _book_xlsxwriter(sheets, path, result)
    except ImportError:
        _book_openpyxl(sheets, path)
    return path


LONG_TEXT = {'Details', 'Why it matters', 'Next steps', 'Most common', 'Columns'}


def _width(df, c):
    vals = [len(str(v)) for v in df[c].head(200).tolist()] if len(df) else []
    w = max([len(str(c))] + vals) + 2
    return min(70 if c in LONG_TEXT else 40, max(10, w))


def _book_xlsxwriter(sheets, path, result):
    with pd.ExcelWriter(path, engine='xlsxwriter', engine_kwargs={'options': {'strings_to_numbers': False, 'strings_to_formulas': False, 'strings_to_urls': False}}) as xl:
        book = xl.book
        head = book.add_format({'bold': True, 'font_color': '#FFFFFF', 'bg_color': '#1F3A5F', 'border': 1, 'text_wrap': True, 'valign': 'vcenter'})
        wrap = book.add_format({'text_wrap': True, 'valign': 'top'})
        top = book.add_format({'valign': 'top'})
        for name, df in sheets:
            df = df if len(df.columns) else pd.DataFrame({'': []})
            df.to_excel(xl, sheet_name=name, index=False)
            ws = xl.sheets[name]
            ws.freeze_panes(1, 0)
            for i, c in enumerate(df.columns):
                ws.write(0, i, str(c), head)
                ws.set_column(i, i, _width(df, c), wrap if c in LONG_TEXT else top)
            if len(df) and len(df.columns):
                ws.autofilter(0, 0, len(df), len(df.columns) - 1)
            if name == 'Trends' and len(df) and result['trends']:
                _trend_chart(book, ws, df, result)


def _trend_chart(book, ws, df, result):
    """A line chart of each measure over time, under the table (rates in %)."""
    labels = list(result['trends'][0]['labels'])
    if len(labels) < 2:
        return
    first = list(df.columns).index(labels[0]) if labels[0] in df.columns else None
    if first is None:
        return
    chart = book.add_chart({'type': 'line'})
    # one scale per chart: the rates together (in %), or else the first measure on its own
    rates = any(t['metric']['kind'] == 'rate' for t in result['trends'])
    keep = [i for i, t in enumerate(result['trends']) if (t['metric']['kind'] == 'rate') == rates][:6 if rates else 1]
    for r, t in enumerate(result['trends'], start=1):
        if r - 1 not in keep or list(t['labels']) != labels:
            continue
        chart.add_series({'name': ['Trends', r, 0], 'categories': ['Trends', 0, first, 0, first + len(labels) - 1],
                          'values': ['Trends', r, first, r, first + len(labels) - 1], 'marker': {'type': 'circle'}})
    chart.set_title({'name': 'How the rates moved (%)' if rates else f"How {result['trends'][keep[0]]['metric']['label']} moved"})
    chart.set_legend({'position': 'bottom'})
    chart.set_size({'width': 760, 'height': 360})
    ws.insert_chart(len(df) + 3, 0, chart)


def _book_openpyxl(sheets, path):
    with pd.ExcelWriter(path, engine='openpyxl') as xl:
        for name, df in sheets:
            df = df if len(df.columns) else pd.DataFrame({'': []})
            df.to_excel(xl, sheet_name=name, index=False)
            ws = xl.sheets[name]
            for i, c in enumerate(df.columns, 1):
                ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = _width(df, c)
            ws.freeze_panes = 'A2'
