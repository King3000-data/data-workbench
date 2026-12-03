"""Connect two tables: find the columns that link them and show how well they match.

Before you join anything you see the match rate both ways, rows that would find no partner,
keys that repeat (one-to-many), and near misses that would match if formatting were cleaned up.
"""
from collections import Counter
import re
import pandas as pd
from .text import texts
from . import rules
from .text import text

REVIEW = 'workbench_review_columns'


def data_cols(frame):
    hidden = set(frame.attrs.get(REVIEW, []))
    return [c for c in frame.columns if c not in hidden]


def norm(value, ids=True):
    v = re.sub(r'\s+', ' ', text(value)).strip().casefold()
    if ids and v:
        n = rules.normalize_id(v)
        if n != rules.invalid_id_text():
            return n.casefold()
    return v


def loose(value):
    """Ignore all punctuation and spaces: used only to report near misses."""
    return re.sub(r'[^0-9a-z]+', '', text(value).casefold())


def keys(frame, columns, ids=True):
    parts = [frame[c].map(lambda v: norm(v, ids)) for c in columns]
    joined = parts[0] if len(parts) == 1 else pd.Series(list(zip(*parts)), index=frame.index).map(lambda t: '␟'.join(t))
    blank = parts[0].eq('') if len(parts) == 1 else pd.Series([any(x == '' for x in t) for t in zip(*parts)], index=frame.index)
    return joined.where(~blank, None)


_SAMPLES = {}


def suggest(left, right, limit=4):
    """Column pairs whose values overlap the most (works even when headings differ)."""
    normed = {}

    def normal(frame, c):  # each column normalised once, each distinct value once
        key = (id(frame), c)
        if key not in normed:
            col = frame[c]
            seen = {u: norm(u) for u in pd.unique(col)}
            normed[key] = col.map(seen)
        return normed[key]

    def sample(frame, c):
        # remembered between calls (one click compares this table with every open file): same values, same sample
        from .smartclean import _fingerprint
        key = (id(rules._cache), str(c), len(frame), _fingerprint(frame[c]))
        if key in _SAMPLES:
            vals_set, filled = _SAMPLES[key]
            filled_count[(id(frame), c)] = filled
            return vals_set
        col = frame[c]
        filled = int(texts(col).str.strip().ne('').sum())
        uniq = pd.Series(pd.unique(col))
        if len(uniq) > 4000:  # normalise a sample of the distinct values, not every cell
            uniq = uniq.sample(4000, random_state=3)
        vals = pd.Series(list({norm(u) for u in uniq} - {''}), dtype=object)
        out = set(vals.sample(min(len(vals), 3000), random_state=3)) if len(vals) else set()
        if len(_SAMPLES) > 4000:
            _SAMPLES.clear()
        _SAMPLES[key] = (out, filled)
        filled_count[(id(frame), c)] = filled
        return out
    filled_count = {}
    lcols = [c for c in data_cols(left)][:60]
    rcols = [c for c in data_cols(right)][:60]
    lsets = {c: sample(left, c) for c in lcols}
    rsets = {c: sample(right, c) for c in rcols}
    out = []
    # a link must be able to tell rows apart: Yes/No or Level-style columns share values but identify nothing
    def filled_of(frame, c):
        key = (id(frame), c)
        if key not in filled_count:
            filled_count[key] = int(normal(frame, c).ne('').sum())
        return filled_count[key]

    def keyish(frame, c, s):
        filled = filled_of(frame, c)
        return len(s) >= 2 and (len(s) >= max(10, int(0.05 * min(filled, 3000))) or len(s) >= 0.5 * filled)
    def lookup_key(frame, c, s):
        # a small reference table's key: every value once (9 doctors by NPI, 6 hubs by code), values that look like
        # IDs or codes rather than Yes/No words
        filled = filled_of(frame, c)
        return len(s) >= 3 and len(s) == filled and sum(1 for v in s if re.search(r'\d', v) or 2 <= len(v) <= 8 and v not in ('yes', 'no', 'true', 'false')) >= 0.8 * len(s)
    small = {rc: lookup_key(right, rc, rs) for rc, rs in rsets.items()}
    for lc, ls in lsets.items():
        lkey = keyish(left, lc, ls)
        for rc, rs in rsets.items():
            if not (lkey and keyish(right, rc, rs) or small[rc] and len(ls) >= 3 and len(ls & rs) >= 0.8 * len(ls)):
                continue
            shared = len(ls & rs)
            if not shared:
                continue
            score = shared / min(len(ls), len(rs))
            distinct = min(len(ls), len(rs)) / max(1, max(len(left), len(right)))
            if score >= 0.2:
                same_name = re.sub(r'[^0-9a-z]', '', lc.casefold()) == re.sub(r'[^0-9a-z]', '', rc.casefold())
                out.append({'left': lc, 'right': rc, 'overlap': round(score, 3), 'shared': shared, 'lookup': bool(small[rc] and not lkey),
                            'rank': score + 0.5 * min(distinct * 5, 1) + (0.2 if same_name else 0)})
    out.sort(key=lambda x: -x['rank'])
    return out[:limit]


def diagnose(left, lkeys, right, rkeys, ids=True, sample=25):
    if not lkeys or len(lkeys) != len(rkeys):
        raise ValueError('Choose matching columns on both sides.')
    for c in lkeys:
        if c not in left:
            raise ValueError('Missing column: ' + c)
    for c in rkeys:
        if c not in right:
            raise ValueError('Missing column in the other table: ' + c)
    lk, rk = keys(left, lkeys, ids), keys(right, rkeys, ids)
    lcount, rcount = Counter(lk.dropna()), Counter(rk.dropna())
    lset, rset = set(lcount), set(rcount)
    l_match = lk.isin(rset)
    r_match = rk.isin(lset)
    l_dupes = {k: n for k, n in lcount.items() if n > 1}
    r_dupes = {k: n for k, n in rcount.items() if n > 1}
    if l_dupes and r_dupes:
        kind = 'many-to-many'
    elif r_dupes:
        kind = 'one-to-many'
    elif l_dupes:
        kind = 'many-to-one'
    else:
        kind = 'one-to-one'
    loose_right = {}
    if len(lkeys) == 1:
        for v in right[rkeys[0]]:
            loose_right.setdefault(loose(v), v)
    near = []
    unmatched_left = left.index[~l_match & lk.notna()]
    if loose_right:
        for i in unmatched_left[:5000]:
            hit = loose_right.get(loose(left.at[i, lkeys[0]]))
            if hit is not None and loose(hit):
                near.append({'row': int(left.index.get_loc(i)) + 2, 'value': text(left.at[i, lkeys[0]]), 'other': text(hit)})
    def rows(frame, mask, cols):
        idx = frame.index[mask][:sample]
        return [{'row': int(frame.index.get_loc(i)) + 2, 'key': ' | '.join(text(frame.at[i, c]) for c in cols)} for i in idx]
    return {
        'kind': kind,
        'left': {'rows': len(left), 'blank': int(lk.isna().sum()), 'distinct': len(lset), 'matched': int(l_match.sum()),
                 'unmatched': int((~l_match & lk.notna()).sum()), 'duplicate_keys': len(l_dupes),
                 'unmatched_sample': rows(left, ~l_match & lk.notna(), lkeys),
                 'duplicate_sample': [{'key': k, 'count': n} for k, n in Counter(l_dupes).most_common(10)]},
        'right': {'rows': len(right), 'blank': int(rk.isna().sum()), 'distinct': len(rset), 'matched': int(r_match.sum()),
                  'unmatched': int((~r_match & rk.notna()).sum()), 'duplicate_keys': len(r_dupes),
                  'unmatched_sample': rows(right, ~r_match & rk.notna(), rkeys),
                  'duplicate_sample': [{'key': k, 'count': n} for k, n in Counter(r_dupes).most_common(10)]},
        'near_misses': {'count': len(near), 'sample': near[:sample]},
        'ids_normalized': ids,
        'exact_matched': int(keys(left, lkeys, False).isin(set(keys(right, rkeys, False).dropna())).sum()) if ids else int(l_match.sum()),
    }


def unmatched(left, lkeys, right, rkeys, side='left', ids=True):
    """Rows on one side with no partner on the other (for a new table)."""
    lk, rk = keys(left, lkeys, ids), keys(right, rkeys, ids)
    if side == 'left':
        return left.loc[~lk.isin(set(rk.dropna())) & lk.notna(), data_cols(left)].reset_index(drop=True)
    return right.loc[~rk.isin(set(lk.dropna())) & rk.notna(), data_cols(right)].reset_index(drop=True)
