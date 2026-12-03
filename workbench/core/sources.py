"""Tables that come from somewhere and can be refreshed: one file, or every file in a folder.

Combining a folder lines up columns by name, ignoring case, spaces and punctuation
("Student ID", "StudentID" and "student_id" become one column), remembers any renames you make,
and adds a column saying which file each row came from.
"""
from collections import Counter, OrderedDict
from fnmatch import fnmatch
from pathlib import Path
import re
import pandas as pd
from . import files
from .files import read_table

TABLE_TYPES = {'.csv', '.xlsx', '.xlsm', '.xls'}
SOURCE_COL = 'Source file'
SHEET_COL = 'Source sheet'


def header_key(name):
    return re.sub(r'[^0-9a-z]+', '', str(name).casefold())


def scan(folder, pattern='*', subfolders=False):
    folder = Path(folder).expanduser()
    if not folder.is_dir():
        raise ValueError('Folder not found: ' + str(folder))
    walker = folder.rglob('*') if subfolders else folder.glob('*')
    files = []
    for p in walker:
        if (p.is_file() and p.suffix.lower() in TABLE_TYPES and not p.name.startswith(('~$', '.'))
                and fnmatch(p.name.casefold(), (pattern or '*').casefold()) and '(cleaned' not in p.name):
            files.append(p)
    return sorted(files, key=lambda p: str(p).casefold())


def _sheets(path, wanted):
    if path.suffix.lower() == '.csv':
        return [None]
    names = files.sheet_names(path)
    if wanted == '*':
        return names
    if wanted:
        match = [n for n in names if n.casefold() == str(wanted).casefold()]
        return match  # files without that sheet are reported, not guessed
    return names[:1]


def combine(folder, pattern='*', subfolders=False, sheet=None, renames=None, add_source=True):
    """Read and stack every matching file. Returns (table, report)."""
    renames = {header_key(k): v for k, v in (renames or {}).items() if str(v).strip()}
    files = scan(folder, pattern, subfolders)
    if not files:
        raise ValueError('No CSV or Excel files in that folder match ' + repr(pattern or '*') + '.')
    parts, report = [], []
    variants = OrderedDict()  # key -> Counter of original spellings
    for path in files:
        rel = str(path.relative_to(Path(folder).expanduser()))
        try:
            sheets = _sheets(path, sheet)
        except Exception as exc:
            report.append({'file': rel, 'rows': 0, 'columns': [], 'error': f'Could not open: {exc}'})
            continue
        if not sheets:
            report.append({'file': rel, 'rows': 0, 'columns': [], 'error': f'No sheet named {sheet!r}'})
            continue
        for sh in sheets:
            try:
                frame = read_table(path, sh).fillna('')
            except Exception as exc:
                report.append({'file': rel, 'sheet': sh, 'rows': 0, 'columns': [], 'error': str(exc)})
                continue
            frame.columns = [str(c).strip() for c in frame.columns]
            keys = []
            for c in frame.columns:
                k = header_key(c) or c
                variants.setdefault(k, Counter())[c] += 1
                keys.append(k)
            if len(set(keys)) != len(keys):
                report.append({'file': rel, 'sheet': sh, 'rows': len(frame), 'columns': list(frame.columns),
                               'error': 'Two columns in this file have the same name once spacing/case is ignored; skipped.'})
                continue
            frame.columns = keys
            if add_source:
                frame[SOURCE_COL] = rel
                if sheet == '*':
                    frame[SHEET_COL] = sh
            parts.append(frame)
            report.append({'file': rel, 'sheet': sh, 'rows': len(frame), 'columns': [c for c in frame.columns if c not in (SOURCE_COL, SHEET_COL)], 'error': None})
    if not parts:
        raise ValueError('None of the files could be read. ' + '; '.join(f"{r['file']}: {r['error']}" for r in report[:5]))
    names = {k: renames.get(k) or c.most_common(1)[0][0] for k, c in variants.items()}
    order = list(variants)
    table = pd.concat(parts, ignore_index=True, sort=False).fillna('')
    extra = [c for c in (SOURCE_COL, SHEET_COL) if c in table.columns]
    table = table[[k for k in order if k in table.columns] + extra]
    table.columns = [names.get(k, k) for k in table.columns[:len(table.columns) - len(extra)]] + extra
    used = [r for r in report if not r['error']]
    columns = []
    for k in order:
        present = sum(1 for r in used if k in r['columns'])
        columns.append({'name': names[k], 'key': k, 'files': present, 'of': len(used),
                        'spellings': [v for v, _ in variants[k].most_common()]})
    for r in report:
        r['columns'] = [names.get(c, c) for c in r['columns']]
    return table, {'files': report, 'columns': columns, 'rows': len(table)}


def load(spec):
    """Re-read a source: {'kind': 'file', path, sheet} or {'kind': 'folder', folder, pattern, subfolders, sheet, renames}."""
    if spec['kind'] == 'file':
        path = Path(spec['path'])
        sheet = spec.get('sheet')
        frame = read_table(path, None if path.suffix.lower() == '.csv' else sheet).fillna('')
        frame.columns = [str(c).strip() for c in frame.columns]
        return frame, None
    if spec['kind'] == 'folder':
        return combine(spec['folder'], spec.get('pattern', '*'), spec.get('subfolders', False), spec.get('sheet'),
                       spec.get('renames'), spec.get('add_source', True))
    raise ValueError('Unknown source.')
