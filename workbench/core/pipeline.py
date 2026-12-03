"""Run steps (built-in or plugin) and describe exactly what a step would change."""
from copy import deepcopy
import pandas as pd
from . import operations, plugins
from .text import text, texts

REVIEW = 'workbench_review_columns'


STALE = 'RECHECK'


def run_step(frame, step, references=None, rows=None):
    if str(step.get('operation', '')).startswith('smart_'):
        from . import smartclean
        return keep_valid_checks(frame, smartclean.run(frame, step, references))
    if plugins.is_plugin(step.get('operation')):
        out = plugins.run(frame, step, rows)
    else:
        out = operations.apply_step(frame, step, references, rows)
    return keep_valid_checks(frame, out)


def keep_valid_checks(before, after):
    """The engine marks every earlier check as RECHECK after any change. A check whose own
    column did not change (same rows, same values) is still correct, so restore it."""
    review = before.attrs.get(REVIEW, [])
    if not review or len(before) != len(after) or not before.index.equals(after.index):
        return after
    restored = None
    for c in review:
        if c not in before or c not in after:
            continue
        owner = c.split(' • ', 1)[0]
        if owner not in before or owner not in after or not texts(before[owner]).equals(texts(after[owner])):
            continue
        now = texts(after[c])
        if now.str.startswith(STALE).any() and not texts(before[c]).str.startswith(STALE).all():
            if restored is None:
                restored = after.copy()
                restored.attrs = after.attrs
            restored[c] = before[c].values
    return after if restored is None else restored


def run(frame, steps, references=None, rows=None):
    """All-or-nothing: evaluate on a copy; the caller commits the result once."""
    out = frame.copy(deep=True)
    active = [s for s in steps if s.get('enabled', True)]
    if rows is not None and any(s['operation'] in operations.ROW_CHANGERS for s in active[:-1]):
        raise ValueError('Put row-changing tools last when using selected or filtered rows.')
    for i, step in enumerate(active):
        try:
            out = run_step(out, step, references, rows)
        except Exception as exc:
            raise ValueError(f"Step {i + 1} ({step.get('name') or step['operation']}): {exc}") from exc
    return out


def data_columns(frame):
    hidden = set(frame.attrs.get(REVIEW, []))
    return [c for c in frame.columns if c not in hidden]


def summarize(before, after, sample=50):
    """What changed: rows, columns, cells, and a sample of changed rows."""
    b_cols, a_cols = data_columns(before), data_columns(after)
    added = [c for c in a_cols if c not in b_cols]
    removed = [c for c in b_cols if c not in a_cols]
    same_rows = len(before) == len(after) and before.index.equals(after.index)
    changed = {}
    changed_rows = []
    if same_rows:
        mask = pd.Series(False, index=after.index)
        for c in a_cols:
            if c in added:
                col_mask = texts(after[c]).ne('')
            elif c in b_cols:
                col_mask = texts(before[c]).ne(texts(after[c]))
            else:
                continue
            n = int(col_mask.sum())
            if n:
                changed[c] = n
                mask |= col_mask
        changed_rows = list(after.index[mask])
    touched = [c for c in a_cols if c in changed] or added
    rows = []
    if same_rows:
        for i in changed_rows[:sample]:
            rows.append({'row': int(i) + 2, 'cells': {c: {'before': text(before.at[i, c]) if c in before else None,
                                                        'after': text(after.at[i, c])} for c in touched}})
    else:
        for i in list(after.index)[:sample]:
            rows.append({'row': None, 'cells': {c: {'before': None, 'after': text(after.at[i, c])} for c in a_cols[:12]}})
    checks = {}
    for c in after.attrs.get(REVIEW, []):
        if c in after and (c not in before or not before[c].equals(after[c])):
            flagged = texts(after[c])
            if flagged.str.startswith(STALE).all():
                continue  # an older check that this change made stale; listed in the quality report
            bad = flagged[flagged.str.contains(r'^(?:CHECK|INVALID)|No match', regex=True)]
            checks[c] = {'flagged': int(len(bad)), 'top': bad.value_counts().head(5).to_dict()}
    return {
        'rows_before': len(before), 'rows_after': len(after),
        'columns_added': added, 'columns_removed': removed,
        'cells_changed': changed, 'changed_rows': len(changed_rows) if same_rows else None,
        'touched': touched if same_rows else a_cols[:12],
        'sample': rows, 'checks': checks,
    }


def prepare(step, tool=None):
    """Normalize a step coming from the interface."""
    step = deepcopy(step)
    step.setdefault('columns', [])
    step.setdefault('params', {})
    step.setdefault('references', [])
    if tool:
        from .registry import visible_params
        step['params'] = visible_params(tool, step['params'])
        step.setdefault('name', tool['label'])
    p = step['params']
    if step['operation'] == 'combine':
        p.setdefault('write_mode', 'Fill blanks only')
        p.setdefault('source_order', list(step['columns']))
    if step['operation'] == 'repair' and not p.get('misdecoded_as'):
        p.pop('misdecoded_as', None)
        p.pop('intended', None)
    if step['operation'] == 'repair':
        p['replacements'] = [tuple(x) for x in p.get('replacements', []) if x and x[0]]
    return step
