"""Your own tools, added by dropping a .py file into the plugins folder.

A plugin file defines TOOL (same schema as the built-in catalog) and run():

    TOOL = {
        'id': 'initials',                      # unique, letters/digits/_ only
        'label': 'Make initials',
        'description': 'Jane Ann Smith -> JAS',
        'columns': {'min': 1},
        'params': [{'key': 'output', 'label': 'New column name', 'type': 'text', 'default': 'Initials'}],
    }

    def run(table, columns, params):
        # table: pandas DataFrame (text values) of the rows in scope
        # return the changed DataFrame (same rows/index); add or change columns as you like
        out = table.copy()
        out[params['output']] = table[columns[0]].map(lambda v: ''.join(w[0] for w in str(v).split()).upper())
        return out

Plugins run locally like any other Python code you install, so only add files you trust.
"""
from copy import deepcopy
import importlib.util
import re
from pathlib import Path
from .rules import APP_DIR

PLUGIN_DIR = APP_DIR / 'plugins'
EXAMPLE_NAME = 'example_initials.py'
_loaded = {}
_errors = {}


def example_source():
    doc = __doc__
    start = doc.index('    TOOL = {')
    end = doc.index('Plugins run locally')
    body = '\n'.join(line[4:] if line.startswith('    ') else line for line in doc[start:end].rstrip().splitlines())
    return '"""Example Data Workbench plugin. Copy this file to make your own tool."""\n' + body + '\n'


def ensure_folder(folder=None):
    folder = Path(folder or PLUGIN_DIR)
    folder.mkdir(parents=True, exist_ok=True)
    example = folder / EXAMPLE_NAME
    if not any(folder.glob('*.py')):
        example.write_text(example_source(), encoding='utf-8')
    return folder


def load(folder=None):
    """(Re)load every plugin. Broken files are reported, never fatal."""
    global _loaded, _errors
    folder = Path(folder or PLUGIN_DIR)
    loaded, errors = {}, {}
    if folder.is_dir():
        for path in sorted(folder.glob('*.py')):
            if path.name.startswith('_'):
                continue
            try:
                spec = importlib.util.spec_from_file_location('dw_plugin_' + path.stem, path)
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                tool = deepcopy(getattr(module, 'TOOL'))
                run = getattr(module, 'run')
                if not isinstance(tool, dict) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,40}', str(tool.get('id', ''))):
                    raise ValueError("TOOL needs an 'id' made of letters, digits and _")
                if not callable(run):
                    raise ValueError('run(table, columns, params) is missing')
                tool_id = 'plugin_' + tool['id']
                if tool_id in loaded:
                    raise ValueError('Another plugin already uses the id ' + tool['id'])
                tool.update(id=tool_id, group='plugins', builtin=False, plugin=path.name)
                tool.setdefault('label', tool['id'])
                tool.setdefault('description', '')
                tool.setdefault('columns', {'min': 0})
                tool.setdefault('params', [])
                tool.setdefault('icon', '★')
                tool.setdefault('table', False)
                tool.setdefault('check', False)
                loaded[tool_id] = (tool, run)
            except Exception as exc:  # report and continue
                errors[path.name] = f'{type(exc).__name__}: {exc}'
    _loaded, _errors = loaded, errors
    return tools(), dict(errors)


def tools():
    return [deepcopy(tool) for tool, _ in _loaded.values()]


def errors():
    return dict(_errors)


def is_plugin(op):
    return op in _loaded


def run(frame, step, rows=None):
    tool, func = _loaded[step['operation']]
    from .files import data_only
    from .history import TableSession
    columns = list(step.get('columns', []))
    missing = [c for c in columns if c not in frame]
    if missing:
        raise ValueError('Missing input column: ' + ', '.join(missing))
    if tool['columns'].get('min', 0) > len(columns):
        raise ValueError('Choose input columns.')
    review = list(frame.attrs.get('workbench_review_columns', []))
    base = TableSession.invalidate_checks(frame.copy())
    work = data_only(base) if review else base.copy()
    scoped = work if rows is None else work.loc[list(rows)]
    result = func(scoped.copy(), columns, deepcopy(step.get('params', {})))
    import pandas as pd
    if not isinstance(result, pd.DataFrame):
        raise ValueError('The plugin must return a table (DataFrame).')
    if not result.index.equals(scoped.index):
        if rows is not None:
            raise ValueError('This plugin changes rows, so run it on the entire table.')
        out = result.reset_index(drop=True)
        out.attrs = {k: v for k, v in frame.attrs.items() if k in ('workbench_numeric_columns',)}
        return out
    out = base.copy()
    for col in result.columns:
        if col not in out:
            out[col] = '' if rows is not None else result[col]
        if rows is None:
            out[col] = result[col]
        else:
            out[col] = out[col].astype(object)
            out.loc[result.index, col] = result[col]
    dropped = [c for c in work.columns if c not in result.columns]
    if dropped and rows is None:
        out = out.drop(columns=dropped)
    return out
