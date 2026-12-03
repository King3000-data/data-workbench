"""Extra sheets for any shared report: what each column holds, and values that look out of place.

Both are worked out from the data alone, for any kind of table (school, hospital, sales, loans...).
"""
import numpy as np
import pandas as pd

from . import smartclean
from .analyze import numbers
from .text import texts

PLAIN = dict(smartclean.KIND_NAMES, identifier='ID numbers', code='codes', text='free text', blank='nothing (always empty)')
NUMERIC = ('number', 'money', 'percent')
MAX_UNUSUAL = 500


def dictionary(frame, profile=None):
    """One row per column: what it holds, how full it is, how many different values, the most common ones, the range."""
    prof = profile or smartclean.profile(frame)
    rows, n = [], len(frame)
    for col in frame.columns:
        info = prof.get(col, {'kind': 'text', 'filled': 0, 'distinct': 0})
        v = texts(frame[col]).str.strip()
        v = v[v.ne('')]
        top = v.value_counts().head(3)
        row = {'Column': str(col), 'Holds': PLAIN.get(info['kind'], info['kind']),
               'Filled': f"{(len(v) / n * 100 if n else 0):.0f}%", 'Blank cells': int(n - len(v)),
               'Different values': int(v.nunique()),
               'Most common': ', '.join(f'{k} ({c:,})' for k, c in top.items())
               if info['kind'] not in ('identifier', 'id', 'email', 'phone', 'name') and v.nunique() < 0.5 * max(len(v), 1) else '',
               'Smallest': '', 'Largest': '', 'Average': ''}
        if info['kind'] in NUMERIC:
            x = numbers(v).dropna()
            if len(x):
                row.update({'Smallest': _num(x.min()), 'Largest': _num(x.max()), 'Average': _num(x.mean())})
        elif info['kind'] == 'date':
            d = pd.to_datetime(v, errors='coerce', format='mixed')
            d = d.dropna()
            if len(d):
                row.update({'Smallest': d.min().strftime('%Y-%m-%d'), 'Largest': d.max().strftime('%Y-%m-%d')})
        rows.append(row)
    return pd.DataFrame(rows)


def unusual(frame, profile=None, limit=MAX_UNUSUAL):
    """Numbers far outside what the rest of their column looks like (more than 3 spreads past the middle half).
    Returns (rows, summary): one row per odd cell with its spreadsheet row number, and one line per column."""
    prof = profile or smartclean.profile(frame)
    found, summary = [], []
    for col in frame.columns:
        info = prof.get(col, {})
        if info.get('kind') not in NUMERIC or smartclean.CODEISH.search(str(col)):
            continue
        x = numbers(frame[col])
        ok = x.dropna()
        if len(ok) < 30 or ok.nunique() < 10:
            continue
        fences = _fences(ok)
        if fences is None:
            continue
        lo, hi, q1, q3, spread, scale = fences
        odd = x[(x < lo) | (x > hi)]
        if not len(odd):
            continue
        rule = (f'above {_num(hi)}' if lo <= ok.min() else f'below {_num(lo)}' if hi >= ok.max() else f'below {_num(lo)} or above {_num(hi)}')
        summary.append({'Column': str(col), 'Unusual values': int(len(odd)), 'Share of rows': f'{len(odd) / len(ok) * 100:.1f}%',
                        'Most rows are between': f'{_num(q1)} and {_num(q3)}', 'Flagged when': rule})
        t = scale(odd)
        tq1, tq3 = scale(pd.Series([q1, q3]))
        tspread = tq3 - tq1
        dist = pd.Series(np.where(t > tq3, (t - tq3) / tspread, (tq1 - t) / tspread), index=odd.index).sort_values(ascending=False)
        for i, d in dist.items():
            found.append({'Row in file': int(frame.index.get_loc(i)) + 2, 'Column': str(col), 'Value': frame.at[i, col],
                          'Most rows are between': f'{_num(q1)} and {_num(q3)}', 'Why': 'much higher than the rest' if odd[i] > hi else 'much lower than the rest',
                          'How unusual': round(float(d), 1)})
    found.sort(key=lambda r: -r['How unusual'])
    return pd.DataFrame(found[:limit]), pd.DataFrame(summary)


def _fences(ok):
    """(low, high, q1, q3, spread, scale) or None. Long-tailed amounts (incomes, logins, seats) are judged on a
    log scale, so only values that are odd even for a long tail get flagged; columns that would flag over 2% of
    rows are naturally spread out and are skipped."""
    q1, q3 = ok.quantile(0.25), ok.quantile(0.75)
    spread = q3 - q1
    if not spread or not np.isfinite(spread):
        return None
    plain = lambda v: np.asarray(v, float)
    lo, hi = q1 - 3 * spread, q3 + 3 * spread
    share = float(((ok < lo) | (ok > hi)).mean())
    scale = plain
    if share > 0.01 and ok.min() >= 0:
        lg = np.log1p(ok)
        l1, l3 = lg.quantile(0.25), lg.quantile(0.75)
        if l3 > l1:
            lo, hi = float(np.expm1(l1 - 3 * (l3 - l1))), float(np.expm1(l3 + 3 * (l3 - l1)))
            share = float(((ok < lo) | (ok > hi)).mean())
            scale = lambda v: np.log1p(np.asarray(v, float))
    if share > 0.02:
        return None
    return lo, hi, q1, q3, spread, scale


def _num(v):
    v = float(v)
    if abs(v) >= 1000:
        return f'{v:,.0f}'
    return f'{v:.2f}'.rstrip('0').rstrip('.') if v != int(v) else f'{int(v)}'
