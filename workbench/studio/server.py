"""Data Workbench Studio: a local web server for the browser interface.

Listens on 127.0.0.1 only. Every API call must carry the session token printed into the
page, so other websites open in your browser cannot use it. Files never leave the machine.
"""
from copy import deepcopy
from datetime import datetime
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse, parse_qs, quote
import json
import mimetypes
import os
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import traceback
import uuid
import time
import pandas as pd

from ..core import rules, registry, plugins, insights, pipeline
from ..core.files import read_table, write_copy, data_only
from ..core import files
from ..core.workspace import Workspace, write_workbook
from ..core.recipes import RecipeStore, validate_recipe, input_fields, bind_recipe
from ..core.text import text, texts
from ..core.coordinates import column_letter
from ..core.function_catalog import FUNCTION_HELP
from ..core.cell_formats import display_value
from ..core import cleanup, sources, links, analyze, predict, report, sql, sample, briefing, nextvalue, rollup, smartclean, industries
from ..core.workspace import transfer

VERSION = '7.35'
PREDICTION_COLUMNS = ['Predicted chance (%)', 'Prediction level', 'Prediction reasons']
ROOT = Path(__file__).resolve().parents[2]
WEB = Path(__file__).resolve().parent / 'web'
TABLE_TYPES = {'.csv', '.xlsx', '.xlsm', '.xls'}
PROJECT = '.dwproj'
# Requests that only read: they don't wait behind a long job (Clean everything, a model) and don't block each
# other, so the table, its rows and the side panel stay responsive. Every change still runs one at a time.
READ_ONLY = {'docs', 'doc', 'rows', 'table_insights', 'column_insights', 'briefing', 'explain', 'analyze_options', 'analyze',
             'distribution', 'forecast', 'next_options', 'quality', 'report_defaults', 'sql_info', 'files', 'bootstrap'}
UNLOCKED = {'sql_run', 'sql_open', 'ping', 'client_error', 'busy', 'shutdown'}  # take the lock only to snapshot tables, so a long query never freezes the window
SAMPLE_ABOVE = 50000   # live previews on bigger tables use a sample (Apply always uses every row)
SAMPLE_SIZE = 20000
ROW_LOCAL = {'trim', 'repair', 'proper', 'lower', 'upper', 'punctuation', 'replace', 'name_order', 'extract_values',
             'extract_names', 'split', 'normalize_id', 'phone', 'clean_email', 'route_values', 'lookup_records', 'join',
             'update', 'compare_columns', 'required', 'email', 'pattern', 'allowed', 'numeric', 'date', 'format'}
REVIEW = 'workbench_review_columns'
# Public demo (python -m workbench.demo): requests that reach the computer's files, settings or other programs are
# switched off, so visitors can only use the built-in made-up sample data.
DEMO_BLOCKED = {'upload', 'open', 'files', 'combine_folder', 'new_table', 'project_save', 'project_open', 'save',
                'save_workbook', 'reveal', 'plugins_reload', 'open_folder', 'shutdown', 'busy', 'report_pdf'}
DEMO_MESSAGE = 'This is turned off in the public demo, which only uses the made-up sample data. Download Data Workbench to use your own files.'
DEMO_BODY_LIMIT = 2 * 1024 * 1024
DEMO_UI_SETTINGS = ('favorites', 'live_preview', 'theme', 'motion')  # the only settings a demo visitor can change (for their window only)
DEMO_MAX_ROWS = 200000


def sheet_guide(path, sheets):
    """For the sheet chooser: each sheet's size."""
    shapes = files.sheet_shapes(path) if str(path).lower().endswith(('.xlsx', '.xlsm')) else {}
    return {'sheets': [{'name': s, 'rows': (shapes.get(s) or (None, None))[0], 'columns': (shapes.get(s) or (None, None))[1],
                        'what': None} for s in sheets],
            'er_report': False}


class ApiError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


class Studio:
    """All open tables and their histories. One lock keeps edits consistent."""

    def __init__(self, recipes_path=None, upload_dir=None):
        self.lock = threading.RLock()
        self.workspace = Workspace()
        self.meta = {}  # doc id -> {path, sheet, log, filters_rev}
        self.recipes = RecipeStore(recipes_path or rules.APP_DIR / 'general_data_tools.json')
        self.upload_dir = Path(upload_dir or tempfile.mkdtemp(prefix='DataWorkbench_uploads_'))
        self.visible_cache = {}
        self._flights = {}  # (what, doc, revision, ...) -> [done event, result, error]: one computation per question
        self._flights_lock = threading.Lock()
        self.tickets = {}      # table id -> number of the newest preview/apply that arrived
        self._previews = {}    # table id -> the last preview, reused while nothing changes
        self.settings = rules.load()
        self.last_ping = time.time()
        self.last_bye = 0.0
        self.links = []
        self.next_models = {}  # doc id -> (model, report) for next-term numbers
        self.models = {}  # doc id -> (model, report); rebuilt on request, never saved (no data in projects)
        self.downloads = {}  # public demo: report id -> (file name, bytes)
        plugins.ensure_folder()
        plugins.load()

    # ------------------------------------------------------------------ docs
    def doc(self, doc_id):
        try:
            return self.workspace.get(doc_id)
        except StopIteration:
            raise ApiError('That table is no longer open.', 404)

    def unique_label(self, label, exclude=None):
        label = re.sub(r'\s+', ' ', str(label)).strip()[:60] or 'Table'
        names = {d.label.casefold() for d in self.workspace.documents if d.id != exclude}
        base, n = label, 2
        while label.casefold() in names:
            label = f'{base} ({n})'
            n += 1
        return label

    def once(self, key, fn):
        """Run fn once for this key; callers asking the same question meanwhile wait for that answer instead of
        working it out again side by side (the page asks for a table's insights from several places at once)."""
        with self._flights_lock:
            hit = self._flights.get(key)
            mine = hit is None
            if mine:
                hit = self._flights[key] = [threading.Event(), None, None]
                if len(self._flights) > 48:
                    for k in list(self._flights)[:16]:
                        if self._flights[k][0].is_set():
                            self._flights.pop(k, None)
        if mine:
            try:
                hit[1] = fn()
            except Exception as e:
                hit[2] = e
                with self._flights_lock:
                    self._flights.pop(key, None)  # don't remember failures
            finally:
                hit[0].set()
        else:
            hit[0].wait()
        if hit[2] is not None:
            raise hit[2]
        import copy
        return copy.deepcopy(hit[1])

    def add(self, frame, label, path=None, sheet=None, sources=(), source=None):
        frame = frame.copy()
        frame.columns = [str(c).strip() or f'Column {i + 1}' for i, c in enumerate(frame.columns)]
        seen = {}
        cols = []
        for c in frame.columns:  # duplicate headings get a suffix instead of failing
            if c in seen:
                seen[c] += 1
                c = f'{c} ({seen[c]})'
            else:
                seen[c] = 1
            cols.append(c)
        frame.columns = cols
        frame = frame.fillna('')
        doc = self.workspace.add(frame, self.unique_label(label), sources=sources or ([path] if path else []))
        self.meta[doc.id] = {'path': str(path) if path else None, 'sheet': sheet, 'log': [], 'opened': datetime.now().isoformat(timespec='seconds'),
                             'source': source or ({'kind': 'file', 'path': str(path), 'sheet': sheet} if path else None)}
        return doc

    @staticmethod
    def tidy(frame):
        """Text cells, unique non-blank headings (same rules as opening a file)."""
        frame = frame.copy().fillna('')
        cols, seen = [], {}
        for i, c in enumerate(frame.columns):
            c = str(c).strip() or f'Column {i + 1}'
            if c in seen:
                seen[c] += 1
                c = f'{c} ({seen[c]})'
            else:
                seen[c] = 1
            cols.append(c)
        frame.columns = cols
        return frame

    def open_path(self, path, sheet=None, all_sheets=False):
        path = Path(path).expanduser()
        if not path.is_file():
            raise ApiError('File not found: ' + str(path))
        if path.suffix.lower() == PROJECT:
            return self.open_project(path)
        if path.suffix.lower() not in TABLE_TYPES:
            raise ApiError('Open CSV or Excel files (.csv, .xlsx, .xls) or a Data Workbench project (.dwproj).')
        sheets = self.sheet_names(path)
        if sheet is None and len(sheets) > 1 and not all_sheets:
            return {'choose_sheet': sheets, 'path': str(path), 'about': sheet_guide(path, sheets)}
        chosen = sheets if all_sheets else [sheet or (sheets[0] if sheets else None)]
        opened, notes = [], []
        for name in chosen:
            frame = read_table(path, None if path.suffix.lower() == '.csv' else name)
            if frame.attrs.get('workbench_read_note'):
                notes.append(frame.attrs['workbench_read_note'])
            label = path.stem if len(sheets) <= 1 else f'{path.stem} · {name}'
            opened.append(self.add(frame, label, path=path, sheet=name))
        if self.upload_dir.resolve() in path.resolve().parents:  # dropped into the browser: no original to save beside
            for d in opened:
                self.meta[d.id]['path'] = None
                self.meta[d.id]['source'] = None
                self.meta[d.id]['uploaded'] = path.name
        else:
            self.remember(path)
        return {'opened': [d.id for d in opened], 'notes': notes}

    def sheet_names(self, path):
        path = Path(path)
        if path.suffix.lower() == '.csv':
            return ['CSV']
        return files.sheet_names(path)

    def remember(self, path):
        s = rules.current()
        recent = [str(path)] + [p for p in s['studio']['recent'] if p != str(path)]
        s['studio']['recent'] = recent[:12]
        try:
            self.settings = rules.save(s)
        except OSError:
            pass

    def describe(self, doc):
        df = doc.session.df
        review = df.attrs.get(REVIEW, [])
        cols = [c for c in df.columns if c not in review]
        visible = self.visible(doc)
        meta = self.meta.get(doc.id, {})
        return {
            'id': doc.id, 'label': doc.label, 'path': meta.get('path'), 'sheet': meta.get('sheet'),
            'columns': [{'name': c, 'letter': column_letter(i), 'numeric': c in df.attrs.get('workbench_numeric_columns', []),
                         'filtered': c in doc.session.filters} for i, c in enumerate(cols)],
            'review_columns': [c for c in review if c in df],
            'rows': len(df), 'visible': len(visible), 'revision': doc.session.revision,
            'can_undo': bool(doc.session.undo_stack), 'can_redo': bool(doc.session.redo_stack),
            'filters': doc.session.filters, 'query': doc.session.query,
            'dirty': doc.dirty, 'log': meta.get('log', [])[-200:],
            'saved_to': meta.get('saved_to'), 'uploaded': meta.get('uploaded'),
            'charts': meta.get('charts', []), 'model': meta.get('model'), 'has_model': doc.id in self.models,
            'source': meta.get('source'), 'replayable': sum(1 for e in meta.get('log', []) if e.get('step')),
            'manual_edits': sum(1 for e in meta.get('log', []) if not e.get('step') and str(e.get('name', '')).startswith('Edit')),
            **self.words(doc, df),
        }

    def words(self, doc, df):
        """How to talk about this table: what a row is (patients, orders, students…) and its time unit (month, quarter, term)."""
        key = (tuple(df.columns), len(df))
        hit = getattr(self, '_words', {}).get(doc.id)
        if hit and hit[0] == key:
            return hit[1]
        noun = briefing.noun_for(df)
        period = 'period'
        head = df.head(3000)
        for c in df.columns:
            v = texts(head[c]).str.strip()
            u = [x for x in v[v.ne('')].unique()[:81]]
            if 2 <= len(u) <= 80 and all(analyze.term_key(x) for x in u):
                period = briefing.period_word(u)[:-1] if briefing.period_word(u) != 'periods' else 'period'
                break
        if period == 'period':  # daily dates (order, discharge, service): Insights follows them by month
            info = {c: {'distinct': int(texts(head[c]).nunique()), 'filled': int(texts(head[c]).str.strip().ne('').sum()),
                        'sample': texts(head[c]).str.strip().unique()[:300]} for c in df.columns}
            if briefing._date_columns(head, info, len(head)):
                period = 'month'
        out = {'noun': noun, 'noun_one': briefing.singular(noun), 'period': period}
        self.__dict__.setdefault('_words', {})[doc.id] = (key, out)
        return out

    def visible(self, doc):
        key = (doc.id, doc.session.revision, json.dumps(doc.session.filters, sort_keys=True, default=str), doc.session.query)
        hit = self.visible_cache.get(doc.id)
        if hit and hit[0] == key:
            return hit[1]
        rows = doc.session.visible()
        self.visible_cache[doc.id] = (key, rows)
        return rows

    def rows(self, doc, start, count):
        df = doc.session.df
        review = set(df.attrs.get(REVIEW, []))
        cols = [c for c in df.columns if c not in review]
        visible = self.visible(doc)
        start = max(0, int(start))
        count = max(0, min(int(count), 1000))
        part = visible[start:start + count]
        block = df.loc[part, cols] if part else df.iloc[0:0][cols]
        flags = {}
        if review and part:  # cells that a check flagged, for highlighting
            for c in review:
                if c not in df:
                    continue
                owner = next((o for o in cols if c.startswith(o + ' • ')), None)
                if owner is None:
                    continue
                vals = texts(df.loc[part, c])
                for idx, v in vals.items():
                    if re.match(r'^(?:CHECK|INVALID)', v):
                        flags.setdefault(int(idx), {})[owner] = v
        formats = df.attrs.get('workbench_formats')
        out = []
        for idx, values in zip(part, block.itertuples(index=False, name=None)):
            if formats:  # show values the way Format cells set them (data itself is unchanged)
                shown = [display_value(df, idx, c) for c in cols]
            else:
                shown = [text(v) for v in values]
            out.append({'i': int(idx), 'n': int(df.index.get_loc(idx)) + 2, 'v': shown, 'f': flags.get(int(idx), {})})
        return {'start': start, 'total': len(visible), 'rows': out, 'revision': doc.session.revision}

    # ------------------------------------------------------------- tools
    def references(self, exclude=None):
        return {d.label: d.session.df for d in self.workspace.documents if d.id != exclude}

    def scope_rows(self, doc, scope):
        scope = scope or {}
        kind = scope.get('type', 'all')
        if kind == 'all':
            return None
        if kind == 'visible':
            rows = self.visible(doc)
            return None if len(rows) == len(doc.session.df) else rows
        if kind == 'selected':
            rows = [int(r) for r in scope.get('rows', [])]
            if not rows:
                raise ApiError('Select rows first, or choose All rows.')
            return rows
        raise ApiError('Unknown row scope.')

    def build_step(self, doc, step):
        if not isinstance(step, dict) or 'operation' not in step:
            raise ApiError('Choose a tool.')
        tool = registry.find(step['operation'], plugins.tools())
        step = pipeline.prepare(step, tool)
        p = step['params']
        cols = [c for c in doc.session.df.columns if c not in doc.session.df.attrs.get(REVIEW, [])]
        if step['operation'] == 'combine':
            p['target_exists'] = p.get('output') in cols
            p['source_order'] = list(step['columns'])
        if step['operation'] == 'update':
            for ref in step['references']:
                ref.setdefault('destinations', {c: c for c in ref.get('values', [])})
        if step['operation'] == 'append':
            for ref in step['references']:
                frame = self.references(doc.id).get(ref.get('alias'))
                if frame is not None and not ref.get('left'):
                    ref['left'] = [c for c in cols]
                    ref['right'] = [c for c in cols]
        return step

    def ticket(self, doc_id):
        """Number each preview and apply for a table as it arrives (see api_preview)."""
        with self._flights_lock:
            self.tickets[doc_id] = self.tickets.get(doc_id, 0) + 1
            return self.tickets[doc_id]

    def preview(self, doc, step, scope=None, sample=60, window=None):
        """What one step (or a list of steps) would change, without changing anything. The last result is kept per
        table: scrolling the table (a new window of rows to highlight) while nothing else changed reuses it instead of
        running the step again, which for a lookup against a big workbook took most of a minute each time."""
        steps = [self.build_step(doc, s) for s in (step if isinstance(step, list) else [step])]
        key = (doc.session.revision, json.dumps(steps, sort_keys=True, default=str), json.dumps(scope or {}, sort_keys=True, default=str),
               tuple((d.id, d.session.revision) for d in self.workspace.documents), json.dumps(rules.current(), sort_keys=True, default=str))
        kept = self._previews.get(doc.id)
        if kept and kept[0] == key and (kept[3] is None or not window):
            before, after, summary = kept[1], kept[2], dict(kept[4])
            return self._overlay(summary, before, after, window)
        before = doc.session.df
        rows = self.scope_rows(doc, scope)
        if rows is not None and any((registry.find(s['operation'], plugins.tools()) or {}).get('table') for s in steps):
            rows = None
        population = len(before) if rows is None else len(rows)
        sampled = None
        local = all(s['operation'] in ROW_LOCAL and not (s['operation'] == 'compare_columns' and s['params'].get('mode') != 'Same row') for s in steps)
        if population > SAMPLE_ABOVE and local:
            pool = list(before.index) if rows is None else list(rows)
            pick = pool[::max(1, len(pool) // SAMPLE_SIZE)][:SAMPLE_SIZE]
            keep = set(pick) | {int(i) for i in (window or []) if int(i) in before.index}
            if rows is not None:
                keep &= set(rows)
            subset = before.loc[sorted(keep)]
            subset.attrs = before.attrs
            sampled = {'rows': len(subset), 'of': population}
            before = subset
            rows = None
        after = pipeline.run(before, steps, self.references(doc.id), rows)
        if sampled and len(after) == len(before):
            attrs = after.attrs
            after.index = before.index  # the engine renumbers rows; map the sample back to its rows
            after.attrs = attrs
        summary = pipeline.summarize(before, after, sample)
        summary['step'] = steps[0] if len(steps) == 1 else steps
        summary['sampled'] = sampled
        # a sample depends on the rows shown, so only whole-table previews are reused
        self._previews[doc.id] = (key, before, after, sampled, dict(summary)) if not sampled else None
        return self._overlay(summary, before, after, window)

    def _overlay(self, summary, before, after, window):
        """The new values in the rows on screen, to highlight in the table."""
        summary.pop('overlay', None)
        if window and summary['changed_rows'] is not None:
            touched = summary['touched']
            overlay = {}
            for i in window[:400]:
                i = int(i)
                if i not in after.index:
                    continue
                cells = {}
                for c in touched:
                    new = text(after.at[i, c])
                    old = text(before.at[i, c]) if c in before.columns else None
                    if old != new:
                        cells[c] = new
                if cells:
                    overlay[i] = cells
            summary['overlay'] = overlay
        return summary

    def apply(self, doc, steps, scope=None, label=None):
        steps = [self.build_step(doc, s) for s in steps]
        rows = self.scope_rows(doc, scope)
        if rows is not None and any((registry.find(s['operation'], plugins.tools()) or {}).get('table') for s in steps):
            rows = None
        before = doc.session.df
        after = pipeline.run(before, steps, self.references(doc.id), rows)
        summary = pipeline.summarize(before, after, 20)
        doc.session.commit(after)
        meta = self.meta.setdefault(doc.id, {'log': []})
        for s in steps:
            meta['log'].append({'time': datetime.now().strftime('%H:%M:%S'), 'name': s.get('name') or s['operation'],
                                'step': s, 'scope': (scope or {}).get('type', 'all'), 'revision': doc.session.revision})
        summary['label'] = label
        return summary

    # ---------------------------------------------------------- editing
    def edit(self, doc, req):
        before = doc.session.df
        self._edit(doc, req)
        if doc.session.df is not before:  # a cell edit only makes checks on that column stale
            doc.session.df = pipeline.keep_valid_checks(before, doc.session.df)

    def _edit(self, doc, req):
        op = req.get('op')
        s = doc.session
        df = s.df
        cols = [c for c in df.columns if c not in df.attrs.get(REVIEW, [])]
        if op == 'set_cell':
            row, col = int(req['row']), req['column']
            if col not in cols:
                raise ApiError('That column is no longer available.')
            s.set_cells([row], [col], str(req.get('value', '')))
        elif op == 'fill_cells':
            s.set_cells([int(r) for r in req['rows']], list(req['columns']), str(req.get('value', '')))
        elif op == 'rename':
            new = str(req['new']).strip()
            if new in cols and new != req['old']:
                raise ApiError('A column named "%s" already exists.' % new)
            s.rename({req['old']: new})
        elif op == 'delete_rows':
            s.delete_rows([int(r) for r in req['rows']])
        elif op == 'delete_columns':
            s.delete_columns(list(req['columns']))
        elif op == 'move_columns':
            s.move(list(req['columns']), req.get('before'))
        elif op == 'insert_column':
            name = str(req.get('name', '')).strip() or 'New column'
            if name in df.columns:
                raise ApiError('A column named "%s" already exists.' % name)
            out = df.copy()
            pos = cols.index(req['after']) + 1 if req.get('after') in cols else len(cols)
            out.insert(min(pos, len(out.columns)), name, '')
            s.commit(out)
        elif op == 'insert_row':
            out = df.copy()
            blank = pd.DataFrame([{c: '' for c in out.columns}])
            at = int(req.get('at', len(out)))
            out = pd.concat([out.iloc[:at], blank, out.iloc[at:]], ignore_index=True)
            out.attrs = deepcopy(df.attrs)
            if 'workbench_row_ids' in out.attrs:
                ids = list(out.attrs['workbench_row_ids'])
                ids.insert(at, uuid.uuid4().hex)
                out.attrs['workbench_row_ids'] = ids
            s.commit(out)
        elif op == 'keep_rows':  # keep only the given rows (e.g. the filtered view)
            keep = set(int(r) for r in req['rows'])
            s.delete_rows([i for i in df.index if i not in keep])
        else:
            raise ApiError('Unknown edit.')
        self.meta.setdefault(doc.id, {'log': []})['log'].append({'time': datetime.now().strftime('%H:%M:%S'), 'name': 'Edit: ' + op.replace('_', ' '), 'step': None, 'revision': s.revision})

    def set_view(self, doc, req):
        s = doc.session
        if 'query' in req:
            s.query = str(req['query'] or '')
        if 'filters' in req:
            filters = {}
            for col, spec in (req['filters'] or {}).items():
                if col in s.df.columns and isinstance(spec, dict) and spec.get('mode'):
                    filters[col] = spec
            s.filters = filters
        try:
            self.visible(doc)
        except ValueError as exc:
            raise ApiError(str(exc))

    def distinct(self, doc, column, limit=500):
        df = doc.session.df
        if column not in df:
            raise ApiError('That column is no longer available.')
        counts = texts(df[column]).value_counts()
        return {'values': [[v, int(c)] for v, c in counts.head(limit).items()], 'more': max(0, len(counts) - limit)}

    def transfer(self, doc, target, columns, rows=None, mode='columns'):
        """Copy columns (or rows) into another open table, or into a new table."""
        source = doc.session.df
        if rows:
            rows = [int(r) for r in rows]
        if target == 'new':
            frame = transfer(source, source.iloc[0:0], columns, rows, 'replace')
            return self.add(frame, doc.label + ' columns')
        dest = self.doc(target)
        if dest.id == doc.id:
            raise ApiError('Choose a different table to copy into.')
        dest.session.commit(transfer(source, dest.session.df, columns, rows, mode))
        self.meta.setdefault(dest.id, {'log': []})['log'].append({'time': datetime.now().strftime('%H:%M:%S'), 'name': f'Copied {len(columns)} column(s) from {doc.label}', 'step': None, 'revision': dest.session.revision})
        return dest

    def replay_steps(self, doc):
        return [deepcopy(e['step']) for e in self.meta.get(doc.id, {}).get('log', []) if e.get('step')]

    def refresh(self, doc):
        """Re-read the source (file or folder) and re-run every tool step, as one undoable change."""
        meta = self.meta.get(doc.id, {})
        spec = meta.get('source')
        if not spec:
            raise ApiError('This table was uploaded or created here, so there is nothing to refresh from.')
        if spec.get('kind') == 'sql':
            frame, report = self.sql_frame(spec, exclude=doc.id), None
        else:
            frame, report = sources.load(spec)
        frame = self.tidy(frame)
        steps = self.replay_steps(doc)
        after = pipeline.run(frame, steps, self.references(doc.id), None) if steps else frame
        doc.session.commit(after, {})
        skipped = sum(1 for e in meta['log'] if not e.get('step') and str(e.get('name', '')).startswith('Edit'))
        meta['log'].append({'time': datetime.now().strftime('%H:%M:%S'), 'name': f'Refreshed from source ({len(steps)} steps re-run)', 'step': None, 'revision': doc.session.revision})
        return {'rows': len(after), 'steps': len(steps), 'manual_edits_not_replayed': skipped, 'report': report}

    # ------------------------------------------------------------ projects
    def project(self):
        tables = []
        for d in self.workspace.documents:
            m = self.meta.get(d.id, {})
            tables.append({'label': d.label, 'source': m.get('source'), 'steps': self.replay_steps(d), 'charts': m.get('charts', []), 'model': m.get('model'), 'briefing': m.get('briefing'), 'next_model': m.get('next_model'),
                           'manual_edits': sum(1 for e in m.get('log', []) if not e.get('step') and str(e.get('name', '')).startswith('Edit'))})
        return {'format': 'data-workbench-project', 'version': 1, 'saved': datetime.now().isoformat(timespec='seconds'),
                'tables': tables, 'links': self.links}

    def save_project(self, path):
        path = Path(path).expanduser()
        if path.suffix.lower() != PROJECT:
            path = path.with_suffix(PROJECT)
        data = self.project()
        missing = [t['label'] for t in data['tables'] if not t['source']]
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=PROJECT)
        os.close(fd)
        try:
            Path(tmp).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding='utf-8')
            os.replace(tmp, path)
        finally:
            Path(tmp).unlink(missing_ok=True)
        return {'path': str(path), 'without_source': missing}

    def open_project(self, path):
        data = json.loads(Path(path).expanduser().read_text(encoding='utf-8'))
        if data.get('format') != 'data-workbench-project':
            raise ApiError('That is not a Data Workbench project file.')
        opened, problems = [], []
        loaded = []
        for t in data.get('tables', []):  # read every source first so steps can refer to any table
            if not t.get('source'):
                problems.append(f"{t['label']}: no file or folder to load (it was uploaded or pasted)")
                continue
            if t['source'].get('kind') == 'sql':
                continue  # built after every file table below, because it reads them
            try:
                frame, _ = sources.load(t['source'])
                spec = t['source']
                doc = self.add(self.tidy(frame), t['label'], path=spec.get('path'), sheet=spec.get('sheet'), source=spec)
                loaded.append((doc, t))
            except Exception as exc:
                problems.append(f"{t['label']}: {exc}")
        for doc, t in loaded:
            if t.get('steps'):
                try:
                    after = pipeline.run(doc.session.df, t['steps'], self.references(doc.id), None)
                    doc.session.commit(after, {})
                    self.meta[doc.id]['log'] = [{'time': datetime.now().strftime('%H:%M:%S'), 'name': s.get('name') or s['operation'], 'step': s, 'scope': 'all', 'revision': doc.session.revision} for s in t['steps']]
                except Exception as exc:
                    problems.append(f"{doc.label}: steps could not be re-run ({exc})")
            self.meta[doc.id]['charts'] = [c for c in t.get('charts', []) if isinstance(c, dict)]
            if isinstance(t.get('model'), dict):
                self.meta[doc.id]['model'] = t['model']
            if isinstance(t.get('briefing'), dict):
                self.meta[doc.id]['briefing'] = t['briefing']
            if isinstance(t.get('next_model'), dict):
                self.meta[doc.id]['next_model'] = t['next_model']
            opened.append(doc.id)
        for t in data.get('tables', []):  # SQL results last, in saved order, so one can read another
            spec = t.get('source') or {}
            if spec.get('kind') != 'sql':
                continue
            try:
                doc = self.add(self.tidy(self.sql_frame(spec)), t['label'], source=spec)
                if t.get('steps'):
                    doc.session.commit(pipeline.run(doc.session.df, t['steps'], self.references(doc.id), None), {})
                    self.meta[doc.id]['log'] = [{'time': datetime.now().strftime('%H:%M:%S'), 'name': s.get('name') or s['operation'], 'step': s, 'scope': 'all', 'revision': doc.session.revision} for s in t['steps']]
                self.meta[doc.id]['charts'] = [c for c in t.get('charts', []) if isinstance(c, dict)]
                opened.append(doc.id)
            except Exception as exc:
                problems.append(f"{t['label']}: the SQL query could not be re-run ({exc})")
        self.links = [l for l in data.get('links', []) if isinstance(l, dict)]
        self.remember(path)
        return {'opened': opened, 'problems': problems}

    def visible_frame(self, doc):
        """The rows that pass the filters, without review columns."""
        df = doc.session.df
        hidden = set(df.attrs.get(REVIEW, []))
        return df.loc[self.visible(doc), [c for c in df.columns if c not in hidden]]

    # ------------------------------------------------------------ one click
    def clean_everything(self, doc):
        """Every standard fix plus consistent name order and exact-duplicate removal, as ONE undoable change."""
        if doc.readonly:
            return None
        before = doc.session.df
        import time as _time
        _t = [_time.perf_counter()]
        timings = {}

        def _lap(name):  # where the time goes, kept in the result (and the log) to find slow steps
            now = _time.perf_counter()
            timings[name] = round(now - _t[0], 3)
            _t[0] = now
        refs = self.references(doc.id)
        # first, values in the wrong column go to the right one (before standard fixes mark them invalid)
        kinds = {c: i['kind'] for c, i in smartclean.profile(before).items()}
        _lap('profile')
        moved_frame, moved, move_notes = smartclean.move_misplaced(before, kinds)
        _lap('move')
        built, start = [], before
        if moved:
            st = self.build_step(doc, {'operation': 'smart_move', 'name': 'Move values into the right columns', 'columns': [], 'params': {'kinds': kinds}})
            # the step is recorded for replay; its result was just worked out, so use it rather than moving again
            start = pipeline.keep_valid_checks(before, moved_frame)
            built.append(st)
        items, steps = cleanup.everything(start)
        _lap('plan_standard')
        std = [self.build_step(doc, s) for s in steps]
        after = pipeline.run(start, std, refs) if std else start
        _lap('run_standard')
        built += std
        kept = 0
        for st in std:  # IDs and phones that can't be standardised keep their original value (the step says so, so replays match)
            if st['operation'] not in ('normalize_id', 'phone'):
                continue
            for col in st['columns']:
                if col in start:
                    check = start[col].map(rules.normalize_id if st['operation'] == 'normalize_id' else rules.normalize_phone)
                    kept += int((texts(check).str.startswith('INVALID') & texts(start[col]).str.strip().ne('')).sum())
        # read every column and fix what the data itself suggests (dates, amounts, yes/no, categories...)
        prof, smart = smartclean.plan(after)
        _lap('plan_smart')
        review_notes = smartclean.reviews(smart)
        smart = [f for f in smart if f['kind'] != 'review' and (f['kind'] == 'placeholders' or prof.get(f['column'], {}).get('kind') not in ('email', 'phone', 'id', 'name'))]
        if smart:
            st = self.build_step(doc, {'operation': 'smart_fix', 'name': 'Smart fixes: ' + ', '.join(sorted({f['label'] for f in smart})),
                                       'columns': [], 'params': {'fixes': [{k: f[k] for k in ('column', 'kind', 'params')} for f in smart]}})
            after = pipeline.run(after, [st], refs)
            built.append(st)
        # other open files that share a key complete the picture (blanks filled, describing columns added)
        fills = []
        for other in self.workspace.documents:
            src = (self.meta.get(other.id, {}).get('source') or {})
            if other.id == doc.id or src.get('kind') not in ('file', 'folder'):
                continue
            mine = (self.meta.get(doc.id, {}).get('source') or {})
            odf = data_only(other.session.df)
            if src.get('path') and src.get('path') == mine.get('path') or list(odf.columns) == list(before.columns) and len(odf) == len(before):
                continue  # the same file opened twice: a copy has nothing new to add
            spec = smartclean.fill_plan(after, odf, other.label)
            if not spec:
                continue
            st = self.build_step(doc, {'operation': 'smart_fill', 'name': f"Fill gaps from {other.label} (matched on {spec['left_key']})",
                                       'columns': [], 'params': spec})
            filled_frame, counts = smartclean.fill_from(after, odf, spec)
            if not counts['filled'] and not counts['added_cells']:
                continue  # it matched, but had nothing this table is missing
            after = filled_frame
            built.append(st)
            fills.append({'source': other.label, 'key': spec['left_key'], 'match_rate': spec['match_rate'], **counts})
        _lap('smart_run+fills')
        cells = sum(pipeline.summarize(before, after, 0).get('cells_changed', {}).values()) if built and len(before) == len(after) else 0
        _lap('count_changes')
        data = [c for c in after.columns if c not in after.attrs.get(REVIEW, [])]
        dups = int(after[data].duplicated().sum())
        # identical rows are only removed when the table has an ID (order, patient, account, email...): then a repeat
        # is a copy. Without one, two identical rows can be real (two coffees at 9am, two identical survey answers).
        has_id = any(prof.get(c, {}).get('kind') in ('identifier', 'id', 'email') or
                     smartclean.CODEISH.search(str(c)) and prof.get(c, {}).get('kind') in ('code', 'identifier', 'number', 'category', 'text') for c in data)
        kept_identical = 0
        if dups and not has_id:
            kept_identical, dups = dups, 0
        if dups:
            d = self.build_step(doc, {'operation': 'deduplicate', 'name': 'Remove exact duplicate rows', 'columns': data, 'params': {'keep': 'first', 'whole_row': True}})
            n0 = len(after)
            after = pipeline.run(after, [d], refs)
            dups = n0 - len(after)  # what was really removed, not the estimate
            built.append(d)
        _lap('duplicates')
        if not built:
            return {'doc': doc.id, 'label': doc.label, 'cells': 0, 'rows_removed': 0, 'fixes': [], 'ids_kept': kept, 'moved': 0,
                    'move_notes': [], 'fills': [], 'kinds': {}, 'reviews': review_notes, 'identical_kept': kept_identical}
        doc.session.commit(after)
        meta = self.meta.setdefault(doc.id, {'log': []})
        for st in built:
            meta['log'].append({'time': datetime.now().strftime('%H:%M:%S'), 'name': st.get('name') or st['operation'], 'step': st,
                                'scope': 'all', 'revision': doc.session.revision})
        fixes = [{'label': it['label'], 'column': it['column'], 'count': it['count']} for it in items if it.get('count')]
        fixes += [{'label': f['label'], 'column': f['column'], 'count': f['count'], 'reason': f['reason']} for f in smart]
        kinds_found = {c: smartclean.KIND_NAMES.get(k, k) for c, k in kinds.items()}
        return {'doc': doc.id, 'label': doc.label, 'cells': int(cells), 'rows_removed': dups, 'fixes': fixes, 'ids_kept': kept,
                'moved': moved, 'move_notes': move_notes, 'fills': fills, 'kinds': kinds_found, 'reviews': review_notes,
                'identical_kept': kept_identical, 'timings': timings}

    # ------------------------------------------------------------ briefing
    def briefing(self, doc, req):
        """Insights briefing for the rows in view; {'setup': {...}} saves choices, {'reset': True} forgets them."""
        meta = self.meta.setdefault(doc.id, {'log': []})
        if isinstance(req.get('setup'), dict):
            meta['briefing'] = {k: v for k, v in req['setup'].items() if k in ('time', 'outcomes', 'measures', 'groups')}
        elif req.get('reset'):
            meta.pop('briefing', None)
        df = doc.session.df
        hidden = set(df.attrs.get(REVIEW, []))
        frame = df.loc[self.visible(doc), [c for c in df.columns if c not in hidden]]
        result = briefing.build(frame, meta.get('briefing'))
        result['filtered'] = len(frame) != len(df)
        result['custom'] = bool(meta.get('briefing'))
        return result

    # ----------------------------------------------------------------- SQL
    def sql_query(self, this=None, typed=True, exclude=None):
        """A DuckDB query over copies of every open table (call with the lock held; run it without)."""
        if not sql.available():
            raise ApiError('SQL needs the DuckDB package. Close Data Workbench and start it again while online, '
                           'and it installs itself (once), or run: py -m pip install duckdb')
        docs = [d for d in self.workspace.documents if d.id != exclude]
        label = next((d.label for d in docs if d.id == this or d.label == this), None)
        return sql.Query([(d.label, d.session.df) for d in docs], this=label, typed=typed)

    def sql_frame(self, spec, exclude=None):
        """Re-run a saved query ({'kind': 'sql', 'sql', 'this', 'typed'}) against the open tables."""
        this = spec.get('this')
        if this and not any(d.label == this for d in self.workspace.documents if d.id != exclude) and re.search(r'\bthis\b', spec['sql'], re.I):
            raise ApiError(f'This query reads the table “{this}” (as “this”), which is not open. Open it, then refresh.')
        with self.sql_query(this, spec.get('typed', True), exclude) as q:
            return q.frame(spec['sql'])

    # ----------------------------------------------------------- saving
    def save_copy(self, doc, path=None, fmt='xlsx'):
        meta = self.meta.get(doc.id, {})
        if path:
            dest = Path(path).expanduser()
        elif meta.get('saved_to'):  # Ctrl+S saves where you last saved this table (Save as included)
            dest = Path(meta['saved_to'])
        else:
            src = Path(meta['path']) if meta.get('path') else Path(self.settings['studio'].get('workspace') or Path.home() / 'Documents')
            folder = src.parent if src.suffix else src
            folder.mkdir(parents=True, exist_ok=True)
            stem = re.sub(r'[\\/*?:"<>|]', '_', doc.label)
            dest = folder / f'{stem} (cleaned).{fmt}'
            n = 2
            while dest.exists():
                dest = folder / f'{stem} (cleaned {n}).{fmt}'
                n += 1
        if dest.suffix.lower() not in ('.csv', '.xlsx'):
            dest = dest.with_suffix('.' + fmt)
        protected = set(self.workspace.protected_paths) | {m['path'] for m in self.meta.values() if m.get('path')}
        written = write_copy(doc.session.df, dest, protected, sheet=meta.get('sheet') if meta.get('sheet') not in (None, 'CSV') else doc.label)
        doc.saved_revision = doc.session.revision
        meta['saved_to'] = written
        return written

    def export_bytes(self, doc, fmt):
        fd, tmp = tempfile.mkstemp(suffix='.' + fmt, dir=self.upload_dir)
        os.close(fd)
        Path(tmp).unlink()
        try:
            write_copy(doc.session.df, tmp, [])
            return Path(tmp).read_bytes()
        finally:
            Path(tmp).unlink(missing_ok=True)

    def download_path(self, wanted, suffix):
        """Public demo: where a report is made before it's downloaded. Only the name the window asked for is kept."""
        stem = re.sub(r'[\\/*?:"<>|\x00-\x1f]', '_', Path(str(wanted or 'Report').replace('\\', '/')).name)
        stem = re.sub(r'\.(xlsx|pdf|csv)$', '', stem, flags=re.I).strip(' .')[:80] or 'Report'
        folder = self.upload_dir / 'reports' / uuid.uuid4().hex
        folder.mkdir(parents=True, exist_ok=True)
        return folder / (stem + suffix)

    def offer_download(self, path):
        """Keep a finished report in memory for /api/download?file=... (the newest few only) and remove the file."""
        path = Path(path)
        key = uuid.uuid4().hex
        self.downloads[key] = (path.name, path.read_bytes())
        while len(self.downloads) > 6:
            self.downloads.pop(next(iter(self.downloads)))
        import shutil
        shutil.rmtree(path.parent, ignore_errors=True)
        return {'path': path.name, 'download': '/api/download?file=' + key}

    def export_workbook(self, ids, path):
        tables = [(re.sub(r'[\\/*?:\[\]]', '_', self.doc(i).label)[:31], self.doc(i).session.df) for i in ids]
        protected = {m['path'] for m in self.meta.values() if m.get('path')}
        return write_workbook(tables, path, protected)


# ====================================================================== HTTP
def engines():
    """What's installed, for the home screen."""
    def has(name):
        try:
            __import__(name)
            return True
        except ImportError:
            return False
    return {'python': sys.version.split()[0], 'pandas': pd.__version__, 'duckdb': sql.version(),
            'fast_excel_read': has('python_calamine'), 'fast_excel_write': has('xlsxwriter')}


def whats_new():
    """Headlines of the newest CHANGELOG section: [{'title', 'text'}]."""
    try:
        lines = (ROOT / 'CHANGELOG.md').read_text(encoding='utf-8').splitlines()
    except OSError:
        return {'version': VERSION, 'items': []}
    start = next((i for i, l in enumerate(lines) if l.startswith('## ')), None)
    if start is None:
        return {'version': VERSION, 'items': []}
    version = lines[start][3:].strip()
    bullets = []
    for l in lines[start + 1:]:
        if l.startswith('## '):
            break
        if l.startswith('- '):
            bullets.append(l[2:].strip())
        elif l.startswith('  ') and bullets:
            bullets[-1] += ' ' + l.strip()  # a bullet wrapped onto the next line
    items = []
    for b in bullets:
        b = re.sub(r'[`]', '', b)
        m = re.match(r'^\*\*(.+?)\*\*[:.]?\s*(.*)', b)
        title, text_ = (m[1], m[2]) if m else ('', b)
        text_ = re.sub(r'\*', '', text_)
        first = re.split(r'(?<=[.!?])\s+(?=[A-Z])', text_)[0]  # one sentence each: a headline, not the whole note
        items.append({'title': title.rstrip('.:'), 'text': first})
    return {'version': version, 'items': items[:6]}


def make_handler(studio, token, demo=False):
    """The request handler for one studio. demo=True is the public demo: any host may connect (the token still
    guards every request), and nothing can read or write the server's files, settings or other programs."""
    class Handler(BaseHTTPRequestHandler):
        server_version = 'DataWorkbench/' + VERSION

        def handle_one_request(self):
            # the window gave up on a request it no longer needs (an outdated preview, a closed window): nothing to
            # report, and logging it buried the real errors
            try:
                super().handle_one_request()
            except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
                self.close_connection = True

        def log_message(self, fmt, *args):  # keep the console quiet
            pass

        # -------------------------------------------------------- helpers
        def send_json(self, payload, status=200):
            body = json.dumps(payload, ensure_ascii=False, default=str).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)

        def send_bytes(self, data, ctype, filename=None):
            self.send_response(200)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-cache')
            if filename:
                self.send_header('Content-Disposition', "attachment; filename*=UTF-8''" + quote(filename))
            self.end_headers()
            self.wfile.write(data)

        def local_host(self):
            if demo:
                return True
            host = (self.headers.get('Host') or '').split(':')[0]
            return host in ('127.0.0.1', 'localhost')

        def authorized(self, query=None):
            supplied = self.headers.get('X-DW-Token') or (query or {}).get('token', [''])[0]
            return self.local_host() and secrets.compare_digest(supplied, token)

        def body(self):
            length = int(self.headers.get('Content-Length') or 0)
            if length > (DEMO_BODY_LIMIT if demo else 512 * 1024 * 1024):
                raise ApiError('That upload is too large.')
            return self.rfile.read(length) if length else b''

        # ------------------------------------------------------------ GET
        def do_GET(self):
            url = urlparse(self.path)
            query = parse_qs(url.query)
            if not self.local_host():
                return self.send_error(403)
            if url.path in ('/', '/index.html'):
                html = (WEB / 'index.html').read_text(encoding='utf-8').replace('__TOKEN__', token).replace('__VERSION__', VERSION)
                if demo:
                    html = html.replace('<html lang="en">', '<html lang="en" class="demo">', 1)
                def stamp(m):  # the file's own change time: an updated file is never taken from the window's cache
                    try:
                        return f'{m[1]}?v={VERSION}-{int((WEB / m[1][len("/static/"):]).stat().st_mtime)}"'
                    except OSError:
                        return f'{m[1]}?v={VERSION}"'
                html = re.sub(r'(/static/[\w.-]+\.(?:js|css|png))"', stamp, html)
                return self.send_bytes(html.encode('utf-8'), 'text/html; charset=utf-8')
            if url.path.startswith('/static/'):
                name = url.path[len('/static/'):]
                target = (WEB / name).resolve()
                if WEB.resolve() not in target.parents or not target.is_file():
                    return self.send_error(404)
                ctype = mimetypes.guess_type(str(target))[0] or 'application/octet-stream'
                if target.suffix == '.js':
                    ctype = 'text/javascript; charset=utf-8'
                return self.send_bytes(target.read_bytes(), ctype)
            if url.path == '/api/download':
                if not self.authorized(query):
                    return self.send_error(403)
                try:
                    with studio.lock:
                        if query.get('file'):  # a report made in the public demo
                            name, data = studio.downloads[query['file'][0]]
                            ctype = mimetypes.guess_type(name)[0] or 'application/octet-stream'
                            return self.send_bytes(data, ctype, name)
                        if query.get('recipe'):
                            name = query['recipe'][0]
                            recipe = next(r for r in studio.recipes.read()['recipes'] if r['name'] == name)
                            data = json.dumps({'format': 'data-workbench-recipe', 'version': 1, 'recipe': recipe}, indent=2, ensure_ascii=False).encode('utf-8')
                            return self.send_bytes(data, 'application/json', re.sub(r'[\\/*?:"<>|]', '_', name) + '.json')
                        doc = studio.doc(query['doc'][0])
                        fmt = query.get('format', ['xlsx'])[0]
                        if fmt not in ('xlsx', 'csv'):
                            raise ApiError('Choose xlsx or csv.')
                        data = studio.export_bytes(doc, fmt)
                    ctype = 'text/csv' if fmt == 'csv' else 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
                    return self.send_bytes(data, ctype, re.sub(r'[\\/*?:"<>|]', '_', doc.label) + '.' + fmt)
                except Exception as exc:
                    return self.send_json({'error': str(exc)}, 400)
            return self.send_error(404)

        # ----------------------------------------------------------- POST
        def do_POST(self):
            url = urlparse(self.path)
            query = parse_qs(url.query)
            if not self.authorized(query):
                return self.send_json({'error': 'Not authorized. Reload the page from the Data Workbench window.'}, 403)
            name = url.path[len('/api/'):] if url.path.startswith('/api/') else ''
            try:
                if demo and name in DEMO_BLOCKED:
                    raise ApiError(DEMO_MESSAGE, 403)
                if name == 'upload':
                    raw = self.body()
                    filename = Path(query.get('name', ['upload.csv'])[0]).name
                    if Path(filename).suffix.lower() not in TABLE_TYPES:
                        raise ApiError('Drop CSV or Excel files.')
                    folder = studio.upload_dir / uuid.uuid4().hex
                    folder.mkdir(parents=True)
                    target = folder / filename
                    target.write_bytes(raw)
                    sheet = query.get('sheet', [None])[0]
                    all_sheets = query.get('all', ['0'])[0] == '1'
                    with studio.lock:
                        result = studio.open_path(target, sheet, all_sheets)
                    return self.send_json(result)
                req = json.loads(self.body() or b'{}')
                handler = getattr(self, 'api_' + name.replace('/', '_').replace('-', '_'), None)
                if handler is None:
                    raise ApiError('Unknown request: ' + name, 404)
                if name in ('preview', 'apply') and req.get('doc') is not None:
                    # a ticket on arrival: a preview still waiting when a newer one (or an Apply) arrives is skipped
                    req['_ticket'] = studio.ticket(req['doc'])
                if name in UNLOCKED or name in READ_ONLY:
                    result = handler(req)
                else:
                    with studio.lock:
                        result = handler(req)
                return self.send_json(result if result is not None else {'ok': True})
            except ApiError as exc:
                return self.send_json({'error': str(exc)}, exc.status)
            except sql.SqlError as exc:
                return self.send_json({'error': str(exc), 'sql_error': True}, 400)
            except (ValueError, KeyError, TypeError) as exc:
                if not isinstance(exc, ValueError):
                    traceback.print_exc()
                message = str(exc) if isinstance(exc, ValueError) else f'{type(exc).__name__}: {exc}'
                return self.send_json({'error': message}, 400)
            except Exception as exc:
                traceback.print_exc()
                return self.send_json({'error': f'Unexpected problem: {type(exc).__name__}: {exc}'}, 500)

        # ------------------------------------------------------- endpoints
        def api_bootstrap(self, req):
            if not getattr(studio, 'warming', False):  # once the page is up, get the heavy parts ready
                studio.warming = True
                threading.Thread(target=warm_up, daemon=True).start()
            store = studio.recipes.read()
            boot = {
                'version': VERSION, 'settings': rules.current(), 'defaults': rules.DEFAULTS,
                'countries': sorted(([k, v[0], v[1], v[2]] for k, v in rules.COUNTRIES.items()), key=lambda c: c[1]),
                'catalog': registry.catalog(plugins.tools()), 'keywords': registry.KEYWORDS,
                'docs': [studio.describe(d) for d in studio.workspace.documents],
                'recipes': store['recipes'], 'plugin_errors': plugins.errors(),
                'plugin_folder': str(plugins.PLUGIN_DIR), 'settings_file': str(rules.SETTINGS_PATH),
                'functions': [{'name': n, 'syntax': s, 'description': d} for n, (s, d) in sorted(FUNCTION_HELP.items())],
                'home': str(Path.home()),
                'engines': engines(), 'whats_new': whats_new(), 'sample_folder': str(rules.APP_DIR / 'Sample data'),
                'demo': demo,
            }
            if demo:  # built-in tools only, and no paths from the server
                boot.update({'settings': studio.settings, 'catalog': registry.catalog(), 'plugin_errors': {}, 'plugin_folder': '', 'settings_file': '',
                             'home': '', 'sample_folder': ''})
            return boot

        def api_docs(self, req):
            return {'docs': [studio.describe(d) for d in studio.workspace.documents]}

        def api_doc(self, req):
            return studio.describe(studio.doc(req['doc']))

        def api_ping(self, req):
            studio.last_ping = time.time()
            return {'docs': {d.id: d.session.revision for d in studio.workspace.documents}, 'closing': bool(getattr(studio, 'closing', False))}

        def api_files(self, req):
            folder = Path(req.get('folder') or studio.settings['studio'].get('workspace') or Path.home() / 'Documents').expanduser()
            if not folder.is_dir():
                folder = Path.home()
            entries = []
            try:
                for item in sorted(folder.iterdir(), key=lambda p: (not p.is_dir(), p.name.casefold())):
                    if item.name.startswith(('.', '~$')):
                        continue
                    try:
                        if item.is_dir():
                            entries.append({'name': item.name, 'path': str(item), 'dir': True})
                        elif item.suffix.lower() in TABLE_TYPES or item.suffix.lower() == PROJECT:
                            st = item.stat()
                            entries.append({'name': item.name, 'path': str(item), 'dir': False, 'size': st.st_size,
                                            'modified': datetime.fromtimestamp(st.st_mtime).strftime('%Y-%m-%d %H:%M')})
                    except OSError:
                        continue
            except PermissionError:
                raise ApiError('Windows does not allow reading that folder.')
            return {'folder': str(folder), 'parent': str(folder.parent) if folder.parent != folder else None,
                    'entries': entries[:2000], 'recent': [p for p in rules.current()['studio']['recent'] if Path(p).exists()]}

        def api_open(self, req):
            return studio.open_path(req['path'], req.get('sheet'), bool(req.get('all_sheets')))

        def api_close(self, req):
            doc = studio.doc(req['doc'])
            studio.workspace.close(doc.id)
            studio.meta.pop(doc.id, None)
            studio.visible_cache.pop(doc.id, None)

        def api_rename_doc(self, req):
            doc = studio.doc(req['doc'])
            doc.label = studio.unique_label(req['label'], exclude=doc.id)
            return studio.describe(doc)

        def api_duplicate(self, req):
            doc = studio.doc(req['doc'])
            rows = req.get('rows')
            frame = data_only(doc.session.df)
            if rows:
                frame = frame.loc[[int(r) for r in rows]].reset_index(drop=True)
            if req.get('columns'):
                frame = frame[list(req['columns'])]
            new = studio.add(frame, req.get('label') or doc.label + ' copy')
            return {'opened': [new.id]}

        def api_new_table(self, req):
            frame = pd.DataFrame({'Column 1': [''] * 5, 'Column 2': [''] * 5})
            if req.get('text'):  # pasted from Excel: tab separated, first line headings
                lines = [l for l in str(req['text']).replace('\r\n', '\n').split('\n') if l.strip() != '']
                cells = [l.split('\t') for l in lines]
                width = max(len(r) for r in cells)
                head = [(cells[0][i] if i < len(cells[0]) else '') or f'Column {i + 1}' for i in range(width)]
                body = [r + [''] * (width - len(r)) for r in cells[1:]]
                frame = pd.DataFrame(body, columns=head)
            return {'opened': [studio.add(frame, req.get('label') or 'Pasted table').id]}

        def api_rows(self, req):
            return studio.rows(studio.doc(req['doc']), req.get('start', 0), req.get('count', 200))

        def api_view(self, req):
            doc = studio.doc(req['doc'])
            studio.set_view(doc, req)
            return studio.describe(doc)

        def api_distinct(self, req):
            return studio.distinct(studio.doc(req['doc']), req['column'], int(req.get('limit', 500)))

        def api_edit(self, req):
            doc = studio.doc(req['doc'])
            studio.edit(doc, req)
            return studio.describe(doc)

        def api_undo(self, req):
            doc = studio.doc(req['doc'])
            doc.session.undo()
            return studio.describe(doc)

        def api_redo(self, req):
            doc = studio.doc(req['doc'])
            doc.session.redo()
            return studio.describe(doc)

        def api_preview(self, req):
            if req.get('_ticket') is not None and req['_ticket'] != studio.tickets.get(req['doc']):
                return {'superseded': True}   # something newer arrived while this waited: don't work it out for nothing
            return studio.preview(studio.doc(req['doc']), req['step'], req.get('scope'), window=req.get('window'))

        def api_locate(self, req):
            doc = studio.doc(req['doc'])
            df = doc.session.df
            pos = int(req['row']) - 2
            if not 0 <= pos < len(df):
                raise ApiError('That row no longer exists.')
            index = df.index[pos]
            visible = studio.visible(doc)
            try:
                return {'index': int(index), 'position': visible.index(index)}
            except ValueError:
                return {'index': int(index), 'position': -1}

        def api_apply(self, req):
            doc = studio.doc(req['doc'])
            summary = studio.apply(doc, req['steps'], req.get('scope'), req.get('label'))
            return {'summary': summary, 'doc': studio.describe(doc)}

        def api_cleanup_plan(self, req):
            doc = studio.doc(req['doc'])
            enabled = rules.current()['studio'].get('cleanup') or {}
            return {'items': cleanup.plan(doc.session.df, enabled)}

        def api_cleanup_preview(self, req):
            doc = studio.doc(req['doc'])
            steps = cleanup.steps(req['items'])
            if not steps:
                raise ApiError('Tick at least one fix.')
            return studio.preview(doc, steps, None, window=req.get('window'))

        def api_clean_everything(self, req):
            docs = studio.workspace.documents if req.get('all') else [studio.doc(req['doc'])]
            results = [r for r in (studio.clean_everything(d) for d in docs) if r]
            return {'results': results, 'cells': sum(r['cells'] for r in results), 'rows_removed': sum(r['rows_removed'] for r in results),
                    'ids_kept': sum(r.get('ids_kept', 0) for r in results), 'moved': sum(r.get('moved', 0) for r in results),
                    'reviews': [n for r in results for n in r.get('reviews', [])], 'identical_kept': sum(r.get('identical_kept', 0) for r in results),
                    'fills': [f for r in results for f in r.get('fills', [])]}

        def api_rollup(self, req):
            doc = studio.doc(req['doc'])
            frame = studio.visible_frame(doc)
            nv = nextvalue.options(frame)
            id_col = req.get('id') or nv['id']
            if not id_col:
                raise ApiError('Nothing to link: no column repeats the same person or account across rows (for example a Customer ID, '
                               'Patient MRN or Student ID that appears once per visit, order or term). Each row is already one of a kind.')
            time_col = nv['time']
            noun = 'terms' if time_col and re.search(r'term|semester|session', time_col, re.I) else 'records'
            who = 'student' if briefing.noun_for(frame) == 'students' else id_col
            out = rollup.rollup(frame, id_col, time_col, noun)
            new = studio.add(out, f'{doc.label}: one row per {who}')
            new.session.df.attrs['workbench_numeric_columns'] = list(out.attrs.get('workbench_numeric_columns', []))
            return {'opened': [new.id], 'rows': len(out), 'records': len(frame), 'id': id_col}

        def api_cleanup_apply(self, req):
            doc = studio.doc(req['doc'])
            steps = cleanup.steps(req['items'])
            if not steps:
                raise ApiError('Tick at least one fix.')
            summary = studio.apply(doc, steps, None, 'Standard cleanup')
            if req.get('remember'):
                s = rules.current()
                s['studio']['cleanup'] = {t: any(i['on'] for i in req['items'] if i['tool'] == t) for t in {i['tool'] for i in req['items']}}
                studio.settings = rules.save(s)
            return {'summary': summary, 'doc': studio.describe(doc)}

        def api_transfer(self, req):
            doc = studio.doc(req['doc'])
            dest = studio.transfer(doc, req['target'], req['columns'], req.get('rows'), req.get('mode', 'columns'))
            return {'target': dest.id}

        def api_refresh(self, req):
            doc = studio.doc(req['doc'])
            result = studio.refresh(doc)
            return {'result': result, 'doc': studio.describe(doc)}

        def api_combine_folder(self, req):
            spec = {'kind': 'folder', 'folder': req['folder'], 'pattern': req.get('pattern') or '*',
                    'subfolders': bool(req.get('subfolders')), 'sheet': req.get('sheet') or None,
                    'renames': req.get('renames') or {}, 'add_source': req.get('add_source', True)}
            frame, report = sources.combine(spec['folder'], spec['pattern'], spec['subfolders'], spec['sheet'], spec['renames'], spec['add_source'])
            if req.get('preview'):
                report['head'] = {'columns': list(frame.columns), 'rows': [[text(v) for v in r] for r in frame.head(8).itertuples(index=False, name=None)]}
                return report
            label = req.get('label') or (Path(spec['folder']).name + ' (combined)')
            doc = studio.add(studio.tidy(frame), label, source=spec)
            studio.meta[doc.id]['log'].append({'time': datetime.now().strftime('%H:%M:%S'), 'name': f"Combined {sum(1 for f in report['files'] if not f['error'])} files", 'step': None, 'revision': doc.session.revision})
            return {'opened': [doc.id], 'report': report}

        def _pair(self, req):
            doc = studio.doc(req['doc'])
            other = next((d for d in studio.workspace.documents if d.label == req['other'] or d.id == req['other']), None)
            if other is None:
                raise ApiError('Open the other table first.')
            return doc, other

        def api_link_suggest(self, req):
            doc, other = self._pair(req)
            return {'suggestions': links.suggest(doc.session.df, other.session.df)}

        def api_link_check(self, req):
            doc, other = self._pair(req)
            return links.diagnose(doc.session.df, req['left'], other.session.df, req['right'], bool(req.get('ids', True)))

        def api_link_unmatched(self, req):
            doc, other = self._pair(req)
            frame = links.unmatched(doc.session.df, req['left'], other.session.df, req['right'], req.get('side', 'left'), bool(req.get('ids', True)))
            if frame.empty:
                raise ApiError('Every row has a match, so there is nothing to list.')
            base = doc if req.get('side', 'left') == 'left' else other
            new = studio.add(frame, f"{base.label} not in {(other if base is doc else doc).label}")
            return {'opened': [new.id]}

        def api_link_save(self, req):
            doc, other = self._pair(req)
            link = {'left': doc.label, 'left_keys': req['left'], 'right': other.label, 'right_keys': req['right'], 'ids': bool(req.get('ids', True))}
            studio.links = [l for l in studio.links if not (l['left'] == link['left'] and l['right'] == link['right'])] + [link]
            return {'links': studio.links}

        def api_links(self, req):
            return {'links': studio.links}

        def _visible_frame(self, doc):
            df = doc.session.df
            rows = studio.visible(doc)
            hidden = set(df.attrs.get(REVIEW, []))
            return df.loc[rows, [c for c in df.columns if c not in hidden]]

        def api_analyze_options(self, req):
            doc = studio.doc(req['doc'])
            meta = studio.meta.get(doc.id, {})
            key = ('analyze_options', doc.id, doc.session.revision, id(doc.session.df), json.dumps(req, sort_keys=True, default=str),
                   json.dumps([meta.get('model'), meta.get('next_model'), meta.get('briefing'), doc.id in studio.models], sort_keys=True, default=str),
                   json.dumps(doc.session.filters, sort_keys=True, default=str), str(doc.session.query))
            return studio.once(key, lambda: Handler._analyze_options(self, req))

        def _analyze_options(self, req):
            doc = studio.doc(req['doc'])
            df = doc.session.df  # whole table, so a filter never hides the column you filtered on
            numeric, groups = [], []
            labels = smartclean.label_columns(df)  # IDs, codes, ZIPs, NPIs: never averaged
            setup = briefing.detect(df)
            hidden = set(df.attrs.get(REVIEW, []))
            data = [c for c in df.columns if c not in hidden]  # check columns aren't something to analyse
            counted = re.compile(r'qty|quantity|count|units?\b|number of|#|hours|days|credits|seats|visits|items|nights', re.I)
            for c in data:
                vals = texts(df[c]).str.strip()
                filled = vals[vals.ne('')]
                if not len(filled):
                    continue
                sample = filled.sample(min(len(filled), 3000), random_state=5)
                is_number = analyze.numbers(sample).notna().mean() >= 0.7 and c not in labels and not predict.IDLIKE.search(str(c))
                distinct = filled.nunique()
                # 1, 2 or 3 items is still a quantity to add up or average
                if is_number and (sample.nunique() > 12 or counted.search(str(c)) and sample.nunique() >= 2):
                    numeric.append(c)
                is_time = analyze.order(filled.unique()[:500])[1] == 'time'
                if (2 <= distinct <= 60 and not (is_number and distinct > 12)) or is_time and distinct <= 120:
                    groups.append({'name': c, 'distinct': int(distinct), 'time': is_time})  # a price is a number, not a group
            for t in setup['time_options']:  # daily dates, month by month
                if t.endswith(' (month)') and t not in [g['name'] for g in groups]:
                    tv = briefing.time_values(df, t)
                    groups.insert(0, {'name': t, 'distinct': int(tv[tv.ne('')].nunique()), 'time': True})
            groups.sort(key=lambda g: (g['name'] != setup['time'], not g['time']))
            outcomes = [{'column': o['column'], 'values': o['values'], 'default': o['default']} for o in setup['outcome_options']]
            outcomes.sort(key=lambda o: (len(o['values']) != 2, len(o['values'])))  # yes/no outcomes first
            first = (setup['outcomes'] or [None])[0]
            return {'numeric': numeric, 'groups': groups, 'columns': data, 'rows': len(df), 'outcomes': outcomes,
                    'default': {'time': setup['time'], 'outcome': first, 'measure': (setup['measures'] or [None])[0]}}

        def api_analyze(self, req):
            doc = studio.doc(req['doc'])
            out = analyze.summarize(self._visible_frame(doc), req['spec'])
            out['change'] = analyze.change(out)
            out['filtered'] = len(studio.visible(doc)) != len(doc.session.df)
            return out

        def api_distribution(self, req):
            doc = studio.doc(req['doc'])
            return analyze.distribution(self._visible_frame(doc), req['column'], req.get('group') or '')

        def api_analyze_table(self, req):
            doc = studio.doc(req['doc'])
            summary = analyze.summarize(self._visible_frame(doc), req['spec'])
            new = studio.add(analyze.to_frame(summary), req.get('label') or f"{summary['label']} by {req['spec'].get('group') or 'all'}")
            return {'opened': [new.id]}

        def api_charts_save(self, req):
            doc = studio.doc(req['doc'])
            charts = [c for c in req.get('charts', []) if isinstance(c, dict)][:24]
            studio.meta.setdefault(doc.id, {'log': []})['charts'] = charts
            return {'charts': charts}

        # ------------------------------------------------------------- predictions
        def api_predict_options(self, req):
            doc = studio.doc(req['doc'])
            meta = studio.meta.get(doc.id, {})
            key = ('predict_options', doc.id, doc.session.revision, id(doc.session.df), json.dumps(req, sort_keys=True, default=str),
                   json.dumps([meta.get('model'), meta.get('next_model'), meta.get('briefing'), doc.id in studio.models], sort_keys=True, default=str),
                   json.dumps(doc.session.filters, sort_keys=True, default=str), str(doc.session.query))
            return studio.once(key, lambda: Handler._predict_options(self, req))

        def _predict_options(self, req):
            doc = studio.doc(req['doc'])
            df = self._visible_frame(doc)
            targets = predict.targets(df)
            saved = studio.meta.get(doc.id, {}).get('model') or {}
            first = (briefing.detect(df).get('outcomes') or [{}])[0] if not (req.get('target') or saved.get('target')) else {}
            target = req.get('target') or saved.get('target') or first.get('column') or (targets[0]['name'] if targets else None)
            t = next((x for x in targets if x['name'] == target), None)
            if not t:
                target, t = (targets[0]['name'], targets[0]) if targets else (None, None)
            values = [v['value'] for v in t['values']] if t else []
            outcome = req.get('outcome') if req.get('outcome') in values else (saved.get('outcome') if saved.get('target') == target and saved.get('outcome') in values else
                      (first['value'] if first.get('column') == target and first.get('value') in values else (predict.default_outcome(t) if t else None)))
            feats = predict.features(df, target, outcome) if target else []
            if saved.get('target') == target and saved.get('use') and not req.get('target'):
                chosen = set(saved['use'])
                for f in feats:
                    f['use'] = f['name'] in chosen
            fairness = saved.get('fairness') if saved.get('target') == target and saved.get('fairness') is not None else [
                f['name'] for f in feats if (f['sensitive'] and f['kind'] == 'category') or (f['kind'] == 'category' and re.search(r'level|class|college|program|status|residen', f['name'], re.I) and not f.get('leak'))][:6]
            nv = nextvalue.options(df)  # people-by-term tables allow honest by-student and next-term checks
            history = {'id': nv['id'], 'time': nv['time']} if nv['id'] and nv['time'] else None
            return {'targets': targets, 'target': target, 'outcome': outcome, 'features': feats, 'fairness': fairness,
                    'history': history, 'timing': saved.get('timing', 'end'), 'link': saved.get('link', True),
                    'flag_top': saved.get('flag_top', 20), 'rows': len(df), 'has_model': doc.id in studio.models, 'next_ok': bool(nv['ids']),
                    'report': studio.models[doc.id][1] if doc.id in studio.models and req.get('with_report') else None}

        def api_predict_build(self, req):
            doc = studio.doc(req['doc'])
            spec = req['spec']
            flag_top = int(min(50, max(5, spec.get('flag_top', 20))))
            try:
                model, report = predict.build(self._visible_frame(doc), spec['target'], spec['outcome'], spec.get('use', []), spec.get('fairness', []), flag_top,
                                              history=spec.get('history'), timing=spec.get('timing', 'end'), link=spec.get('link', True))
            except predict.PredictError as exc:
                raise ApiError(str(exc))
            report['filtered'] = len(studio.visible(doc)) != len(doc.session.df)
            studio.models[doc.id] = (model, report)
            studio.meta.setdefault(doc.id, {'log': []})['model'] = {'target': spec['target'], 'outcome': spec['outcome'], 'use': [c for c in spec.get('use', []) if c in doc.session.df],
                                                                    'fairness': spec.get('fairness', []), 'flag_top': flag_top, 'timing': report['timing'], 'link': spec.get('link', True)}
            return {'report': report}

        def _model(self, doc):
            if doc.id not in studio.models:
                raise ApiError('Build the model first (Predict, then Build).')
            return studio.models[doc.id][0]

        def _scored(self, doc, req):
            model = self._model(doc)
            dest = studio.doc(req.get('into') or doc.id)
            df = dest.session.df
            rows = df.index
            if req.get('scope', 'unknown') == 'unknown' and model['target'] in df:
                rows = df.index[texts(df[model['target']]).str.strip().eq('')]
            if not len(rows):
                raise ApiError(f"Every row in {dest.label} already has a {model['target']} value. Choose 'all rows' to score them anyway.")
            scored = predict.score(model, df.loc[rows], full=df)
            return model, dest, rows, scored

        def api_predict_score(self, req):
            doc = studio.doc(req['doc'])
            model, dest, rows, scored = self._scored(doc, req)
            names = PREDICTION_COLUMNS
            out = dest.session.df.copy()
            for c in names:
                out[c] = out[c] if c in out else ''
                out[c] = out[c].astype(object)
            out.loc[rows, names[0]] = scored['chance'].map(lambda v: f'{v:.1f}')
            out.loc[rows, names[1]] = scored['level']
            out.loc[rows, names[2]] = scored['reasons']
            dest.session.commit(out)
            studio.meta.setdefault(dest.id, {'log': []})['log'].append({'time': datetime.now().strftime('%H:%M:%S'), 'step': None, 'revision': dest.session.revision,
                                                                        'name': f"Added predictions ({briefing.outcome_words(model['target'], model['outcome'])[0]}) to {len(rows):,} rows"})
            missing = model['design'].missing_columns
            return {'target': dest.id, 'rows': len(rows), 'high': int((scored['level'] == 'High').sum()), 'columns': names, 'missing_columns': missing}

        def api_predict_list(self, req):
            doc = studio.doc(req['doc'])
            model, dest, rows, scored = self._scored(doc, req)
            base = dest.session.df.loc[rows]
            base = base[[c for c in base.columns if c not in set(base.attrs.get(REVIEW, [])) and c not in PREDICTION_COLUMNS]]
            front = pd.DataFrame({PREDICTION_COLUMNS[0]: scored['chance'], PREDICTION_COLUMNS[1]: scored['level'], PREDICTION_COLUMNS[2]: scored['reasons']})
            table = pd.concat([front, base], axis=1).sort_values(PREDICTION_COLUMNS[0], ascending=False, kind='stable')
            if req.get('only_high'):
                table = table[table[PREDICTION_COLUMNS[1]] == 'High']
            table[PREDICTION_COLUMNS[0]] = table[PREDICTION_COLUMNS[0]].map(lambda v: f'{v:.1f}')
            new = studio.add(table.astype(str).reset_index(drop=True), f"{briefing.outcome_words(model['target'], model['outcome'])[0]}: highest risk first")
            return {'opened': [new.id], 'rows': len(table)}

        def api_forecast(self, req):
            doc = studio.doc(req['doc'])
            out = analyze.summarize(self._visible_frame(doc), req['spec'])
            out['change'] = analyze.change(out)
            out['filtered'] = len(studio.visible(doc)) != len(doc.session.df)
            try:
                out['forecast'] = predict.forecast(out, req.get('horizon', 2))
            except predict.PredictError as exc:
                raise ApiError(str(exc))
            return out

        # ------------------------------------------------------------- reports
        def _report_info(self, doc):
            meta = studio.meta.get(doc.id, {})
            filters = [f"{c}: {', '.join(map(str, spec.get('values', [])[:6])) or spec.get('mode')}" for c, spec in (doc.session.filters or {}).items()]
            if doc.session.query:
                filters.append(f'search "{doc.session.query}"')
            folder = Path(meta['path']).parent if meta.get('path') else (Path.home() / 'Documents' if (Path.home() / 'Documents').is_dir() else Path.home())
            return {'table': doc.label, 'rows': len(studio.visible(doc)), 'filters': filters,
                    'created': datetime.now().strftime('%Y-%m-%d %H:%M'), 'folder': str(folder)}

        def api_report_defaults(self, req):
            doc = studio.doc(req['doc'])
            info = self._report_info(doc)
            name = re.sub(r'[\\/*?:"<>|]', '_', doc.label) + ' report'
            if demo:  # reports come back as downloads; the PDF is made by the visitor's own browser (Print)
                return {**info, 'folder': '', 'name': name, 'has_model': doc.id in studio.models, 'browser': False, 'demo': True}
            return {**info, 'name': name, 'has_model': doc.id in studio.models, 'browser': bool(report.find_browser())}

        def api_report_excel(self, req):
            doc = studio.doc(req['doc'])
            frame = self._visible_frame(doc)
            charts = []
            for spec in req.get('charts', [])[:30]:
                summary = analyze.summarize(frame, spec)
                if spec.get('forecast'):
                    try:
                        summary['forecast'] = predict.forecast(summary, spec.get('horizon', 2))
                    except predict.PredictError:
                        pass
                kind = spec.get('pinnedType') or ('line' if summary['kind'] == 'time' and len(summary['groups']) > 2 else 'bar')
                charts.append((summary, kind, spec.get('title')))
            pred = studio.models[doc.id][1] if req.get('prediction') and doc.id in studio.models else None
            data = data_only(frame) if req.get('data') else None
            if not charts and not pred and data is None:
                raise ApiError('Choose at least one thing to put in the report.')
            try:
                if demo:
                    dest = studio.download_path(req.get('path'), '.xlsx')
                    report.excel(str(dest), self._report_info(doc), charts, pred, data)
                    return studio.offer_download(dest)
                return {'path': report.excel(req['path'], self._report_info(doc), charts, pred, data)}
            except report.ReportError as exc:
                raise ApiError(str(exc))

        def api_report_pdf(self, req):
            try:
                return {'path': report.pdf(req['html'], req['path'])}
            except report.ReportError as exc:
                raise ApiError(str(exc))

        # ------------------------------------------------------------- next-term numbers
        def api_next_options(self, req):
            doc = studio.doc(req['doc'])
            meta = studio.meta.get(doc.id, {})
            key = ('next_options', doc.id, doc.session.revision, id(doc.session.df), json.dumps(req, sort_keys=True, default=str),
                   json.dumps([meta.get('model'), meta.get('next_model'), meta.get('briefing'), doc.id in studio.models], sort_keys=True, default=str),
                   json.dumps(doc.session.filters, sort_keys=True, default=str), str(doc.session.query))
            return studio.once(key, lambda: Handler._next_options(self, req))

        def _next_options(self, req):
            doc = studio.doc(req['doc'])
            o = nextvalue.options(studio.visible_frame(doc))
            saved = studio.meta.get(doc.id, {}).get('next_model') or {}
            for k in ('id', 'time', 'target', 'threshold'):
                if saved.get(k) is not None and (k == 'threshold' or saved[k] in (o['ids'] if k == 'id' else o['times'] if k == 'time' else o['targets'])):
                    o[k] = saved[k]
            if saved.get('use') is not None:
                for f in o['features']:
                    f['use'] = f['name'] in saved['use']
            o['report'] = studio.next_models[doc.id][1] if doc.id in studio.next_models else None
            return o

        def api_next_build(self, req):
            doc = studio.doc(req['doc'])
            spec = req['spec']
            thr = spec.get('threshold')
            thr = float(thr) if thr not in (None, '') else None
            try:
                model, rep_ = nextvalue.build(studio.visible_frame(doc), spec['id'], spec['time'], spec['target'], spec.get('use', []), thr)
            except predict.PredictError as exc:
                raise ApiError(str(exc))
            studio.next_models[doc.id] = (model, rep_)
            studio.meta.setdefault(doc.id, {'log': []})['next_model'] = {'id': spec['id'], 'time': spec['time'], 'target': spec['target'], 'use': rep_['columns_used'], 'threshold': thr}
            return {'report': rep_}

        def api_next_list(self, req):
            doc = studio.doc(req['doc'])
            if doc.id not in studio.next_models:
                raise ApiError('Build the model first.')
            model, rep_ = studio.next_models[doc.id]
            out, summary = nextvalue.score(model, studio.visible_frame(doc), threshold=rep_['threshold'])
            new = studio.add(out, f"Predicted next {rep_['target']}")
            new.session.df.attrs['workbench_numeric_columns'] = list(out.attrs.get('workbench_numeric_columns', []))
            return {'opened': [new.id], **summary}

        # ------------------------------------------------------------- insights briefing
        def api_explain(self, req):
            """What each column holds and the numbers that look out of place, for the open table."""
            from ..core import reportpack
            frame = data_only(studio.doc(req['doc']).session.df)
            prof = smartclean.profile(frame)
            odd, summary = reportpack.unusual(frame, prof, limit=200)
            clean = lambda df: json.loads(df.to_json(orient='records', force_ascii=False)) if len(df) else []
            return {'columns': clean(reportpack.dictionary(frame, prof)), 'unusual': clean(odd), 'summary': clean(summary), 'rows': len(frame)}

        def api_briefing(self, req):
            if req.get('setup') or req.get('reset'):  # saves the choice on the table, so wait for other changes
                with studio.lock:
                    return studio.briefing(studio.doc(req['doc']), req)
            doc = studio.doc(req['doc'])
            ask = json.dumps({k: v for k, v in req.items() if k != 'doc'}, sort_keys=True, default=str)
            return studio.once(('briefing', doc.id, doc.session.revision, id(doc.session.df), json.dumps(studio.meta.get(doc.id, {}).get('briefing'), sort_keys=True, default=str), ask),
                               lambda: studio.briefing(doc, req))

        def api_briefing_export(self, req):
            doc = studio.doc(req['doc'])
            if demo:
                dest = studio.download_path(req.get('path') or doc.label + ' briefing', '.xlsx')
                briefing.to_workbook(studio.briefing(doc, {}), dest, data_only(doc.session.df))
                return studio.offer_download(dest)
            dest = Path(req['path']).expanduser()
            if dest.suffix.lower() != '.xlsx':
                dest = dest.with_suffix('.xlsx')
            if str(dest.resolve()) in studio.workspace.protected_paths:
                raise ApiError('That is one of your source files; choose another name.')
            dest.parent.mkdir(parents=True, exist_ok=True)
            briefing.to_workbook(studio.briefing(doc, {}), dest, data_only(doc.session.df))
            return {'path': str(dest)}

        def api_samples(self, req):
            return {'industries': [{'id': 'school', 'title': 'School enrollment', 'text': 'Term files of students with GPA, holds and retention'}]
                    + [{'id': k, 'title': t, 'text': d} for k, (t, d) in industries.INDUSTRIES.items()]}

        def api_sample(self, req):
            """Write made-up sample files (once) and open them. School: term files combined, plus Advisors;
            other industries: the main table plus its lookup file (for Clean everything to fill gaps from)."""
            kind = req.get('kind') or 'school'
            if kind != 'school':
                files = industries.write(kind, rules.APP_DIR / 'Sample data')
                def reuse(f):  # a sample that's already open is shown again, not opened a second time
                    same = [d.id for d in studio.workspace.documents
                            if str((studio.meta.get(d.id, {}).get('source') or {}).get('path', '')) == str(f)]
                    return same or studio.open_path(f)['opened']
                opened = [i for f in files for i in reuse(f)]
                frame = studio.workspace.get(opened[0]).session.df
                return {'opened': opened, 'folder': str(Path(files[0]).parent), 'rows': len(frame), 'files': len(files),
                        'title': industries.INDUSTRIES[kind][0]}
            info = sample.write(rules.APP_DIR / 'Sample data')
            mine = [d.id for d in studio.workspace.documents
                    if str((studio.meta.get(d.id, {}).get('source') or {}).get('folder', '')) == str(info['enrollment'])]
            if mine:  # already open: show it again rather than a second copy
                adv = [d.id for d in studio.workspace.documents
                       if str((studio.meta.get(d.id, {}).get('source') or {}).get('path', '')) == str(info['advisors'])]
                frame = studio.workspace.get(mine[0]).session.df
                return {'opened': [mine[0], *adv[:1]], 'folder': info['folder'], 'rows': len(frame), 'files': len(info['files'])}
            spec = {'kind': 'folder', 'folder': info['enrollment'], 'pattern': '*', 'subfolders': False, 'sheet': None, 'renames': {}, 'add_source': True}
            frame, rep_ = sources.combine(spec['folder'])
            doc = studio.add(studio.tidy(frame), 'Sample enrollment', source=spec)
            studio.meta[doc.id]['log'].append({'time': datetime.now().strftime('%H:%M:%S'), 'name': f"Combined {len(info['files'])} sample files", 'step': None, 'revision': doc.session.revision})
            adv = studio.open_path(info['advisors'])['opened']
            return {'opened': [doc.id, *adv], 'folder': info['folder'], 'rows': len(frame), 'files': len(info['files'])}

        # ------------------------------------------------------------------ SQL
        def api_sql_info(self, req):
            if not sql.available():
                return {'available': False, 'tables': [], 'examples': []}
            this = req.get('doc')
            docs = studio.workspace.documents
            simple = sql.names([d.label for d in docs])
            tables = []
            for d in docs:
                frame = data_only(d.session.df)
                numeric = set(sql.number_columns(frame)) if req.get('typed', True) else set()
                tables.append({'doc': d.id, 'label': d.label, 'name': simple[d.label], 'rows': len(frame), 'this': d.id == this,
                               'columns': [{'name': c, 'type': 'number' if c in numeric else 'text'} for c in frame.columns]})
            me = next((t['label'] for t in tables if t['this']), None)
            return {'available': True, 'version': sql.version(), 'tables': tables, 'examples': sql.examples(tables, me),
                    'preview_rows': sql.PREVIEW_ROWS, 'timeout': sql.TIMEOUT}

        def api_sql_run(self, req):
            with studio.lock:
                q = studio.sql_query(req.get('doc'), req.get('typed', True))
            with q:
                return q.preview(req.get('sql', ''))

        def api_sql_open(self, req):
            with studio.lock:
                q = studio.sql_query(req.get('doc'), req.get('typed', True))
                this = next((d.label for d in studio.workspace.documents if d.id == req.get('doc')), None)
            with q:
                frame = q.frame(req.get('sql', ''))
            if demo and len(frame) > DEMO_MAX_ROWS:
                raise ApiError(f'The public demo keeps tables under {DEMO_MAX_ROWS:,} rows; add a LIMIT or a WHERE.')
            spec = {'kind': 'sql', 'sql': sql.check(req.get('sql', '')), 'this': this, 'typed': bool(req.get('typed', True))}
            with studio.lock:
                doc = studio.add(studio.tidy(frame), req.get('label') or 'Query result', source=spec)
                doc.session.df.attrs['workbench_numeric_columns'] = list(frame.attrs.get('workbench_numeric_columns', []))
                doc.base_frame.attrs['workbench_numeric_columns'] = list(frame.attrs.get('workbench_numeric_columns', []))
                studio.meta[doc.id]['log'].append({'time': datetime.now().strftime('%H:%M:%S'), 'name': f'Created from SQL ({len(frame):,} rows)', 'step': None, 'revision': doc.session.revision})
            return {'opened': [doc.id], 'rows': len(frame)}

        def api_project_save(self, req):
            return studio.save_project(req['path'])

        def api_project_open(self, req):
            return studio.open_project(req['path'])

        def api_bye(self, req):
            studio.last_bye = time.time()

        def api_client_error(self, req):
            """Problems inside the window are written to logs/studio.log so they can be diagnosed."""
            print(f"[window] {str(req.get('message', ''))[:500]} @ {str(req.get('where', ''))[:200]}", flush=True)

        def api_column_insights(self, req):
            doc = studio.doc(req['doc'])
            if req['column'] not in doc.session.df:
                raise ApiError('That column is no longer available.')
            return insights.column(doc.session.df, req['column'])

        def api_table_insights(self, req):
            doc = studio.doc(req['doc'])
            df = doc.session.df
            return studio.once(('table_insights', doc.id, doc.session.revision, id(df), df.shape), lambda: Handler._table_insights(self, df))

        def _table_insights(self, df):
            out = insights.table(df)
            cols = [c for c in df.columns if c not in df.attrs.get(REVIEW, [])]
            # quick suggestions across columns (first 60 columns)
            sugg = []
            for c in cols[:60]:
                try:
                    for s in insights.column(df, c)['suggestions']:
                        sugg.append(s)
                except Exception:
                    continue
            out['suggestions'] = sorted(sugg, key=lambda s: -s['count'])[:40]
            try:
                plan = cleanup.plan(df)
                out['cleanup'] = {'fixes': len(plan), 'cells': sum(i['count'] for i in plan)}
                covered = {(i['tool'], i['column']) for i in plan}
                out['suggestions'] = [x for x in out['suggestions'] if not any((x['tool'], c) in covered for c in x['columns'])]
            except Exception:
                out['cleanup'] = {'fixes': 0, 'cells': 0}
            return out

        def api_quality(self, req):
            return insights.quality(studio.doc(req['doc']).session.df)

        def api_formula_check(self, req):
            doc = studio.doc(req['doc'])
            from ..core.formulas import Formula
            frame = data_only(doc.session.df)
            try:
                formula = Formula(req.get('formula', ''), list(frame), frame)
                values = []
                for _, row in frame.head(5).iterrows():
                    try:
                        values.append(text(formula.evaluate(row)))
                    except Exception as exc:
                        values.append('#ERROR: ' + (getattr(exc, 'message', None) or str(exc)))
                return {'ok': True, 'sample': values, 'fields': list(getattr(formula, 'fields', []))}
            except Exception as exc:
                return {'ok': False, 'error': str(exc)}

        def api_save(self, req):
            doc = studio.doc(req['doc'])
            path = studio.save_copy(doc, req.get('path'), req.get('format', 'xlsx'))
            return {'path': path, 'doc': studio.describe(doc)}

        def api_save_workbook(self, req):
            return {'path': studio.export_workbook(req['docs'], req['path'])}

        def api_reveal(self, req):
            path = Path(req['path'])
            target = path if path.is_dir() else path.parent
            if os.name == 'nt':
                if path.is_file():
                    subprocess.Popen(['explorer', '/select,', str(path)])
                else:
                    os.startfile(str(target))  # noqa
            elif sys.platform == 'darwin':
                subprocess.Popen(['open', str(target)])
            else:
                subprocess.Popen(['xdg-open', str(target)])

        # recipes ------------------------------------------------------
        def api_recipes(self, req):
            return studio.recipes.read()

        def api_recipe_save(self, req):
            recipe = validate_recipe(req['recipe'])
            studio.recipes.save(recipe)
            return studio.recipes.read()

        def api_recipe_delete(self, req):
            studio.recipes.remove(req['name'])
            return studio.recipes.read()

        def api_recipe_fields(self, req):
            recipe = next((r for r in studio.recipes.read()['recipes'] if r['name'] == req['name']), None)
            if recipe is None:
                raise ApiError('That saved workflow no longer exists.')
            doc = studio.doc(req['doc'])
            cols = [c for c in doc.session.df.columns if c not in doc.session.df.attrs.get(REVIEW, [])]
            fields = input_fields(recipe['steps'])
            refs = sorted({r['alias'] for s in recipe['steps'] for r in s.get('references', [])})
            return {'fields': fields, 'missing': [f for f in fields if f not in cols], 'references': refs,
                    'open_tables': [d.label for d in studio.workspace.documents if d.id != doc.id], 'steps': recipe['steps']}

        def api_recipe_run(self, req):
            recipe = next((r for r in studio.recipes.read()['recipes'] if r['name'] == req['name']), None)
            if recipe is None:
                raise ApiError('That saved workflow no longer exists.')
            doc = studio.doc(req['doc'])
            mapping = {k: v for k, v in (req.get('mapping') or {}).items() if v and v != k}
            bound = bind_recipe(recipe, mapping) if mapping else validate_recipe(recipe)
            alias_map = req.get('references') or {}
            for s in bound['steps']:
                for r in s.get('references', []):
                    r['alias'] = alias_map.get(r['alias'], r['alias'])
            if req.get('preview'):
                before = doc.session.df
                after = pipeline.run(before, bound['steps'], studio.references(doc.id), None)
                return pipeline.summarize(before, after, 60)
            summary = studio.apply(doc, bound['steps'], None, recipe['name'])
            return {'summary': summary, 'doc': studio.describe(doc)}

        def api_recipe_run_steps(self, req):
            doc = studio.doc(req['doc'])
            steps = [studio.build_step(doc, s) for s in validate_recipe({'name': 'Steps', 'steps': req['steps']})['steps']]
            before = doc.session.df
            after = pipeline.run(before, steps, studio.references(doc.id), None)
            return pipeline.summarize(before, after, 60)

        def api_recipe_import(self, req):
            data = req['data']
            recipe = data.get('recipe', data) if isinstance(data, dict) else None
            recipe = validate_recipe(recipe)
            studio.recipes.save(recipe)
            return studio.recipes.read()

        def api_log_to_recipe(self, req):
            doc = studio.doc(req['doc'])
            steps = [deepcopy(e['step']) for e in studio.meta.get(doc.id, {}).get('log', []) if e.get('step')]
            if not steps:
                raise ApiError('No tool steps have been applied to this table yet.')
            for s in steps:
                for r in s.get('references', []):
                    r.pop('frame', None)
            return {'steps': steps}

        # settings & plugins ---------------------------------------------
        def api_settings(self, req):
            if demo:  # the data rules are shared by every visitor and never change; window preferences apply to this visitor only
                mine = deepcopy(studio.settings)
                wanted = (req.get('settings') or {}).get('studio') or {}
                mine['studio'].update({k: wanted[k] for k in DEMO_UI_SETTINGS if k in wanted})
                studio.settings = mine
                return {'settings': mine, 'catalog': registry.catalog()}
            studio.settings = rules.save(req['settings'])
            return {'settings': studio.settings, 'catalog': registry.catalog(plugins.tools())}

        def api_plugins_reload(self, req):
            tools, errors = plugins.load()
            return {'catalog': registry.catalog(tools), 'plugin_errors': errors}

        def api_open_folder(self, req):
            kind = req.get('kind')
            folder = plugins.ensure_folder() if kind == 'plugins' else rules.APP_DIR
            self.api_reveal({'path': str(folder)})
            return {'path': str(folder)}

        def api_busy(self, req):
            """What the app is doing right now (for 'not responding'): the code each working thread is in."""
            import traceback as tb
            out = []
            for tid, frame in sys._current_frames().items():
                stack = tb.extract_stack(frame)
                mine = [f for f in stack if 'workbench' in f.filename.replace('\\', '/')]
                if mine:
                    out.append([f'{os.path.basename(f.filename)}:{f.lineno} {f.name}' for f in mine[-8:]])
            return {'threads': out}

        def api_shutdown(self, req):
            # every open window learns it's stopping on its next check-in (every few seconds) and closes itself
            studio.closing = True
            server = self.server

            def stop():
                time.sleep(3.5)
                close_windows()  # any window that couldn't close itself (an old page, an error screen)
                server.shutdown()
            threading.Thread(target=stop, daemon=True).start()
            return {'closing': True}

    return Handler


BROWSERS = [
    r'%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe', r'%ProgramFiles%\Microsoft\Edge\Application\msedge.exe',
    r'%ProgramFiles%\Google\Chrome\Application\chrome.exe', r'%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe',
    r'%LocalAppData%\Google\Chrome\Application\chrome.exe',
]


def window_profile():
    """The app window's own browser profile: it runs as its own process, so the engine can see exactly when
    the window is closed, and nothing from your everyday browser (extensions, sleeping tabs) slows it down."""
    base = Path(os.environ.get('LOCALAPPDATA') or rules.APP_DIR) / 'JaredKing' / 'DataWorkbench' / 'window'
    base.mkdir(parents=True, exist_ok=True)
    return base


def close_windows():
    """Close Data Workbench's own app windows: only the browser processes using its private window profile,
    never the everyday browser."""
    if os.name != 'nt':
        return
    profile = str(window_profile()).replace("'", "''")
    script = ("Get-CimInstance Win32_Process -Filter \"Name='msedge.exe' OR Name='chrome.exe'\" | "
              f"Where-Object {{ $_.CommandLine -like '*{profile}*' }} | ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }}")
    try:
        subprocess.run(['powershell', '-NoProfile', '-Command', script], timeout=20, capture_output=True,
                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, subprocess.TimeoutExpired):
        pass


WINDOW_FLAGS = [
    '--window-size=1480,940', '--no-first-run', '--no-default-browser-check', '--disable-extensions', '--disable-sync',
    '--disable-component-update', '--disable-background-mode',
    # keep working at full speed when minimised, behind other windows, or after the computer wakes up
    '--disable-background-timer-throttling', '--disable-renderer-backgrounding', '--disable-backgrounding-occluded-windows',
    '--disable-features=CalculateNativeWinOcclusion,msEdgeSleepingTabs,IntensiveWakeUpThrottling',
]


def open_window(url):
    """Open the studio in its own app window. Returns the window's process when it can be watched, else None."""
    for candidate in BROWSERS:
        exe = Path(os.path.expandvars(candidate))
        if exe.is_file():
            try:
                return subprocess.Popen([str(exe), '--app=' + url, '--user-data-dir=' + str(window_profile()), *WINDOW_FLAGS])
            except OSError:
                continue
    for name in ('microsoft-edge', 'google-chrome', 'chromium', 'chromium-browser'):
        import shutil
        exe = shutil.which(name)
        if exe:
            return subprocess.Popen([exe, '--app=' + url, '--user-data-dir=' + str(window_profile()), *WINDOW_FLAGS])
    import webbrowser
    webbrowser.open(url)
    return None


def watch_windows(studio, httpd, window=None, grace=20, handoff=8, settle=3, tick=2):
    """Stop only when you close the window.

    With its own window process (the normal case) the engine simply waits for that process to end: sleep,
    hibernate, minimising or hours without use never stop it. If you open the app again while it runs, the
    new window joins the same process, so it keeps running until the last one is closed. Without a window
    process (a plain browser tab) it stops once the tab says goodbye and no window has checked in since."""
    def stop(reason):
        print(reason, flush=True)
        httpd.shutdown()

    def loop():
        proc = window
        if proc is not None:
            started = time.time()
            proc.wait()
            if time.time() - started < handoff:
                proc = None  # the window was handed to an already-open app window: fall back to goodbyes
            else:
                time.sleep(settle)
                if time.time() - studio.last_ping > 2 * settle:
                    return stop('The Data Workbench window was closed; stopping.')
        while True:  # a browser tab (or a hand-off): stop after a goodbye that no window answered
            time.sleep(tick)
            now = time.time()
            if studio.last_bye > studio.last_ping and now - studio.last_bye > grace:
                return stop('The Data Workbench window was closed; stopping.')
    threading.Thread(target=loop, daemon=True).start()


def warm_up():
    """Read a small made-up table once while Home is showing, so the first real Clean everything, Insights or
    Predict doesn't also pay for Python loading and checking everything it needs (several seconds on some PCs)."""
    try:
        time.sleep(3)  # the page has just asked for its first data: let it finish drawing
        began = time.perf_counter()
        import pandas as pd
        n = 240
        frame = pd.DataFrame({
            'Customer ID': [f'C{1000 + i}' for i in range(n)], 'Name': [['Ana Diaz', 'BOB LEE', 'cara moe'][i % 3] for i in range(n)],
            'Email': [f'p{i}@Example.com ' for i in range(n)], 'Phone': [f'(555) 201-{1000 + i}' for i in range(n)],
            'Visit Date': [f'2025-{1 + i % 12:02d}-{1 + i % 27:02d}' if i % 2 else f'{1 + i % 12}/{1 + i % 27}/2025' for i in range(n)],
            'Plan': [['Basic', 'basic ', 'Pro', 'N/A'][i % 4] for i in range(n)], 'Amount': [f'${(i * 7) % 300}.50' for i in range(n)],
            'Churned': [['Yes', 'No', 'No', ''][i % 4] for i in range(n)], 'State': [['TX', 'Texas', 'CA'][i % 3] for i in range(n)]})
        from ..core import briefing as _b, cleanup as _c, insights as _i, predict as _p, smartclean as _s
        _s.move_misplaced(frame, {c: i['kind'] for c, i in _s.profile(frame).items()})
        _c.everything(frame)
        _s.plan(frame)
        _i.table(frame)
        for c in frame.columns:
            _i.column(frame, c)
        _b.build(frame)
        _p.features(frame, 'Churned', 'Yes')
        print(f'Warmed up in {time.perf_counter() - began:.1f}s', flush=True)
    except Exception as exc:  # only a head start; any problem shows up properly when the user does it
        print(f'Warm-up stopped: {exc!r}', flush=True)


def serve(port=0, open_browser=True, studio=None, token=None, ready=None, app_window=False):
    from ..fullspeed import full_speed
    full_speed()  # windowless, so Windows would otherwise keep it on slow cores (see fullspeed.py)
    studio = studio or Studio()
    token = token or secrets.token_urlsafe(24)
    try:
        httpd = ThreadingHTTPServer(('127.0.0.1', port), make_handler(studio, token))
    except OSError:  # the usual port is taken: any free one
        httpd = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(studio, token))
    httpd.daemon_threads = True
    url = f'http://127.0.0.1:{httpd.server_address[1]}/'
    print('Data Workbench Studio is running at ' + url, flush=True)
    print('Keep this window open while you work. Close it (or press Ctrl+C) to stop.', flush=True)
    window = None
    if open_browser:
        if app_window:
            window = open_window(url)  # straight away: the server is already listening
        else:
            import webbrowser
            threading.Timer(0.1, lambda: webbrowser.open(url)).start()
    if app_window:
        studio.last_ping = time.time() + 60  # allow time for the window to open
        watch_windows(studio, httpd, window)
    if ready:
        ready(url, token, httpd)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return url
