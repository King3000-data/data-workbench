"""Standard cleanup: look at every column, propose the usual fixes, run them as one change.

Detection is conservative: a fix is proposed only when the column's heading or most of its
values say what it holds, and only when some cells would actually change.
"""
import re
import pandas as pd
from . import rules
import numpy as np
from .text import text, texts, suspicious

REVIEW = 'workbench_review_columns'
ORDER = ['repair', 'trim', 'proper', 'normalize_id', 'clean_email', 'phone']
LABELS = {
    'repair': 'Repair broken characters', 'trim': 'Remove extra spaces', 'proper': 'Capitalize names',
    'normalize_id': 'Standardize {id}s', 'clean_email': 'Lowercase and trim emails', 'phone': 'Format phone numbers',
}
DEFAULT_ON = {k: True for k in ORDER}
EMAIL = re.compile(r'^\s*[^\s@]+@[^\s@]+\.[^\s@]+\s*$')
NAME_HEAD = re.compile(r'name|first|last|middle|surname|given|preferred|(student|patient|customer|client|member|employee|person|applicant|resident|participant|guest|buyer|seller)\b(?!.*(id|number|#|\bno\b|type|status|count))', re.I)
YES_NO_WORDS = {'y', 'n', 'yes', 'no', 'true', 'false', 't', 'f', 'none', 'n/a', 'unknown'}
NOT_NAME_HEAD = re.compile(r'user ?name|file ?name|course|program|major|department|dept|school|college|term|campus|advisor email', re.I)
NAME_VALUE = re.compile(r"^[^\W\d_]+(?:['’.\- ][^\W\d_]+)*,?(?: [^\W\d_]+(?:['’.\-][^\W\d_]+)*\.?){0,4}$")


def _sample(values, n=2500):
    blank = [u for u in pd.unique(values) if isinstance(u, str) and not u.strip()]  # '', '   ': each distinct value checked once
    filled = values[~values.isin(blank)] if blank else values
    return filled if len(filled) <= n else filled.sample(n, random_state=7)


def detect(name, values):
    """What a column holds: name, id, email, phone or None."""
    head = name.casefold()
    sample = _sample(values)
    if not len(sample):
        return None
    counts = sample.value_counts()
    if len(counts) > 800:
        counts = counts.iloc[:800]  # 800 different values tell a name or phone column apart as well as 4,000
    total = counts.sum()
    share = lambda test: sum(c for v, c in counts.items() if test(v)) / total  # each distinct value tested once
    if 'email' in head or 'e-mail' in head or share(lambda v: bool(EMAIL.match(v))) >= 0.8:
        return 'email'
    idl = rules.id_label().casefold()
    id_head = idl in head or re.search(r'(^|[^a-z])(l ?#|l ?number|id|student ?(number|no))([^a-z]|$)', head)
    id_share = share(lambda v: bool(rules.looks_like_id(v)) or rules.normalize_id(v) != rules.invalid_id_text())
    if id_head and id_share >= 0.5 or id_share >= 0.85:
        return 'id'
    split = lambda v: re.split(r'\s*(?:ext\.?|x|#)\s*', v, flags=re.I)[0]
    phone_share = share(lambda v: bool(rules.phone_digits(split(v))))
    formatted_share = share(lambda v: bool(re.search(r'[()\-. +]', v.strip())) and bool(rules.phone_digits(split(v))))
    phone_head = re.search(r'phone|mobile|cell|tel\b', head)
    if phone_head and phone_share >= 0.3 or phone_share >= 0.8 and formatted_share >= 0.3:
        return 'phone'
    if NOT_NAME_HEAD.search(head):
        return None
    if len(counts) < 5 and 'name' not in head or share(lambda v: v.strip().casefold() in YES_NO_WORDS) >= 0.5:
        return None  # Prime Member: Yes/No, Member Type: Gold/Silver are answers, not people's names
    name_share = share(lambda v: bool(NAME_VALUE.match(v.strip())) and len(v) <= 60)
    # without a name heading, it must also look like a list of people: many different values (Procedure has
    # ten repeated values like "Knee arthroscopy"; a Name column has a different value on most rows)
    many = len(counts) >= min(0.3 * total, 40)
    if (NAME_HEAD.search(head) and name_share >= 0.6) or name_share >= 0.9 and share(lambda v: ' ' in v) >= 0.6 and many:
        return 'name'
    return None


def plan(frame, enabled=None, kinds=None):
    """Proposed fixes, one per column and action, with how many cells each would change."""
    enabled = dict(DEFAULT_ON, **(enabled or {}))
    hidden = set(frame.attrs.get(REVIEW, []))
    items = []
    for col in [c for c in frame.columns if c not in hidden]:
        values = texts(frame[col])
        kind = detect(col, values)
        if kinds is not None:
            kinds[col] = kind
        # Work on each distinct value once, weighted by how often it occurs: exact and fast on big tables.
        counts = values.value_counts(sort=False)
        u = pd.Series(counts.index.astype(str), dtype=object)
        n = counts.to_numpy()
        stripped = u.str.replace(r'\s+', ' ', regex=True).str.strip()
        total = lambda mask: int(n[np.asarray(mask, bool)].sum())

        def add(tool, count, reason, params=None):
            if count:
                items.append({'id': f'{tool}:{col}', 'tool': tool, 'column': col, 'kind': kind, 'count': int(count),
                              'reason': reason, 'params': params or {}, 'on': bool(enabled.get(tool, True))})
        add('repair', total(u.map(suspicious)), 'cells contain broken characters such as Ã or â€™')
        add('trim', total(u.ne(stripped)), 'cells have extra spaces')
        if kind == 'name':
            from .text import smart_capitalize_name
            fixed = stripped.map(lambda v: smart_capitalize_name(v)[0])
            add('proper', total(fixed.ne(stripped)), 'names in all capitals, all lowercase or mixed', {'name_rules': True})
        elif kind == 'id':
            normalized = stripped.map(rules.normalize_id)
            bad = total(normalized.eq(rules.invalid_id_text()))
            add('normalize_id', total(normalized.ne(stripped) & normalized.ne(rules.invalid_id_text())),
                f'IDs written different ways' + (f'; {bad} cannot be fixed and will be flagged' if bad else ''))
        elif kind == 'email':
            add('clean_email', total(stripped.ne(stripped.str.lower())), 'emails with capitals')
        elif kind == 'phone':
            formatted = stripped.map(rules.normalize_phone)
            bad = total(formatted.eq('INVALID PHONE'))
            add('phone', total(formatted.ne(stripped) & formatted.ne('INVALID PHONE')),
                'phone numbers in different formats' + (f'; {bad} are not valid and will be flagged' if bad else ''))
    items.sort(key=lambda it: (ORDER.index(it['tool']), list(frame.columns).index(it['column'])))
    for it in items:
        it['label'] = LABELS[it['tool']].format(id=rules.id_label())
    return items


def steps(items):
    """Turn the chosen plan items into engine steps, one per action (columns grouped)."""
    grouped = {}
    for it in items:
        if not it.get('on', True):
            continue
        key = (it['tool'], tuple(sorted(it.get('params', {}).items())))
        grouped.setdefault(key, {'operation': it['tool'], 'name': LABELS[it['tool']].format(id=rules.id_label()),
                                 'columns': [], 'params': dict(it.get('params', {}))})['columns'].append(it['column'])
    return sorted(grouped.values(), key=lambda s: ORDER.index(s['operation']))


def everything(frame):
    """Every standard fix switched on, plus consistent name order. Returns (plan items, engine steps)."""
    from . import registry
    kinds = {}
    items = plan(frame, {k: True for k in ORDER}, kinds)
    for it in items:
        it['on'] = True
    out = steps(items)
    for st in out:  # one click must never replace a real phone number or ID with the word INVALID
        if st['operation'] in ('normalize_id', 'phone'):
            st.setdefault('params', {})['keep_invalid'] = True
    hidden = set(frame.attrs.get(REVIEW, []))
    extra = []
    for col in [c for c in frame.columns if c not in hidden]:
        if (kinds[col] if col in kinds else detect(col, texts(frame[col]))) != 'name':
            continue
        values = texts(frame[col])
        filled = values.str.strip()
        filled = filled[filled.ne('')]
        if not len(filled):
            continue
        comma = float(filled.str.contains(',').mean())
        if 0.02 <= comma <= 0.98:  # a mix of "Last, First" and "First Last": follow what most rows already do
            order_ = 'Last, First Middle' if comma > 0.5 else 'First Middle Last'
            tool = registry.find('name_order')
            p = registry.defaults(tool)
            p.update({'order': order_, 'output': col, 'replace': True})
            n = int(filled.str.contains(',').sum() if comma <= 0.5 else (~filled.str.contains(',')).sum())
            extra.append({'operation': 'name_order', 'name': f'Make name order consistent ({order_})', 'columns': [col], 'params': p})
            items.append({'id': f'name_order:{col}', 'tool': 'name_order', 'column': col, 'kind': 'name', 'count': n, 'on': True,
                          'label': 'Make name order consistent', 'reason': f'{n} names written the other way round'})
    # names are put in one order before they are capitalised
    first = [s for s in out if s['operation'] in ('repair', 'trim')]
    rest = [s for s in out if s['operation'] not in ('repair', 'trim')]
    return items, first + extra + rest
