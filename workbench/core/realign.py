"""Fix rows whose cells slid one or two columns left or right part-way across (a bad export or a paste).

Each column has a usual kind of value (an email, a phone, a date, a short word, JSON text, a blank...). A row whose
values fit the columns much better after sliding part of it back is moved back. Only blank cells are ever dropped,
so nothing is lost, and a row is moved only when the fit improves a lot on several cells.
"""
import re
import numpy as np
import pandas as pd
from . import rules
from .text import texts

KINDS = ('blank', 'email', 'phone', 'id', 'date', 'json', 'url', 'int', 'number', 'bool', 'word', 'text', 'long')
_K = {k: i for i, k in enumerate(KINDS)}
EMAIL = re.compile(r'^[^\s@,;]+@[^\s@,;]+\.[A-Za-z]{2,}$')
DATE = re.compile(r'^(\d{1,2}/\d{1,2}/\d{2,4}|\d{4}-\d{1,2}-\d{1,2})([ T]\d{1,2}:\d{2}(:\d{2})?\s*([AaPp][Mm])?)?$')
BOOL = {'true', 'false', 'yes', 'no', 'y', 'n'}
SHIFTS = (1, -1, 2, -2)
MIN_GAIN = 6.0      # how much better (log-likelihood) a moved row must fit
MIN_MOVED = 3       # filled cells that must land in a better-fitting column
MAX_SHARE = 0.3     # if more rows than this look shifted, the columns themselves are mixed: change nothing


def kind(value):
    v = value.strip()
    if not v:
        return 'blank'
    if v[0] in '{[' and v[-1:] in '}]':
        return 'json'
    if EMAIL.match(v):
        return 'email'
    if re.match(r'^(https?://|www\.)', v, re.I):
        return 'url'
    if rules.looks_like_id(v):
        return 'id'
    if DATE.match(v):
        return 'date'
    if v.casefold() in BOOL:
        return 'bool'
    digits = re.sub(r'\D', '', v)
    if 10 <= len(digits) <= 11 and re.fullmatch(r'[\d\s().+\-]+', v):
        return 'phone'
    if re.fullmatch(r'[+-]?\d{1,9}', v):
        return 'int'
    if re.fullmatch(r'[+-]?[\d,]*\.?\d+([eE][+-]?\d+)?', v):
        return 'number'
    if len(v) > 40:
        return 'long'
    return 'word' if ' ' not in v else 'text'


def _kinds(frame):
    out = np.zeros(frame.shape, dtype=np.int16)
    for j, c in enumerate(frame.columns):
        vals = texts(frame[c])
        u = pd.unique(vals.to_numpy())
        m = {x: _K[kind(x)] for x in u}
        out[:, j] = vals.map(m).to_numpy()
    return out


def _candidate(n, s, k):
    """Source position for each column after moving the cells from column s on by k (None = a blank comes in),
    and the source positions that are dropped (these must be blank)."""
    src = list(range(n))
    if k > 0:   # the row's values sit k columns too far right from s on: pull them back left
        src = list(range(s)) + [j + k for j in range(s, n - k)] + [None] * k
        dropped = list(range(s, s + k))
    else:       # values sit too far left: push them right, blanks come in at s
        a = -k
        src = list(range(s)) + [None] * a + [j - a for j in range(s + a, n)]
        dropped = list(range(n - a, n))
    return src, dropped


def plan(frame):
    """[(row label, start column, shift)] for rows that clearly fit better moved back."""
    cols = list(frame.columns)
    n = len(cols)
    if n < 4 or len(frame) < 20:
        return []
    C = _kinds(frame)
    K = len(KINDS)
    counts = np.stack([np.bincount(C[:, j], minlength=K) for j in range(n)]).astype(float)
    L = np.log((counts + 0.5) / (counts.sum(1, keepdims=True) + 0.5 * K))   # how usual each kind is in each column
    blank = _K['blank']
    rows = np.arange(len(frame))
    base = L[np.arange(n)[None, :], C]             # each cell's fit where it is
    total = base.sum(1)
    best_gain = np.zeros(len(frame))
    best = [None] * len(frame)
    for k in SHIFTS:
        if abs(k) >= n - 2:
            continue
        for s in range(0, n - abs(k)):
            src, dropped = _candidate(n, s, k)
            ok = np.all(C[:, dropped] == blank, axis=1)
            if not ok.any():
                continue
            score = np.zeros(len(frame))
            moved_better = np.zeros(len(frame), dtype=int)
            for j, sj in enumerate(src):
                if sj is None:
                    score += L[j, blank]
                elif sj == j:
                    score += base[:, j]
                else:
                    fit = L[j, C[:, sj]]
                    score += fit
                    moved_better += ((C[:, sj] != blank) & (fit > base[:, sj] + 1.0)).astype(int)
            gain = score - total
            take = ok & (gain > best_gain) & (gain >= MIN_GAIN) & (moved_better >= MIN_MOVED)
            for r in rows[take]:
                best_gain[r] = gain[r]
                best[r] = (s, k)
    found = [(frame.index[r], best[r][0], best[r][1]) for r in rows if best[r]]
    if len(found) > MAX_SHARE * len(frame):
        return []
    return found


def realign_rows(frame):
    """(fixed frame, notes per row, count moved)."""
    from .ids import diagnostic
    cols = list(frame.columns)
    moves = plan(frame)
    out = frame.copy()
    notes = pd.Series('', index=frame.index, dtype=object)
    for label, s, k in moves:
        src, _ = _candidate(len(cols), s, k)
        old = frame.loc[label, cols].tolist()
        out.loc[label, cols] = ['' if sj is None else old[sj] for sj in src]
        way = 'left' if k > 0 else 'right'
        notes[label] = f'Moved the cells from {cols[s]} onward {abs(k)} column{"s" if abs(k) > 1 else ""} {way}'
    diagnostic(out, 'Shifted rows • Review', notes.tolist())
    return out, len(moves)
