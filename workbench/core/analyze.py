"""Summaries for charts: a measure (count, average GPA, ...) by group, split and over time.

Groups that look like academic terms (Fall 2024, Spring 2025, 202510), dates or numbers are put
in time order automatically; other groups are ordered by size.
"""
import math
import re
import numpy as np
import pandas as pd
from .text import text

MEASURES = {'count': 'Number of rows', 'distinct': 'Number of different', 'mean': 'Average', 'median': 'Median',
            'sum': 'Total', 'min': 'Lowest', 'max': 'Highest', 'share': 'Share of rows (%)', 'rate': 'Rate (%)'}
SEASONS = {'winter': 0, 'spring': 1, 'sp': 1, 'summer': 2, 'su': 2, 'sum': 2, 'fall': 3, 'fa': 3, 'autumn': 3}
MAX_GROUPS = 40
MAX_SERIES = 8  # more than this folds into "Other" (charts stay readable and colour-safe)


def numbers(series):
    """Numeric values from text like '3.45', '1,200', '$40', '85%'; blanks and words become NaN."""
    from .text import texts
    from . import rules
    raw = texts(series)
    if len(raw) > 200:
        u = raw.drop_duplicates()
        if len(u) < 0.5 * len(raw):  # read each distinct value once (grades, codes, prices repeat a lot)
            got = numbers(u.reset_index(drop=True))
            return pd.Series(pd.Series(got.to_numpy(), index=u.to_numpy()).reindex(raw.to_numpy()).to_numpy(), index=raw.index, dtype=float)
    if rules.decimal_comma():  # 1.234,5 and 3,45 where the country writes decimal commas; 3.45 still reads as 3.45
        t = raw.str.replace(r'[$%\s€]', '', regex=True)
        eu = t.str.fullmatch(r'-?\d{1,3}(?:\.\d{3})+(?:,\d+)?|-?\d+,\d+')
        raw = t.where(~eu, t.str.replace('.', '', regex=False).str.replace(',', '.', regex=False))
    cleaned = raw.str.replace(r'[,$%\s]', '', regex=True)
    return pd.to_numeric(cleaned.where(cleaned.ne('')), errors='coerce')


def term_key(label):
    s = str(label).strip().casefold()
    m = re.fullmatch(r'(winter|spring|summer|fall|autumn|sp|su|sum|fa)\.?\s*[-/ ]?\s*((?:19|20)\d{2})', s)
    if m:
        return (int(m[2]), SEASONS[m[1]])
    m = re.fullmatch(r'((?:19|20)\d{2})\s*[-/ ]?\s*(winter|spring|summer|fall|autumn|sp|su|fa)', s)
    if m:
        return (int(m[1]), SEASONS[m[2]])
    m = re.fullmatch(r'((?:19|20)\d{2})(10|20|30|40|50|60|70|80|90)', s)  # Banner-style term codes 202510
    if m:
        return (int(m[1]), int(m[2]))
    m = re.fullmatch(r'(?:fy\s*)?((?:19|20)\d{2})\s*[-/ ]?\s*q([1-4])', s) or re.fullmatch(r'q([1-4])\s*[-/ ]?\s*(?:fy\s*)?((?:19|20)\d{2})', s)
    if m:  # quarters: 2024 Q1, Q1 2024, FY2024 Q1
        y, q = (m[1], m[2]) if len(m[1]) == 4 else (m[2], m[1])
        return (int(y), int(q))
    m = re.fullmatch(r'((?:19|20)\d{2})-(0?[1-9]|1[0-2])', s)  # months: 2025-01
    if m:
        return (int(m[1]), int(m[2]))
    m = re.fullmatch(r'(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?[\s\-/]+((?:19|20)\d{2})', s)  # Jan 2025, Jan-2025
    if m:
        return (int(m[2]), MONTHS.index(m[1]) + 1)
    return None


MONTHS = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec']


def order(labels, values=None):
    """(sorted labels, kind) where kind is 'time' or 'category'."""
    labels = list(labels)
    real = [l for l in labels if l not in ('', '(blank)', 'Other')]
    tail = [l for l in labels if l not in real]
    if real and all(term_key(l) for l in real):
        return sorted(real, key=term_key) + tail, 'time'
    dates = pd.to_datetime(pd.Series(real, dtype=object), errors='coerce', format='mixed') if real else pd.Series([], dtype='datetime64[ns]')
    if real and dates.notna().all() and any(re.search(r'\d{4}', l) for l in real):
        return [l for _, l in sorted(zip(dates, real))] + tail, 'time'
    nums = pd.to_numeric(pd.Series(real, dtype=object), errors='coerce')
    if real and nums.notna().all():
        return [l for _, l in sorted(zip(nums, real))] + tail, 'number'
    if values is not None:
        return sorted(real, key=lambda l: -values.get(l, 0)) + tail, 'category'
    return sorted(real) + tail, 'category'


def _measure(frame, measure, value):
    if measure == 'count':
        return len(frame)
    if measure == 'distinct':
        return int(frame[value].map(text).replace('', pd.NA).dropna().nunique())
    nums = numbers(frame[value]).dropna()
    if not len(nums):
        return None
    out = {'mean': nums.mean, 'median': nums.median, 'sum': nums.sum, 'min': nums.min, 'max': nums.max}[measure]()
    return round(float(out), 4)


def summarize(frame, spec):
    """spec: measure, value (column), group (column), split (column or ''), top (int)."""
    measure = spec.get('measure', 'count')
    if measure not in MEASURES:
        raise ValueError('Choose what to measure.')
    value, group, split = spec.get('value') or '', spec.get('group') or '', spec.get('split') or ''
    from .briefing import with_time, outcome_words, _note_binary
    frame = with_time(with_time(frame, group), split)  # 'Discharge Date (month)': that date column, month by month
    if measure == 'rate':
        # % of rows where a column has one value (Readmitted = Y), counting only rows whose answer is known
        equals = str(spec.get('equals', ''))
        if value not in frame or equals == '':
            raise ValueError('Choose the column and the value to count.')
        answer = frame[value].map(text).str.strip()
        known = answer.ne('')
        hit = (answer == equals).astype(float)
    if measure not in ('count', 'share') and value not in frame:
        raise ValueError('Choose the column to measure.')
    for col in (group, split):
        if col and col not in frame:
            raise ValueError('Missing column: ' + col)
    if measure in ('mean', 'median', 'sum', 'min', 'max'):
        nums = numbers(frame[value])
        if nums.notna().sum() == 0:
            raise ValueError(f'"{value}" has no numbers to average or add up.')
        skipped = int(frame[value].map(text).str.strip().ne('').sum() - nums.notna().sum())
    else:
        skipped = 0
    labels = lambda col: frame[col].map(text).str.strip().replace('', '(blank)') if col else pd.Series('All', index=frame.index)
    def rate_of(part):
        # only rows whose answer is known; a period where most answers aren't in yet (loans still running,
        # 30 days not passed) has no rate yet rather than a misleading 100%
        k = known[part.index]
        if not len(part) or k.sum() == 0 or k.sum() < 0.5 * len(part):
            return None
        return round(100 * float(hit[part.index][k].mean()), 2)
    if measure != 'rate':
        rate_of = None
    g, sp = labels(group), labels(split)
    if split:  # keep the biggest series; fold the rest into Other
        top = sp.value_counts().index[:MAX_SERIES - 1].tolist() if sp.nunique() > MAX_SERIES else sp.unique().tolist()
        sp = sp.where(sp.isin(top), 'Other')
    sizes = g.value_counts()
    if len(sizes) > MAX_GROUPS and order(sizes.index)[1] == 'category':
        keep = sizes.index[:MAX_GROUPS - 1]
        g = g.where(g.isin(keep), 'Other')
    total = len(frame)
    series_names = order(sp.unique(), sp.value_counts().to_dict())[0] if split else ['All']
    groups_raw = g.unique()
    base_vals = {k: ((rate_of(frame[g == k]) if rate_of else _measure(frame[g == k], measure if measure != 'share' else 'count', value)) or 0) for k in groups_raw}
    groups, kind = order(groups_raw, base_vals)
    series = []
    for name in series_names:
        vals, counts = [], []
        for k in groups:
            part = frame[(g == k) & (sp == name)]
            counts.append(len(part))
            if measure == 'share':
                denom = len(frame[g == k]) if split else total
                vals.append(round(100 * len(part) / denom, 2) if denom else None)
            elif rate_of:
                vals.append(rate_of(part) if len(part) else None)
            else:
                vals.append(_measure(part, measure, value) if len(part) else None)
        series.append({'name': name, 'values': vals, 'counts': counts})
    overall = rate_of(frame) if rate_of else _measure(frame, measure if measure != 'share' else 'count', value) if measure != 'share' else 100.0
    if rate_of:
        _note_binary(frame, [value])
        label = '% ' + outcome_words(value, spec.get('equals', ''))[1].removeprefix('with ')
    else:
        label = MEASURES[measure] + ('' if measure in ('count', 'share') else ' ' + value)
    return {'groups': groups, 'kind': kind, 'series': series, 'label': label, 'overall': overall,
            'rows': total, 'skipped_non_numbers': skipped, 'spec': spec, 'unit': _unit(frame, measure, value)}


def _unit(frame, measure, value):
    """How the numbers read: 'percent' (rates, shares, a Rate column), 'money' (amounts) or ''."""
    if measure in ('rate', 'share'):
        return 'percent'
    if measure in ('count', 'distinct') or not value or value not in frame:
        return ''
    from .briefing import _units
    u = _units(frame, [value]).get(value, '')
    return 'percent' if u == 'percent' else u if u == 'money' else ''


def distribution(frame, column, group=''):
    nums = numbers(frame[column])
    valid = nums.dropna()
    if not len(valid):
        raise ValueError(f'"{column}" has no numbers.')
    lo, hi = float(valid.min()), float(valid.max())
    bins = 20 if hi > lo else 1
    width = (hi - lo) / bins if hi > lo else 1
    edges = [round(lo + i * width, 6) for i in range(bins + 1)]

    def stats(values):
        values = values.dropna()
        if not len(values):
            return None
        q = values.quantile([0.25, 0.5, 0.75])
        return {'n': int(len(values)), 'mean': round(float(values.mean()), 4), 'median': round(float(q[0.5]), 4),
                'q1': round(float(q[0.25]), 4), 'q3': round(float(q[0.75]), 4), 'min': round(float(values.min()), 4),
                'max': round(float(values.max()), 4), 'std': round(float(values.std()), 4) if len(values) > 1 else 0.0}

    def hist(values):
        v = values.dropna().to_numpy(float)
        idx = np.minimum(bins - 1, ((v - lo) / width).astype(int))
        return np.bincount(idx, minlength=bins).astype(int).tolist()

    out = {'column': column, 'unit': _unit(frame, 'mean', column), 'edges': edges, 'all': {'stats': stats(nums), 'counts': hist(nums)},
           'non_numbers': int(frame[column].map(text).str.strip().ne('').sum() - nums.notna().sum()), 'groups': []}
    if group:
        g = frame[group].map(text).str.strip().replace('', '(blank)')
        names = order(g.unique(), g.value_counts().to_dict())[0][:MAX_SERIES]
        for name in names:
            sub = nums[g == name]
            st = stats(sub)
            if st:
                out['groups'].append({'name': name, 'stats': st, 'counts': hist(sub)})
    return out


def change(summary):
    """Change between consecutive time periods for each series (for 'up 0.12 from Fall 2024')."""
    if summary['kind'] not in ('time', 'number'):
        return []
    out = []
    for s in summary['series']:
        vals = s['values']
        steps = []
        for i in range(1, len(vals)):
            a, b = vals[i - 1], vals[i]
            if a is None or b is None:
                steps.append(None)
            else:
                steps.append({'from': summary['groups'][i - 1], 'to': summary['groups'][i], 'diff': round(b - a, 4),
                              'pct': round(100 * (b - a) / a, 1) if a else None})
        out.append({'name': s['name'], 'steps': steps})
    return out


def to_frame(summary):
    """The summary as a table (for a new tab or Excel)."""
    rows = []
    for i, k in enumerate(summary['groups']):
        row = {'Group': k}
        for s in summary['series']:
            name = summary['label'] if s['name'] == 'All' else f"{s['name']}"
            row[name] = '' if s['values'][i] is None else s['values'][i]
            row[('Rows' if s['name'] == 'All' else f"{s['name']} rows")] = s['counts'][i]
        rows.append(row)
    frame = pd.DataFrame(rows)
    spec = summary['spec']
    if spec.get('group'):
        frame = frame.rename(columns={'Group': spec['group']})
    return frame.astype(str).replace({'nan': ''})
