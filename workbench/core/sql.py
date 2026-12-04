"""SQL across open tables, powered by DuckDB (optional package).

Every query runs in a fresh in-memory DuckDB database that can see only copies of the open tables:
reading or writing files, installing extensions, attaching databases and changing settings are all
switched off, and only one SELECT-style statement is accepted. Your tables are never changed; a
result becomes a new table only when you ask for it.

Tables are reachable by a simple name (``fall_2024_roster``), by their exact label in double quotes
(``"Fall 2024 Roster"``) and the current table as ``this``. Blank cells are NULL. With ``typed`` on,
columns holding only plain numbers (``3.5``, ``120``; no leading zeros, not ID/phone/code columns)
are numbers, so ``AVG(GPA)`` just works; everything else stays text, so IDs keep their zeros.
``num(x)`` turns text like ``$1,200`` or ``85%`` into a number, and ``term_sort(x)`` puts terms such as
``Fall 2024``, ``SP25`` or ``202510`` in time order (``ORDER BY term_sort(Term)``), like Analyze does.
"""
import os
import re
import threading
import time
from datetime import date, datetime, time as dtime
from decimal import Decimal
import math
import pandas as pd
from .files import data_only
from .text import texts

PREVIEW_ROWS = 200
MAX_ROWS = 2_000_000
TIMEOUT = 45  # seconds; the studio's window watchdog allows 75
PLAIN_NUMBER = r'-?(?:0|[1-9]\d*)(?:\.\d+)?'
ID_LIKE = re.compile(r'(^|[^a-z])(id|ids|l#|lnum|lnumber|code|codes|zip|zipcode|postal|phone|cell|mobile|ssn|pidm|banner|number|no|#)([^a-z]|$)', re.I)
RESERVED = {'this', 'select', 'from', 'where', 'group', 'order', 'by', 'table', 'join', 'on', 'as', 'and', 'or', 'not',
            'limit', 'union', 'with', 'having', 'case', 'when', 'then', 'else', 'end', 'in', 'is', 'null', 'all', 'any'}
ALLOWED_START = re.compile(r'^\s*(?:\(\s*)*(select|with|from|values|pivot|unpivot|describe|summarize|table)\b', re.I)

EXAMPLES = [
    ('First rows', 'SELECT *\nFROM this\nLIMIT 100'),
    ('Count by a column', 'SELECT {group}, COUNT(*) AS rows\nFROM this\nGROUP BY {group}\nORDER BY rows DESC'),
    ('Average by group', 'SELECT {group}, ROUND(AVG({number}), 2) AS average, COUNT(*) AS rows\nFROM this\nGROUP BY {group}\nORDER BY {order}'),
    ('Duplicates', 'SELECT {first}, COUNT(*) AS copies\nFROM this\nGROUP BY {first}\nHAVING COUNT(*) > 1\nORDER BY copies DESC'),
    ('Join another table', 'SELECT a.*, b.*\nFROM this AS a\nLEFT JOIN {other} AS b\n  ON TRIM(UPPER(a.{first})) = TRIM(UPPER(b.{first}))'),
    ('Rows missing from another table', 'SELECT a.*\nFROM this AS a\nANTI JOIN {other} AS b\n  ON a.{first} = b.{first}'),
    ('Summary of every column', 'SUMMARIZE this'),
]


# Same order as analyze.term_key: year, then Winter < Spring < Summer < Fall; Banner codes 202510 by code.
TERM_SORT = r"""CREATE MACRO term_sort(x) AS (
  TRY_CAST(regexp_extract(lower(trim(CAST(x AS VARCHAR))), '((?:19|20)\d{2})', 1) AS INTEGER) * 100 + CASE
    WHEN regexp_matches(lower(trim(CAST(x AS VARCHAR))), '^(?:19|20)\d{2}(?:10|20|30|40|50|60|70|80|90)$') THEN CAST(right(trim(CAST(x AS VARCHAR)), 2) AS INTEGER)
    WHEN regexp_matches(lower(CAST(x AS VARCHAR)), '(^|[^a-z])winter([^a-z]|$)') THEN 0
    WHEN regexp_matches(lower(CAST(x AS VARCHAR)), '(^|[^a-z])(spring|sp)([^a-z]|$)') THEN 1
    WHEN regexp_matches(lower(CAST(x AS VARCHAR)), '(^|[^a-z])(summer|sum|su)([^a-z]|$)') THEN 2
    WHEN regexp_matches(lower(CAST(x AS VARCHAR)), '(^|[^a-z])(fall|autumn|fa)([^a-z]|$)') THEN 3
    ELSE 0 END)"""


class SqlError(ValueError):
    """A query problem worth showing to the person as-is."""


def available():
    try:
        import duckdb  # noqa: F401
        return True
    except ImportError:
        return False


def version():
    try:
        import duckdb
        return duckdb.__version__
    except ImportError:
        return None


def slug(label):
    s = re.sub(r'[^0-9a-z]+', '_', str(label).casefold()).strip('_') or 'table'
    if s[0].isdigit() or s in RESERVED:
        s = 't_' + s
    return s


def quote(name):
    name = str(name)
    return name if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', name) and name.casefold() not in RESERVED else '"' + name.replace('"', '""') + '"'


def names(labels):
    """{label: simple name}, unique, in the order given."""
    out, used = {}, set()
    for label in labels:
        base = s = slug(label)
        n = 2
        while s in used:
            s = f'{base}_{n}'
            n += 1
        used.add(s)
        out[label] = s
    return out


def number_columns(frame):
    """Columns that hold only plain numbers (and are not IDs, phones or codes)."""
    out = []
    for c in frame.columns:
        if ID_LIKE.search(str(c)):
            continue
        vals = texts(frame[c]).str.strip()
        filled = vals[vals.ne('')]
        if len(filled) and filled.str.fullmatch(PLAIN_NUMBER).all():
            out.append(c)
    return out


def prepare(frame, typed=True):
    """A DuckDB-ready copy: blanks are NULL, plain-number columns are numbers when typed."""
    frame = data_only(frame)
    numeric = set(number_columns(frame)) if typed else set()
    out = {}
    for c in frame.columns:
        vals = texts(frame[c])
        if c in numeric:
            nums = pd.to_numeric(vals.str.strip().where(vals.str.strip().ne('')), errors='coerce')
            whole = nums.dropna()
            out[c] = nums.astype('Int64') if len(whole) and (whole % 1 == 0).all() and whole.abs().max() < 2 ** 53 else nums.astype('Float64')
        else:
            out[c] = vals.where(vals.ne(''), None).astype(object)
    return pd.DataFrame(out, index=range(len(frame))), sorted(numeric)


def check(sql):
    import duckdb
    sql = (sql or '').strip().rstrip(';').strip()
    if not sql:
        raise SqlError('Write a query first, for example: SELECT * FROM this LIMIT 100')
    try:
        statements = duckdb.extract_statements(sql)
    except Exception as exc:
        raise SqlError(friendly(exc)) from None
    pivot = bool(re.match(r'^\s*(pivot|unpivot)\b', sql, re.I))
    if not statements or (len(statements) > 1 and not pivot):
        raise SqlError('Run one query at a time (remove the extra semicolon-separated statements).')
    if not ALLOWED_START.match(sql) or (not pivot and statements[0].type != duckdb.StatementType.SELECT):
        raise SqlError('Only queries that read data are allowed here (SELECT, WITH, PIVOT, SUMMARIZE …). '
                       'Your tables are never changed by SQL; use “Open as table” to keep a result.')
    return sql


def friendly(exc):
    msg = str(exc).strip()
    msg = re.sub(r'^\w+ Error:\s*', '', msg)
    msg = re.sub(r'\n?Did you mean "(?:pg_|duckdb_|sqlite_|information_schema)[^"]*"\??', '', msg)
    if 'Could not convert string' in msg or 'Conversion Error' in str(exc):
        msg += ('\nTip: a text column is being compared with a number column. Wrap it, e.g. CAST(col AS VARCHAR) '
                'or num(col), or switch off “Numbers as numbers”.')
    if re.search(r'Table with name \S+ does not exist', msg):
        msg += '\nTip: click a table on the right to insert its name.'
    if 'file system operations are disabled' in msg or 'Permission Error' in str(exc):
        msg = 'SQL here can only read the tables that are open in Data Workbench, not files or the internet. Open the file as a table first.'
    return msg


class Query:
    """One query against a snapshot of tables. ``tables`` is [(label, frame)], ``this`` a label or None."""

    def __init__(self, tables, this=None, typed=True):
        import duckdb
        config = {'threads': int(os.environ.get('DW_SQL_THREADS') or 4)}
        if os.environ.get('DW_SQL_MEMORY_LIMIT'):  # the public demo caps each query's memory
            config['memory_limit'] = os.environ['DW_SQL_MEMORY_LIMIT']
        self.con = duckdb.connect(':memory:', config=config)
        self.tables, self.numeric = [], {}
        simple = names([label for label, _ in tables])
        for label, frame in tables:
            data, numeric = prepare(frame, typed)
            name = simple[label]
            self.con.register(name, data)
            if label != name:
                self.con.execute(f'CREATE VIEW {quote(label)} AS SELECT * FROM {name}')
            if label == this:
                self.con.execute(f'CREATE VIEW this AS SELECT * FROM {name}')
            self.tables.append({'label': label, 'name': name, 'rows': len(data), 'this': label == this,
                                'columns': [{'name': c, 'type': 'number' if c in numeric else 'text'} for c in data.columns]})
        self.con.execute(r"""CREATE MACRO num(x) AS TRY_CAST(NULLIF(regexp_replace(CAST(x AS VARCHAR), '[,$%\s]', '', 'g'), '') AS DOUBLE)""")
        self.con.execute(TERM_SORT)
        self.con.execute("SET enable_external_access = false")
        self.con.execute("SET lock_configuration = true")

    def close(self):
        try:
            self.con.close()
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _run(self, sql, fn):
        timer = threading.Timer(TIMEOUT, self.con.interrupt)
        timer.start()
        try:
            return fn(sql)
        except Exception as exc:
            if 'INTERRUPT' in str(exc).upper():
                raise SqlError(f'The query took longer than {TIMEOUT} seconds and was stopped.') from None
            raise SqlError(friendly(exc)) from None
        finally:
            timer.cancel()

    def preview(self, sql, rows=PREVIEW_ROWS):
        sql = check(sql)
        start = time.perf_counter()

        def go(q):
            rel = self.con.sql(q)
            head = rel.limit(rows).df()
            total = self.con.execute(f'SELECT COUNT(*) FROM ({q}) AS q').fetchall()[0][0] if len(head) >= rows else len(head)
            return rel, head, total
        rel, head, total = self._run(sql, go)
        result, numeric = to_frame(head, rel.types)
        return {'columns': list(result.columns), 'types': [str(t) for t in rel.types], 'numeric': numeric,
                'rows': result.values.tolist(), 'total': int(total), 'ms': round((time.perf_counter() - start) * 1000)}

    def frame(self, sql):
        sql = check(sql)

        def go(q):
            n = self.con.execute(f'SELECT COUNT(*) FROM ({q}) AS q').fetchall()[0][0]
            if n > MAX_ROWS:
                raise SqlError(f'The result has {n:,} rows; the limit for a table is {MAX_ROWS:,}. Add a WHERE or GROUP BY.')
            rel = self.con.sql(q)
            return rel.df(), rel.types
        out, numeric = to_frame(*self._run(sql, go))
        out.attrs['workbench_numeric_columns'] = numeric
        return out


def cell(v):
    if v is None or v is pd.NA or v is pd.NaT:
        return ''
    if isinstance(v, float):
        if math.isnan(v):
            return ''
        if math.isinf(v):
            return str(v)
        if v.is_integer() and abs(v) < 1e15:
            return str(int(v))
        return repr(round(v, 10))
    if isinstance(v, bool):
        return 'TRUE' if v else 'FALSE'
    if isinstance(v, Decimal):
        return format(v.normalize(), 'f') if v == v.to_integral() else str(v)
    if isinstance(v, (pd.Timestamp, datetime)):
        return v.date().isoformat() if (v.hour, v.minute, v.second, v.microsecond) == (0, 0, 0, 0) else v.isoformat(sep=' ')
    if isinstance(v, (date, dtime)):
        return v.isoformat()
    if hasattr(v, 'tolist') and getattr(v, 'ndim', 0):  # list columns arrive as numpy arrays
        v = v.tolist()
    if isinstance(v, (list, tuple)):
        return ', '.join(cell(x) for x in v)
    if isinstance(v, dict):
        return ', '.join(f'{k}: {cell(x)}' for k, x in v.items())
    if hasattr(v, 'item'):  # numpy scalars
        return cell(v.item())
    return str(v)


NUMBER_TYPE = re.compile(r'^(U?(TINY|SMALL|BIG|HUGE)?INT(EGER)?|FLOAT|DOUBLE|REAL|DECIMAL.*)$', re.I)


def to_frame(result, types=None):
    """DuckDB result -> the studio's text table, plus which columns were numbers (by their SQL type)."""
    if types is None:
        numeric = [c for c in result.columns if pd.api.types.is_numeric_dtype(result[c]) and not pd.api.types.is_bool_dtype(result[c])]
    else:
        numeric = [c for c, t in zip(result.columns, types) if NUMBER_TYPE.match(str(t)) and (not len(result) or result[c].notna().any())]
    out = pd.DataFrame({c: [cell(v) for v in result[c].tolist()] for c in result.columns}, index=range(len(result)))
    out.columns = [str(c) for c in result.columns]
    return out, [str(c) for c in numeric]


def examples(tables, this=None):
    """Starter queries filled in with real column and table names."""
    me = next((t for t in tables if t['label'] == this), tables[0] if tables else None)
    if not me or not me['columns']:
        return []
    cols = [c['name'] for c in me['columns']]
    nums = [c['name'] for c in me['columns'] if c['type'] == 'number']
    group = next((c for c in cols if re.search(r'term|level|major|program|status|year|class', c, re.I)), cols[min(1, len(cols) - 1)])
    first = next((c for c in cols if ID_LIKE.search(c)), cols[0])
    order = f'term_sort({quote(group)})' if re.search(r'term', group, re.I) else quote(group)
    other = next((t for t in tables if t['label'] != me['label']), None)
    out = []
    for title, q in EXAMPLES:
        if '{number}' in q and not nums:
            continue
        if '{other}' in q:
            if not other:
                continue
            ofirst = next((c['name'] for c in other['columns'] if c['name'].casefold() == first.casefold()), None)
            if not ofirst:
                ofirst = next((c['name'] for c in other['columns'] if ID_LIKE.search(c['name'])), other['columns'][0]['name'] if other['columns'] else first)
            q = q.replace('b.{first}', 'b.' + quote(ofirst)).replace('{other}', other['name'])
        out.append({'title': title, 'sql': q.replace('{order}', order).replace('{group}', quote(group)).replace('{number}', quote(nums[0]) if nums else '')
                    .replace('{first}', quote(first))})
    return out
