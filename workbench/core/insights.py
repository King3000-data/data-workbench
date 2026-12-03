"""Column insights: what a column contains, what looks wrong, and which tool fixes it.

Read-only. Large tables are sampled for patterns but counts use every row.
"""
from collections import Counter
import re
import pandas as pd
from . import rules
from .text import text, texts, suspicious

SAMPLE = 20000
EMAIL_FULL = re.compile(r'^[^\s@]+@[^\s@]+\.[^\s@]+$')
PHONE_LIKE = re.compile(r'^\+?[\d\s().-]{7,}(?:\s*(?:ext\.?|x)\s*\d+)?$', re.I)
NUMBER = re.compile(r'^[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?$')
DATE_LIKE = re.compile(r'^\d{1,4}[/-]\d{1,2}[/-]\d{1,4}(?:[ T]\d{1,2}:\d{2}(?::\d{2})?)?$|^[A-Za-z]{3,9}\.? \d{1,2},? \d{4}$|^\d{1,2}-[A-Za-z]{3}-\d{2,4}$')


def shape(value):
    """Replace letters/digits with A/a/9 and collapse runs: 'L1234' -> 'A9'."""
    s = re.sub(r'[A-Z]', 'A', value)
    s = re.sub(r'[a-z]', 'a', s)
    s = re.sub(r'[0-9]', '9', s)
    return re.sub(r'(.)\1+', r'\1\1', s)[:40]


def classify(value):
    if not value:
        return 'blank'
    if EMAIL_FULL.match(value):
        return 'email'
    if rules.looks_like_id(value):
        return 'id'
    if PHONE_LIKE.match(value) and rules.phone_digits(re.split(r'\s*(?:ext\.?|x)\s*', value, flags=re.I)[0]):
        return 'phone'
    if DATE_LIKE.match(value):
        return 'date'
    if NUMBER.match(value):
        return 'number'
    return 'text'


def column(frame, name):
    raw = texts(frame[name])
    total = len(raw)
    stripped = raw.str.strip()
    blank = int(stripped.eq('').sum())
    filled = stripped[stripped.ne('')]
    sample = filled if len(filled) <= SAMPLE else filled.sample(SAMPLE, random_state=1)
    sample_counts = sample.value_counts()  # each distinct value classified once, counted by how often it appears
    kinds = Counter()
    shapes = Counter()
    for v, c in sample_counts.items():
        kinds[classify(v)] += int(c)
        shapes[shape(v)] += int(c)
    n = max(1, sum(kinds.values()))
    main, main_count = (kinds.most_common(1)[0] if kinds else ('blank', 0))
    kind = main if main_count / n >= 0.8 else ('mixed' if kinds else 'blank')
    counts = filled.value_counts()
    info = {
        'name': name, 'rows': total, 'blank': blank, 'filled': total - blank,
        'distinct': int(filled.nunique()), 'kind': kind,
        'kinds': {k: round(v / n, 3) for k, v in kinds.most_common()},
        'top': [[str(v), int(c)] for v, c in counts.head(12).items()],
        'shapes': [[s, int(c)] for s, c in shapes.most_common(6)],
        'length': {'min': int(filled.str.len().min()) if len(filled) else 0, 'max': int(filled.str.len().max()) if len(filled) else 0},
        'unique': bool(len(filled) and filled.nunique() == len(filled)),
    }
    if kind == 'number' or (kinds.get('number', 0) / n > 0.8):
        nums = pd.to_numeric(filled.str.replace(',', '', regex=False), errors='coerce').dropna()
        if len(nums):
            info['stats'] = {'min': float(nums.min()), 'max': float(nums.max()), 'mean': round(float(nums.mean()), 4), 'sum': float(nums.sum())}
            hist, edges = _histogram(nums)
            info['histogram'] = {'counts': hist, 'edges': edges}
    info['suggestions'] = suggestions(name, raw, filled, kinds, n, info)
    return info


def _histogram(nums, bins=12):
    lo, hi = float(nums.min()), float(nums.max())
    if lo == hi:
        return [int(len(nums))], [lo, hi]
    width = (hi - lo) / bins
    import numpy as np
    idx = np.minimum(bins - 1, ((nums.to_numpy(float) - lo) / width).astype(int))
    counts = np.bincount(idx, minlength=bins).astype(int).tolist()
    return counts, [round(lo + i * width, 6) for i in range(bins + 1)]


def _lower_word(name):
    """'Order ID' -> 'order ID'."""
    return ' '.join(w if w.isupper() and len(w) > 1 else w.lower() for w in str(name).split())


def suggestions(name, raw, filled, kinds, n, info):
    out = []

    def add(tool, reason, count, params=None, columns=None):
        """reason is a sentence with {n} where the count goes: '{n} cells have extra spaces'."""
        if count:
            n_ = int(count)
            if isinstance(reason, tuple):  # (many, one) when the singular isn't just a dropped s
                reason = reason[1] if n_ == 1 else reason[0]
            text_ = reason.format(n=f'{n_:,}')
            if n_ == 1:  # '1 cell has', '1 order ID appears', '1 entry is', not '1 cells have'
                verbs = {'have': 'has', 'are': 'is', "aren't": "isn't", 'contain': 'contains', 'appear': 'appears'}
                text_ = re.sub(r"^1 (.+?)(ies|s) (have|are|aren't|contain|appear)\b",
                               lambda m: f"1 {m[1]}{'y' if m[2] == 'ies' else ''} {verbs[m[3]]}", text_)
            out.append({'tool': tool, 'reason': text_, 'count': n_, 'columns': columns or [name], 'params': params or {}})

    add('trim', '{n} cells have extra spaces', (raw.ne(raw.str.strip()) | raw.str.contains('  ', regex=False)).sum())
    add('repair', '{n} cells contain broken characters such as Ã or â€', filled.map(suspicious).sum())
    kind = info['kind']
    lowered = name.casefold()
    if kind == 'email' or 'email' in lowered:
        add('clean_email', '{n} emails have capitals or spaces', filled[filled.ne(filled.str.strip().str.lower())].count())
        add('email', ("{n} entries aren't valid email addresses", "1 entry isn't a valid email address"), (~filled.str.strip().str.match(EMAIL_FULL)).sum())
    looks_written_as_phones = filled.str.contains(r'[()\-. +]', regex=True).mean() >= 0.3
    if 'phone' in lowered or kind == 'phone' and looks_written_as_phones:  # 10-digit NPIs and account numbers aren't phones
        formatted = filled.map(rules.normalize_phone)
        add('phone', '{n} phone numbers are written differently from the rest', (formatted.ne(filled) & formatted.ne('INVALID PHONE')).sum())
    idl = rules.id_label()
    if kind == 'id' or idl.casefold() in lowered or re.search(r'\bids?\b', lowered):
        normalized = filled.map(rules.normalize_id)
        add('normalize_id', f'{{n}} {idl}s aren\'t in the standard form', (normalized.ne(filled) & normalized.ne(rules.invalid_id_text())).sum())
        dupes = filled[filled.duplicated(keep=False)]
        if dupes.nunique() <= 0.2 * max(filled.nunique(), 1):
            # when most IDs repeat, the table holds several records per person (one per term, order...): that is
            # its shape, not a mistake. Only a few repeating IDs look like accidental duplicates.
            add('duplicates', '{n} ' + _lower_word(name) + 's appear more than once', dupes.nunique(), {'output': 'Duplicate count'})
    if kind == 'number' or kinds.get('number', 0) / n > 0.8:
        add('numeric', '{n} numbers are stored as text with commas', filled.str.contains(',', regex=False).sum(), {'thousands': True})
    if kind == 'date' or kinds.get('date', 0) / n > 0.6:
        shapes = Counter()
        for v, c in filled.value_counts().items():
            shapes[shape(v)] += int(c)
        if len(shapes) > 1:
            add('date', f'Dates are written {len(shapes)} different ways ({{n}} cells differ from the most common)', sum(shapes.values()) - shapes.most_common(1)[0][1])
    if kind in ('text', 'mixed') and re.search(r'name', lowered):
        caps = filled[filled.str.fullmatch(r"[A-Z][A-Z .,'’-]+") | filled.str.fullmatch(r"[a-z][a-z .,'’-]+")]
        add('proper', '{n} names are all capitals or all lowercase', len(caps))
    if kind == 'mixed':
        expected = {k for k, words in (('email', ('email', 'e-mail')), ('phone', ('phone', 'cell', 'mobile')), ('id', (idl.casefold(), ' id')))
                    if any(w in ' ' + lowered for w in words)}
        main_kind = kinds.most_common(1)[0][0] if kinds else ''
        strays = sum(kinds.get(k, 0) for k in ('email', 'phone', 'id') if k not in expected and k != main_kind) / n
        if strays >= 0.05:
            add('route_values', 'About {n} cells hold an email, phone or ID that belongs in another column', round(strays * len(filled)))
    return out


def table(frame):
    cols = [c for c in frame.columns if c not in set(frame.attrs.get('workbench_review_columns', []))]
    data = frame[cols].apply(texts)
    empty_cols = [c for c in cols if data[c].str.strip().eq('').all()]
    dup_rows = int(data.duplicated(keep='first').sum()) if len(cols) else 0
    checks = {}
    for c in frame.attrs.get('workbench_review_columns', []):
        if c in frame:
            values = texts(frame[c])
            bad = values[values.str.contains(r'^(?:CHECK|INVALID)|CHECK [A-Z]+:', regex=True)]
            checks[c] = int(len(bad))
    return {'rows': len(frame), 'columns': len(cols), 'empty_columns': empty_cols,
            'duplicate_rows': dup_rows, 'checks': checks}


def quality(frame, limit=500):
    """The separate quality report: every flagged diagnostic with its row number."""
    items = []
    stale = {}
    for c in frame.attrs.get('workbench_review_columns', []):
        if c not in frame:
            continue
        values = texts(frame[c])
        if values.str.startswith('RECHECK').any():
            stale[c] = int(values.str.startswith('RECHECK').sum())
        mask = values.str.contains(r'^(?:CHECK|INVALID)|CHECK [A-Z]+:', regex=True)
        for i in frame.index[mask][:limit]:
            items.append({'row': int(frame.index.get_loc(i)) + 2, 'check': c, 'message': values[i]})
    counts = Counter(item['check'] for item in items)
    return {'items': items[:limit], 'by_check': dict(counts), 'total': len(items), 'stale': stale}
