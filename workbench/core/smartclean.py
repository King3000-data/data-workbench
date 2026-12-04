"""Smart clean: read every column, decide what it holds, and fix it the way the data itself suggests.

Works on any table (students, orders, inventory...). Three parts, all deterministic and undoable:

* ``profile`` / ``plan``: each column's kind (email, phone, ID, name, date, money, number, percent,
  yes/no, ZIP, state, code, category, text) and the fixes it needs. Fixes follow the majority: dates go
  to the format most rows already use, "shipped / SHIPPED" to the most common spelling, Y/TRUE/1 to the
  yes/no style most rows use. Placeholders such as N/A or null become real blanks.
* ``move_misplaced``: emails, phones, IDs, dates and names sitting in the wrong column move to the right
  one when that cell is blank, or are swapped back when two values sit in each other's columns.
* ``fill_from``: another table that shares a key (ID, email...) fills blank cells and brings across
  columns that describe the same person or item. Filled cells are never overwritten.

``run(frame, step, references)`` replays a recorded step, so Refresh repeats it on new data.
"""
import re
from functools import lru_cache
from collections import Counter
import numpy as np
import pandas as pd
from . import rules
from .text import texts

PLACEHOLDERS = {'n/a', 'na', 'n.a.', 'null', 'nil', 'none', '-', '--', '---', '?', '#n/a', 'nan', 'missing', 'not available', 'not applicable',
                '(blank)', 'blank', 'undefined', '.', '#value!', '#ref!', '#div/0!', '#name?', '#num!', '#null!'}
EMAIL = re.compile(r'^[^\s@,;]+@[^\s@,;]+\.[A-Za-z]{2,}$')
URL = re.compile(r'^(https?://|www\.)\S+$', re.I)
MONEY = re.compile(r'^\(?-?\s*[$€£]\s?-?[\d,]*\.?\d+\)?$|^\(?-?[\d,]*\.?\d+\s?[$€£]\)?$')
NUMBER = re.compile(r'^-?(\d{1,3}(,\d{3})+|\d+)(\.\d+)?$')
NUMBER_EU = re.compile(r'^-?(\d{1,3}(\.\d{3})+|\d+)(,\d+)?$')  # 1.234,5 where the country writes decimal commas
PERCENT = re.compile(r'^-?\d+(\.\d+)?\s?%$')
ZIP = re.compile(r'^\d{3,5}(?:[-\s]?\d{4})?$')
DATE_ISO = re.compile(r'^\d{4}-\d{1,2}-\d{1,2}(?:[ T]\d{1,2}:\d{2}(:\d{2})?)?$')
DATE_US = re.compile(r'^\d{1,2}/\d{1,2}/(\d{4}|\d{2})$')
DATE_DASH = re.compile(r'^\d{1,2}-\d{1,2}-\d{4}$')
DATE_LONG = re.compile(r'^(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{1,2},?\s+\d{4}$', re.I)
DATE_DMY = re.compile(r'^\d{1,2}\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{4}$', re.I)
NAME = re.compile(r"^[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ'’.\-]+(?:,? [A-Za-zÀ-ÿ][A-Za-zÀ-ÿ'’.\-]+){1,3}$")
ICD10 = re.compile(r'^[A-TV-Z]\d[0-9AB](?:\.?[0-9A-TV-Z]{1,4})?$', re.I)        # diagnosis codes: E11.9, I10, J45.909
QUARTER = re.compile(r'^(?:(?:fy\s*)?q([1-4])[\s\-/]*(?:fy\s*)?(\d{4}|\d{2})|(?:fy\s*)?(\d{4})[\s\-/]*q([1-4]))$', re.I)
MONTH_YEAR = re.compile(r'^(?:(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?[\s\-/]+((?:19|20)\d{2})|((?:19|20)\d{2})-(0?[1-9]|1[0-2]))$', re.I)
MONTHS3 = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec']
SERIAL = re.compile(r'^\d{4,5}(?:\.\d+)?$')                                            # Excel's day numbers (45231 = 2023-11-01)
CURRENCY_SIGNS = {'$': 'USD', '€': 'EUR', '£': 'GBP', '¥': 'JPY', '₹': 'INR'}
CURRENCY_CODES = {'usd', 'eur', 'gbp', 'cad', 'mxn', 'aud', 'jpy', 'inr', 'chf', 'cny'}
# values that mean the same thing however they're written; each column keeps its own most common spelling
SYNONYMS = [
    {'m', 'male', 'man'}, {'f', 'female', 'woman'},
    {'us', 'usa', 'u s', 'u s a', 'united states', 'united states of america', 'america'},
    {'uk', 'u k', 'united kingdom', 'great britain', 'britain'}, {'mexico', 'mex', 'méxico'},
]
SYNONYM_OF = {w: i for i, fam in enumerate(SYNONYMS) for w in fam}
CODE_PARTS = re.compile(r'^([A-Za-z]{1,8})([ \-_]?)(\d[\dA-Za-z \-]*)$')
CODE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9\-_/.]*[A-Za-z0-9]$')
BOOL = {'y': True, 'yes': True, 'true': True, 't': True, '1': True, 'n': False, 'no': False, 'false': False, 'f': False, '0': False}
BOOL_STYLES = {'Yes/No': ('Yes', 'No'), 'Y/N': ('Y', 'N'), 'TRUE/FALSE': ('TRUE', 'FALSE'), 'True/False': ('True', 'False'), '1/0': ('1', '0')}
STATES = {'AL': 'Alabama', 'AK': 'Alaska', 'AZ': 'Arizona', 'AR': 'Arkansas', 'CA': 'California', 'CO': 'Colorado', 'CT': 'Connecticut',
          'DE': 'Delaware', 'DC': 'District of Columbia', 'FL': 'Florida', 'GA': 'Georgia', 'HI': 'Hawaii', 'ID': 'Idaho', 'IL': 'Illinois',
          'IN': 'Indiana', 'IA': 'Iowa', 'KS': 'Kansas', 'KY': 'Kentucky', 'LA': 'Louisiana', 'ME': 'Maine', 'MD': 'Maryland',
          'MA': 'Massachusetts', 'MI': 'Michigan', 'MN': 'Minnesota', 'MS': 'Mississippi', 'MO': 'Missouri', 'MT': 'Montana',
          'NE': 'Nebraska', 'NV': 'Nevada', 'NH': 'New Hampshire', 'NJ': 'New Jersey', 'NM': 'New Mexico', 'NY': 'New York',
          'NC': 'North Carolina', 'ND': 'North Dakota', 'OH': 'Ohio', 'OK': 'Oklahoma', 'OR': 'Oregon', 'PA': 'Pennsylvania',
          'RI': 'Rhode Island', 'SC': 'South Carolina', 'SD': 'South Dakota', 'TN': 'Tennessee', 'TX': 'Texas', 'UT': 'Utah',
          'VT': 'Vermont', 'VA': 'Virginia', 'WA': 'Washington', 'WV': 'West Virginia', 'WI': 'Wisconsin', 'WY': 'Wyoming', 'PR': 'Puerto Rico'}
STATE_LOOKUP = {**{k.casefold(): k for k in STATES}, **{v.casefold(): k for k, v in STATES.items()},
                **{'tex': 'TX', 'tex.': 'TX', 'calif': 'CA', 'calif.': 'CA', 'fla': 'FL', 'fla.': 'FL', 'penn': 'PA', 'mass': 'MA', 'mass.': 'MA'}}
LABELS = {
    'month': 'One way of writing months', 'quarter': 'One way of writing quarters', 'medcode': 'Consistent diagnosis codes',
    'placeholders': 'Turn placeholders (N/A, null, -) into blanks', 'date': 'One date format', 'money': 'Plain amounts',
    'number': 'Plain numbers', 'bool': 'One yes/no style', 'category': 'One spelling per category', 'zip': 'Fix ZIP codes',
    'state': 'One state style', 'code': 'Consistent codes', 'url': 'Tidy web addresses', 'percent': 'One percent style',
}
NOT_MONEY = re.compile(r'^(?!.*(?:price|cost|wage|salary|pay\s*rate|hourly\s*rate|\bfee|charge|amount|\bamt\b)).*(?:hour|\bhrs?\b|credits?\b(?!.*(amount|amt|balance|limit|line))|count|\bqty\b|quantity|\bunits?\b|points?|score|days?\b|miles|visits|rate\b|%|percent|pct|\bnumber\b|#)', re.I)
KIND_NAMES = {'month': 'months', 'identifier': 'ID numbers', 'quarter': 'quarters', 'medcode': 'diagnosis codes', 'email': 'emails', 'phone': 'phones', 'id': 'IDs', 'name': 'names', 'date': 'dates', 'money': 'amounts',
              'number': 'numbers', 'percent': 'percentages', 'bool': 'yes/no values', 'zip': 'ZIP codes', 'state': 'states',
              'code': 'codes', 'category': 'categories', 'url': 'web addresses', 'text': 'text', 'blank': 'empty'}
HEADS = [('email', r'e-?mail'), ('phone', r'phone|mobile|cell\b|tel\b|fax'), ('zip', r'\bzip|postal|postcode'),
         ('state', r'^state$|\bstate\b(?!ment|us)|province'), ('date', r'date|\bdob\b|\bdos\b|birth|created|updated|shipped on|ordered on|\btime\b|seen|visit|admit|discharg|posted|expir'),
         ('money', r'amount|\bamt\b|price|cost|salary|wage|income|balance|total|revenue|fee|charge|billed|paid|payment|premium|copay|debit|credit|\$|usd|tuition|refund'),
         ('medcode', r'\bdx\b|diag|icd'),
         ('url', r'url|website|link'), ('percent', r'percent|pct|%|rate'), ('name', r'^name$|full ?name|first|last|customer$|contact$|student name|employee name')]


# --------------------------------------------------------------------------- value tests
def decimal_mark():
    """',' where the country setting writes 1.234,50; '.' otherwise (US default)."""
    from . import rules
    return ',' if rules.decimal_comma() else '.'


def parse_money(x, decimal=None):
    return _parse_money(x, decimal or decimal_mark())


@lru_cache(maxsize=1 << 20)
def _parse_money(x, decimal):
    """'$1,234.50', '€1.234,50', '12.00 USD', '(300.00)', '45.10-' -> (amount, currency or None); None if not an amount.
    Only '1,234' and '1.234' are truly ambiguous; they follow `decimal` (default: the country setting)."""
    v = x.strip()
    if not v or not re.search(r'\d', v):
        return None
    neg = False
    if v.startswith('(') and v.endswith(')'):
        neg, v = True, v[1:-1].strip()
    cur = None
    m = re.match(r'^([A-Za-z]{3})\s*(.+)$', v) or re.match(r'^(.+?)\s*([A-Za-z]{3})$', v)
    if m:
        code = m.group(1) if m.group(1).isalpha() else m.group(2)
        if code.casefold() not in CURRENCY_CODES:
            return None
        cur, v = code.upper(), (m.group(2) if m.group(1).isalpha() else m.group(1)).strip()
    for sign, code in CURRENCY_SIGNS.items():
        if sign in v:
            if cur and cur != code:
                return None
            cur, v = code, v.replace(sign, '').strip()
    if v.startswith('-') or v.endswith('-'):
        neg, v = not neg if v.startswith('-') else True, v.strip('-').strip()
    comma = decimal == ','
    if re.fullmatch(r'\d{1,3}[.,]\d{3}', v):                 # 1,234 or 1.234: the country decides
        v = v.replace('.', '').replace(',', '.') if comma else v.replace(',', '')
    elif re.fullmatch(r'\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+,\d{1,2}', v) or comma and re.fullmatch(r'\d+,\d+', v):  # 1.234,50 / 12,5
        v = v.replace('.', '').replace(',', '.')
    elif re.fullmatch(r'\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+', v):
        v = v.replace(',', '')
    else:
        return None
    return (-float(v) if neg else float(v)), cur


def is_money(x):
    """An amount that shows it is money: a currency sign or code, or accounting brackets."""
    p = parse_money(x)
    return bool(p) and (p[1] is not None or x.strip().startswith('('))


def date_style(v):
    if DATE_ISO.match(v):
        return 'iso'
    if DATE_US.match(v):
        return 'us'
    if DATE_DASH.match(v):
        return 'dash'
    if DATE_LONG.match(v):
        return 'long'
    if DATE_DMY.match(v):
        return 'dmy'
    return None


def is_phone(v):
    v = v.strip()
    if EMAIL.match(v) or DATE_US.match(v) or DATE_ISO.match(v):
        return False
    digits = re.sub(r'\D', '', v)
    if not (10 <= len(digits) <= 11) or (len(digits) == 11 and not digits.startswith('1')):
        return False
    return bool(re.fullmatch(r'\+?1?[\s.\-]?\(?\d{3}\)?[\s.\-]?\d{3}[\s.\-]?\d{4}', v))


def is_formatted_phone(v):
    return is_phone(v) and bool(re.search(r'[()\-.\s+]', v.strip()))


def is_lnumber(v):
    v = v.strip()
    return bool(v) and rules.looks_like_id(v)


def kind_of_value(v):
    """The strongest reading of one cell (used for moving misplaced values)."""
    v = v.strip()
    if not v:
        return None
    if EMAIL.match(v):
        return 'email'
    if is_lnumber(v):
        return 'id'
    if is_formatted_phone(v):
        return 'phone'
    if date_style(v):
        return 'date'
    return None


_ANY_DATE = '|'.join(f'(?:{rx.pattern})' if not rx.flags & re.I else f'(?i:{rx.pattern})'
                     for rx in (DATE_ISO, DATE_US, DATE_DASH, DATE_LONG, DATE_DMY))


def kinds_of_values(values):
    """{value: kind_of_value(value)} for many distinct values at once (same rules, done column-wide)."""
    vals = list(values)
    if len(vals) < 5000:
        return {u: kind_of_value(u) for u in vals}
    u = pd.Series(vals, dtype=object).str.strip()
    email = u.str.match(EMAIL.pattern).fillna(False).to_numpy(bool)
    r = rules._id()
    if r['prefix']:
        ident = u.str.fullmatch(re.escape(r['prefix']) + rf'[\s:#-]*[0-9]{{{r["digits"]}}}', case=False).fillna(False).to_numpy(bool)
    else:
        ident = np.zeros(len(u), bool)
    nd = u.str.count(r'\d').to_numpy()
    phone = np.zeros(len(u), bool)
    maybe = ~email & (nd >= 10) & (nd <= 11)  # only these can be phone numbers; the full test runs on them alone
    if maybe.any():
        w = u[maybe]
        digits = w.str.replace(r'\D', '', regex=True)
        phone[maybe] = (~w.str.match(DATE_US.pattern).to_numpy(bool) & ~w.str.match(DATE_ISO.pattern).to_numpy(bool)
                        & ~(digits.str.len().eq(11) & ~digits.str.startswith('1')).to_numpy()
                        & w.str.fullmatch(r'\+?1?[\s.\-]?\(?\d{3}\)?[\s.\-]?\d{3}[\s.\-]?\d{4}').to_numpy(bool)
                        & w.str.contains(r'[()\-.\s+]', regex=True).to_numpy(bool))
    date = u.str.match(_ANY_DATE).fillna(False).to_numpy(bool)
    kind = np.select([u.eq('').to_numpy(), email, ident, phone, date], [None, 'email', 'id', 'phone', 'date'], None)
    return dict(zip(vals, kind))


# --------------------------------------------------------------------------- column profile
def _share(values, test):
    """Share of values passing a test; each distinct value is tested once (a column of 'Yes'/'No' is two tests)."""
    if not len(values):
        return 0.0
    counts = values.value_counts()
    return float(sum(c for v, c in counts.items() if test(v)) / counts.sum())


_PROFILED = {}  # (settings, column name, values fingerprint) -> info: one click reads the same column several times


def _fingerprint(series):
    import hashlib
    try:
        h = pd.util.hash_pandas_object(series, index=False).to_numpy()
    except TypeError:
        h = pd.util.hash_pandas_object(texts(series), index=False).to_numpy()
    return hashlib.blake2b(h.tobytes(), digest_size=16).hexdigest()


def profile(frame):
    """{column: {kind, filled, distinct}} for every data column."""
    hidden = set(frame.attrs.get('workbench_review_columns', []))
    out = {}
    comma_country = decimal_mark() == ','
    for col in [c for c in frame.columns if c not in hidden]:
        key = (id(rules._cache), str(col), len(frame), _fingerprint(frame[col]))
        if key in _PROFILED:
            out[col] = dict(_PROFILED[key])
            continue
        if len(_PROFILED) > 2000:
            _PROFILED.clear()
        v = _strip(frame[col])
        filled = v[v.ne('') & ~_umap(v, str.casefold).isin(PLACEHOLDERS)]
        sample = filled if len(filled) <= 2500 else filled.sample(2500, random_state=7)
        info = {'kind': 'blank', 'filled': int(len(filled)), 'distinct': int(filled.nunique())}
        out[col] = info
        if not len(sample):
            _PROFILED[key] = dict(info)
            continue
        head = str(col).casefold()
        hinted = next((k for k, pat in HEADS if re.search(pat, head)), None)
        if hinted == 'money' and NOT_MONEY.search(head):
            hinted = None  # Total Earned Hours, Credits, Total Visits: counts that happen to share a money word
        counts = sample.value_counts()  # once per column; every test below reads each distinct value once
        if len(counts) > 800:
            counts = counts.iloc[:800]  # IDs and names: 800 different values say as much as 4,000, much faster
        total = counts.sum()
        sh = lambda test: float(sum(c for v, c in counts.items() if test(v)) / total)
        idl = rules.id_label().casefold()
        if sh(lambda x: bool(EMAIL.match(x))) >= 0.6 or hinted == 'email' and sh(lambda x: '@' in x) >= 0.4:
            kind = 'email'
        elif (idl in head or re.search(r'(^|[^a-z])(l ?#|l ?number|student ?(id|number|no))([^a-z]|$)', head)) and sh(is_lnumber) >= 0.3 or sh(is_lnumber) >= 0.8:
            kind = 'id'
        elif hinted == 'phone' and sh(lambda x: is_phone(x) or len(re.sub(r'\D', '', x)) in (7, 10, 11)) >= 0.4 or sh(is_formatted_phone) >= 0.7 or \
                sh(is_phone) >= 0.85 and sh(is_formatted_phone) >= 0.3:  # mostly phone numbers, at least some written as phones
            kind = 'phone'
        elif sh(lambda x: bool(date_style(x))) >= 0.7 or hinted == 'date' and sh(lambda x: bool(date_style(x))) >= 0.4:
            kind = 'date'
        elif hinted == 'zip' and sh(lambda x: bool(ZIP.match(x))) >= 0.6:
            kind = 'zip'
        elif sh(lambda x: x.casefold() in STATE_LOOKUP) >= 0.8 and (hinted == 'state' or sh(lambda x: len(x) <= 2) < 0.95):
            kind = 'state'
        elif sh(lambda x: x.casefold() in BOOL) >= 0.95 and info['distinct'] >= 2 and (hinted != 'number'):
            kind = 'bool' if not sh(lambda x: x in ('0', '1')) >= 0.95 or re.search(r'flag|is |has |active|yes|bool', head) else 'number'
        elif sh(lambda x: bool(PERCENT.match(x))) >= 0.6:
            kind = 'percent'
        elif sh(lambda x: bool(QUARTER.match(x))) >= 0.8:
            kind = 'quarter'
        elif sh(lambda x: bool(MONTH_YEAR.match(x))) >= 0.8:
            kind = 'month'
        elif sh(lambda x: bool(ICD10.match(re.sub(r'\s', '', x)))) >= 0.85 and (hinted == 'medcode' or sh(lambda x: bool(re.match(r'^[A-Za-z]\d\w\.\w', x))) >= 0.2):
            kind = 'medcode'
        elif sh(is_money) >= 0.3 and sh(lambda x: parse_money(x) is not None) >= 0.8 or \
                hinted == 'money' and sh(lambda x: parse_money(x) is not None) >= 0.8 and sh(lambda x: x.strip().isdigit() and len(x.strip()) >= 9) < 0.5:
            kind = 'money'
        elif sh(lambda x: x.isdigit() and (len(x) >= 6 or x.startswith('0') and len(x) > 1)) >= 0.9 or \
                re.search(r'(^|[^a-z])(id|no|num|number|#|acct|account|mrn|npi|ssn|ein|sku|upc|isbn)([^a-z]|$)', head) and sh(str.isdigit) >= 0.9:
            kind = 'identifier'  # account numbers, NPIs, MRNs: digits that are labels, never arithmetic; left exactly as they are
        elif sh(lambda x: bool(NUMBER.match(x.replace(' ', '')) or comma_country and NUMBER_EU.match(x.replace(' ', '')))) >= 0.9:
            kind = 'number'
        elif sh(lambda x: bool(URL.match(x))) >= 0.7:
            kind = 'url'
        elif hinted == 'name' and sh(lambda x: bool(NAME.match(x)) or len(x.split()) == 1 and x.isalpha()) >= 0.6 or \
                sh(lambda x: bool(NAME.match(x)) and (' ' in x or ',' in x) and len(x) <= 60) >= 0.85 and info['distinct'] >= min(0.3 * len(filled), 40):
            kind = 'name'  # "Jane Smith", "SMITH, JANE": two or three words per cell and many different ones
        elif sh(lambda x: bool(CODE.match(re.sub(r'^([A-Za-z]+) (?=\d)', r'\1-', x))) and bool(re.search(r'\d', x))) >= 0.85 and info['distinct'] >= 0.5 * len(filled):
            kind = 'code'
        elif info['distinct'] <= max(30, 0.05 * len(filled)) and len(filled) >= 10:
            kind = 'category'
        else:
            kind = 'text'
        info['kind'] = kind
        _PROFILED[key] = dict(info)
    return out


CODEISH = re.compile(r'(^|[^a-z])(zip|postal|npi|mrn|drg|cpt|icd|hcpcs|naics|sic|code|id|#|no\.?|number|acct|account|ssn|ein|sku|upc|'
                     r'isbn|tracking|phone|fax)([^a-z]|$)', re.I)
LABEL_KINDS = {'identifier', 'code', 'zip', 'medcode', 'email', 'phone', 'name', 'url'}


def label_columns(frame):
    """{column: kind} for columns that label things rather than measure them (IDs, codes, ZIPs, NPIs, names, contacts).
    Averaging them means nothing, so the briefing and Predict never treat them as amounts."""
    sample = frame if len(frame) <= 5000 else frame.sample(5000, random_state=3)
    out = {}
    for c, info in profile(sample).items():
        if info['kind'] in LABEL_KINDS:
            out[c] = info['kind']
        elif info['kind'] in ('number', 'category') and CODEISH.search(str(c)):
            out[c] = 'code'
    return out


# --------------------------------------------------------------------------- fixes per column
def _majority(counter):
    return counter.most_common(1)[0][0] if counter else None


def _strip(series):
    """texts(series).str.strip(), trimming each distinct value once (most columns repeat a few values a lot)."""
    v = texts(series)
    u = pd.unique(v)
    return v.map({x: x.strip() for x in u}) if len(u) < 0.5 * len(v) else v.str.strip()


def _umap(series, fn):
    """series.map(fn), working out each distinct value once (real columns repeat the same values a lot)."""
    seen = {u: fn(u) for u in pd.unique(series)}
    return series.map(seen)


_BULK = (('iso', re.compile(r'^\d{4}-\d{1,2}-\d{1,2}$'), '%Y-%m-%d', '%Y-%m-%d'),
         ('us', re.compile(r'^\d{1,2}/\d{1,2}/\d{4}$'), '%m/%d/%Y', '%d/%m/%Y'),
         ('dash', re.compile(r'^\d{1,2}-\d{1,2}-\d{4}$'), '%m-%d-%Y', '%d-%m-%Y'))


def _bulk_dates(values, dayfirst):
    """{text: Timestamp} for the common date shapes, read in one vectorised pass per shape. Anything the exact
    format can't read (13/05 in a month-first column, two-digit years, words) is left to the one-by-one reader."""
    out = {}
    for _, rx, mdy, dmy in _BULK:
        group = [x for x in values if isinstance(x, str) and rx.match(x)]
        if len(group) < 50:
            continue  # not worth it; the one-by-one reader handles these
        got = pd.to_datetime(pd.Series(group), format=dmy if dayfirst else mdy, errors='coerce')
        out.update((x, d) for x, d in zip(group, got) if not pd.isna(d))
    # words: April 3, 1960 / Apr 3, 1960 / 3 April 1960 / 3 Apr 1960
    for rx, fmts in ((_LONG_WORDS, ('%B %d, %Y', '%b %d, %Y')), (_DMY_WORDS, ('%d %B %Y', '%d %b %Y'))):
        group = [x for x in values if isinstance(x, str) and rx.match(x)]
        for fmt in fmts:
            if len(group) < 50:
                break
            got = pd.to_datetime(pd.Series(group), format=fmt, errors='coerce')
            out.update((x, d) for x, d in zip(group, got) if not pd.isna(d))
            group = [x for x, d in zip(group, got) if pd.isna(d)]
    # 3/4/25: two-digit years, turned into the century the one-by-one reader (dateutil) would choose
    short = [x for x in values if isinstance(x, str) and _SHORT_YEAR.match(x)]
    if len(short) >= 50:
        now = pd.Timestamp.now().year
        def full(x):
            head, yy = x[:-2], int(x[-2:])
            y = yy + now // 100 * 100
            y = y - 100 if y >= now + 50 else y + 100 if y < now - 50 else y
            return f'{head}{y}'
        got = pd.to_datetime(pd.Series([full(x) for x in short]), format='%d/%m/%Y' if dayfirst else '%m/%d/%Y', errors='coerce')
        out.update((x, d) for x, d in zip(short, got) if not pd.isna(d))
    return out


_SHORT_YEAR = re.compile(r'^\d{1,2}/\d{1,2}/\d{2}$')
_LONG_WORDS = re.compile(r'^[A-Za-z]{3,9} \d{1,2}, \d{4}$')
_DMY_WORDS = re.compile(r'^\d{1,2} [A-Za-z]{3,9} \d{4}$')


def fix_values(kind, values, params):
    """Return the fixed version of a Series of text for one column kind (cells that can't be read stay)."""
    v = values.copy()
    if kind == 'placeholders':
        low = v.str.strip().str.casefold()
        return v.where(~low.isin(set(params.get('tokens', PLACEHOLDERS))), '')
    s = _strip(v)
    filled = s.ne('')
    if kind == 'date':
        style = params['style']
        known = _bulk_dates(pd.unique(v), bool(params.get('dayfirst')))
        def conv(x):
            if x and SERIAL.match(x) and 1000 <= float(x) <= 60000 and not 1900 <= float(x) <= 2100:  # an Excel day number (1902 to 2064); 1985 is a year
                d = pd.Timestamp('1899-12-30') + pd.Timedelta(int(float(x)), unit='D')  # unit given: newer NumPy warns on day= counts
            elif not x or not date_style(x):
                return x
            elif x in known:
                d = known[x]
            else:
                d = pd.to_datetime(x, errors='coerce', dayfirst=bool(params.get('dayfirst')) and date_style(x) in ('us', 'dash') or date_style(x) == 'dmy')
            if pd.isna(d):
                return x
            if style == 'iso':
                return d.strftime('%Y-%m-%d')
            if style == 'long':
                return f"{d.strftime('%B')} {d.day}, {d.year}"
            if style == 'dmy':
                return f"{d.day} {d.strftime('%b')} {d.year}"
            if style == 'dmy_num':
                return d.strftime('%d/%m/%Y')
            if style == 'dash':
                return f'{d.month:02d}-{d.day:02d}-{d.year}'
            return f'{d.month}/{d.day}/{d.year}' if params.get('unpadded') else d.strftime('%m/%d/%Y')
        return _umap(s, conv)
    if kind == 'money':
        main = params.get('currency')
        def conv(x):
            p = parse_money(x, params.get('decimal', '.')) if x else None
            if not p or p[1] and main and p[1] != main:
                return x  # another currency: never mixed in silently
            return f'{p[0]:.2f}'
        return _umap(s, conv)
    if kind == 'number':
        comma = params.get('decimal') == ','
        def conv(x):
            if not x:
                return x
            neg = x.startswith('(') and x.endswith(')') or x.startswith('-')
            if comma and NUMBER_EU.match(x.replace(' ', '').strip('()')):
                x = x.replace('.', '').replace(',', '.')
            core = re.sub(r'[^\d.]', '', x)
            if len(core) > 1 and core.startswith('0') and not core.startswith('0.'):
                return x  # a leading zero means it's a code, not a quantity
            if not core or core.count('.') > 1:
                return x
            n = float(core) * (-1 if neg else 1)
            return f'{n:.{len(core.split(".")[1])}f}' if '.' in core else str(int(n))
        ok = (lambda t: NUMBER_EU.match(t) or NUMBER.match(t) and not re.fullmatch(r'-?\d{1,3},\d{3}', t)) if comma else NUMBER.match
        return _umap(s, lambda x: conv(x) if ok(x.replace(' ', '').strip('()')) else x)
    if kind == 'percent':
        def conv(x):
            if not PERCENT.match(x):
                return x
            n = float(x.replace('%', '').strip())
            return (f'{n:.4f}'.rstrip('0').rstrip('.') or '0') + '%'   # 4.50 % -> 4.5%
        return _umap(s, conv)
    if kind == 'quarter':
        first = params.get('quarter_first', True)
        def conv(x):
            m = QUARTER.match(x)
            if not m:
                return x
            q, y = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(3))
            y = y if len(y) == 4 else '20' + y
            return f'Q{q} {y}' if first else f'{y} Q{q}'
        return _umap(s, conv)
    if kind == 'month':
        style = params.get('style', 'Mon-YYYY')
        def conv(x):
            m = MONTH_YEAR.match(x)
            if not m:
                return x
            y, mo = (int(m.group(2)), MONTHS3.index(m.group(1).lower()[:3]) + 1) if m.group(1) else (int(m.group(3)), int(m.group(4)))
            return f'{y}-{mo:02d}' if style == 'YYYY-MM' else f'{MONTHS3[mo - 1].title()}-{y}' if style == 'Mon-YYYY' else f'{MONTHS3[mo - 1].title()} {y}'
        return _umap(s, conv)
    if kind == 'medcode':
        dotted = params.get('dotted', True)
        def conv(x):
            c = re.sub(r'[\s.]', '', x).upper()
            if not ICD10.match(c):
                return x
            return c[:3] + '.' + c[3:] if dotted and len(c) > 3 else c
        return _umap(s, conv)
    if kind == 'bool':
        yes, no = BOOL_STYLES[params['style']]
        return _umap(s, lambda x: (yes if BOOL[x.casefold()] else no) if x.casefold() in BOOL else x)
    if kind == 'category':
        canon = params['canon']
        return _umap(s, lambda x: canon.get(_ckey(x), x) if x else x)
    if kind == 'zip':
        def conv(x):
            m = re.fullmatch(r'(\d{3,5})(?:[-\s]?(\d{4}))?', x)
            if not m:
                return x
            z = m.group(1).zfill(5)
            return f'{z}-{m.group(2)}' if m.group(2) else z
        return _umap(s, conv)
    if kind == 'state':
        full = params['style'] == 'full'
        return _umap(s, lambda x: (STATES[STATE_LOOKUP[x.casefold()]] if full else STATE_LOOKUP[x.casefold()]) if x.casefold() in STATE_LOOKUP else x)
    if kind == 'code':
        upper, sep = params.get('upper', True), params.get('sep')
        def one(x):
            if not x:
                return x
            x = x.upper() if upper and re.search(r'\d', x) else x
            m = CODE_PARTS.match(x) if sep is not None else None
            if m:  # "ORD 1000", "ord-1001", "ORD1002" all written one way
                return m.group(1) + sep + re.sub(r'\s+', '', m.group(3))
            return re.sub(r'\s+', '', x)
        u = pd.unique(s)
        if len(u) < 20000:
            return _umap(s, one)
        # many distinct codes (one per row): the same rules, done column-wide
        x = pd.Series(u, dtype=object)
        if upper:
            x = x.where(~x.str.contains(r'\d', regex=True), x.str.upper())
        squeezed = x.str.replace(r'\s+', '', regex=True)
        if sep is not None:
            parts = x.str.extract(CODE_PARTS.pattern)
            hit = parts[0].notna()
            squeezed = squeezed.where(~hit, parts[0] + sep + parts[2].str.replace(r'\s+', '', regex=True))
        squeezed = squeezed.where(x.ne(''), x)
        return s.map(dict(zip(u, squeezed)))
    if kind == 'url':
        return _umap(s, lambda x: re.sub(r'^(https?://)?([^/]+)', lambda m: (m.group(1) or '').lower() + m.group(2).lower(), x) if URL.match(x) else x)
    return v


def _case_style(x):
    letters = re.sub(r'[^A-Za-z]', '', x)
    if not letters:
        return 'other'
    if letters.isupper() and len(letters) <= 3:
        return 'acronym'  # USA, GR, UG: capitals by nature, not a hint about how the column is written
    if letters.isupper() and len(letters) > 1:
        return 'upper'
    if letters.islower():
        return 'lower'
    if x == x.title() or x[:1].isupper():
        return 'title'
    return 'other'


def _ckey(x):
    return re.sub(r'[\s._\-]+', ' ', x.casefold()).strip()


UNIT_WORDS = [(r'\bmos?\b|\bmths?\b', 'months'), (r'\byrs?\b', 'years'), (r'\bhrs?\b', 'hours'), (r'\bmins?\b', 'minutes'),
              (r'\bwks?\b', 'weeks'), (r'\blbs?\b', 'pounds')]


def _group_key(x):
    k = _ckey(x)
    for pat, word in UNIT_WORDS:  # '60 mo' and '60 months' are the same category
        k = re.sub(pat, word, k)
    return f'syn:{SYNONYM_OF[k]}' if k in SYNONYM_OF else k


def column_fixes(col, info, values):
    """[(kind, params, count, reason)] for one column; counts are cells that would change."""
    out = []
    v = texts(values)
    s = _strip(v)
    low = _umap(s, str.casefold)
    tokens = set(PLACEHOLDERS)
    if info['kind'] == 'category':
        for word in ('none', 'na', 'nil', 'blank', 'missing'):
            if (low == word).mean() >= 0.03:
                tokens.discard(word)  # a real category here: Discount = None, Region = NA (North America)
    n = int(low.isin(tokens).sum())
    if n and n < max(1, 0.9 * len(v)):
        out.append(('placeholders', {'tokens': sorted(tokens)}, n, f'{n} placeholder values such as N/A or null'))
    # s (trimmed) was computed above
    filled = s[s.ne('') & ~low.isin(tokens)]
    vc = filled.value_counts()  # each distinct value is looked at once and counted by how often it appears
    total = int(vc.sum())

    def weigh(test):
        return sum(c for x, c in vc.items() if test(x))
    kind = info['kind']
    params = None
    if kind == 'date':
        styles = Counter()
        for x, c in vc.items():
            st = date_style(x)
            if st:
                styles[st] += c
        style = _majority(styles)
        unpadded = weigh(lambda x: DATE_US.match(x) and re.match(r'^\d/|^\d{1,2}/\d/', x)) > total / 2
        # 03/04/2025: March 4 or 3 April? A 25/03 somewhere means the column is day-first; both kinds means it's mixed
        day_first = month_first = 0
        for x, c in vc.items():
            m = re.match(r'^(\d{1,2})[/\-](\d{1,2})[/\-]\d{2,4}$', x)
            if m:
                day_first += c if int(m.group(1)) > 12 else 0
                month_first += c if int(m.group(2)) > 12 else 0
        if day_first and month_first:
            params = None  # both conventions in one column: no safe way to read 03/04, so it's left alone
            out.append(('review', {}, day_first + month_first, 'dates written both day-first (25/03) and month-first (03/25); '
                                                                  'left as they are because 03/04 could mean either'))
        else:
            from . import rules
            country_dmy = not month_first and not day_first and style in ('us', 'dash') and rules.day_first()
            day_first = day_first or country_dmy  # 03/04 with nothing over 12: read the way your country writes dates
            params = {'style': 'dmy_num' if day_first else style, 'unpadded': unpadded, 'dayfirst': bool(day_first)}
            example = {'iso': '2025-01-31', 'us': '1/31/2025' if unpadded else '01/31/2025', 'long': 'January 31, 2025', 'dash': '01-31-2025',
                       'dmy': '31 Jan 2025', 'dmy_num': '31/01/2025'}[params['style']]
            reason = f'dates written {len(styles)} ways; using the most common ({example})' + (' (day first, as this column writes them)' if day_first else '')
    elif kind == 'money':
        curs = Counter()
        for x, c in filled.value_counts().items():  # each distinct amount read once
            p = parse_money(x)
            if p and p[1]:
                curs[p[1]] += c
        main = _majority(curs)
        params = {'currency': main, 'decimal': decimal_mark()}
        others = sum(c for k, c in curs.items() if k != main)
        reason = ('amounts written with symbols, commas, brackets or different decimals become plain numbers (-1200.50)'
                  + (f'; {others} amounts in another currency are left as they are' if others else ''))
    elif kind == 'number':
        params, reason = {'decimal': decimal_mark()}, 'numbers with commas or spaces become plain numbers'
    elif kind == 'percent':
        params, reason = {}, 'percentages written different ways (4.50 % and 4.5%)'
    elif kind == 'quarter':
        firsts = weigh(lambda x: QUARTER.match(x) and QUARTER.match(x).group(1))
        params = {'quarter_first': firsts >= total / 2}
        reason = f"quarters written different ways; using {'Q1 2025' if params['quarter_first'] else '2025 Q1'}"
    elif kind == 'month':
        styles = Counter()
        for x, c in vc.items():
            if MONTH_YEAR.match(x):
                styles['YYYY-MM' if re.match(r'^\d{4}-', x) else 'Mon-YYYY' if '-' in x else 'Mon YYYY'] += c
        style = _majority(styles) or 'YYYY-MM'
        params, reason = {'style': style}, f"months written different ways; using {dict(zip(['YYYY-MM', 'Mon-YYYY', 'Mon YYYY'], ['2025-01', 'Jan-2025', 'Jan 2025']))[style]}"
    elif kind == 'medcode':
        dotted = weigh(lambda x: '.' in x) >= weigh(lambda x: len(re.sub(r'[\s.]', '', x)) > 3) / 2
        params, reason = {'dotted': dotted}, f"diagnosis codes written with and without the dot; using {'E11.9' if dotted else 'E119'}"
    elif kind == 'bool':
        style_counts = Counter()
        for x, c in vc.items():
            for name, (yes, no) in BOOL_STYLES.items():
                if x in (yes, no):
                    style_counts[name] += c
        style = _majority(style_counts) or 'Yes/No'
        params, reason = {'style': style}, f'yes/no written several ways; using {style}'
    elif kind == 'category':
        groups = {}
        counts = vc
        for x, c in counts.items():
            groups.setdefault(_group_key(x), Counter())[x] += c
        styles = Counter()
        for x, c in counts.items():
            if _case_style(x) not in ('acronym', 'other'):
                styles[_case_style(x)] += c
        style = _majority(styles)
        canon = {}
        for k, cnt in groups.items():
            if k.startswith('syn:'):  # M / male / m: the column's most common way of writing it
                choice = _majority(cnt)
                for x in cnt:
                    if x != choice:
                        canon[_ckey(x)] = choice
                continue
            fitting = [x for x in cnt if _case_style(x) == style]
            choice = max(fitting, key=lambda x: cnt[x]) if fitting else _majority(cnt)
            acronyms = [x for x in cnt if _case_style(x) == 'acronym']
            if acronyms and len(cnt) > 1:
                choice = max(acronyms, key=lambda x: cnt[x])  # tx next to TX: abbreviations are written in capitals
            if style == 'title' and not fitting and _case_style(choice) == 'lower' and re.fullmatch(r"[A-Za-z][A-Za-z '\-]*", choice):
                choice = choice.title()  # "delivered" next to "Shipped", "Pending": write it "Delivered"
            if len(cnt) > 1 or choice not in cnt:
                for x in cnt:  # every spelling in the group, looked up the way fix_values reads it
                    canon[_ckey(x)] = choice
        if canon:
            params, reason = {'canon': canon}, f'{len(canon)} categories spelled more than one way; using the most common spelling'
    elif kind == 'zip':
        params, reason = {}, 'ZIP codes missing their leading zero or written differently'
    elif kind == 'state':
        abbr = weigh(lambda x: x.upper() in STATES and len(x) == 2)
        style = 'abbr' if abbr >= total / 2 else 'full'
        params, reason = {'style': style}, f"states written as names and abbreviations; using {'abbreviations (TX)' if style == 'abbr' else 'full names (Texas)'}"
    elif kind == 'code':
        idx, cnt = pd.Series(vc.index, dtype=object), vc.to_numpy()
        mixed = (idx.str.contains(r'\d', regex=True) & idx.str.contains(r'[A-Za-z]', regex=True)).to_numpy()
        coded = int(cnt[mixed].sum())
        # capitals only where the column already writes its codes in capitals (ord-1 next to ORD-2 -> ORD-1), never
        # for words or names that happen to sit in a code column (Coffee stays Coffee)
        upper = bool(coded) and int(cnt[mixed & idx.eq(idx.str.upper()).to_numpy()].sum()) >= 0.3 * coded
        parts = idx.str.extract(CODE_PARTS.pattern)
        hit = parts[0].notna().to_numpy()
        seps = Counter()
        for sp, c in zip(parts[1][hit], cnt[hit]):
            seps[sp] += int(c)
        sep = None
        if sum(seps.values()) >= 0.8 * total:
            sep = _majority(seps)  # the column's own habit: "MATH 101" stays spaced, "ORD-1" stays dashed
        params, reason = {'upper': upper, 'sep': sep}, 'codes written different ways (case, spaces, dashes)'
    elif kind == 'url':
        params, reason = {}, 'web addresses with capitals in the domain'
    if params is not None:
        cells = s[s.ne('')].value_counts()  # fix each distinct value once; count the cells it stands for
        fixed = fix_values(kind, pd.Series(cells.index, dtype=object), params)
        n = int(cells.values[fixed.ne(pd.Series(cells.index, dtype=object)).values].sum())
        if n:
            out.append((kind, params, n, reason))
    return out


def plan(frame):
    """Every column's kind and the automatic fixes (names, IDs, emails, phones are left to the standard cleanup)."""
    prof = profile(frame)
    fixes = []
    for col, info in prof.items():
        for kind, params, n, reason in column_fixes(col, info, frame[col]):
            fixes.append({'column': col, 'kind': kind, 'params': params, 'count': n, 'label': LABELS.get(kind, 'Needs a look'), 'reason': reason})
    return prof, fixes


def reviews(fixes):
    """Things found that need a person's judgement (nothing is changed for them)."""
    return [f'{f["column"]}: {f["reason"]}' for f in fixes if f['kind'] == 'review']


# --------------------------------------------------------------------------- misplaced values
def move_misplaced(frame, kinds):
    """Move recognised values into the column of their kind (if blank there) or swap two misplaced values.
    kinds: {column: kind} from the profile. Returns (frame, moved count, notes)."""
    out = frame.copy()
    targets = {}
    for col, k in kinds.items():
        if k in ('email', 'phone', 'id', 'date', 'name') and col in out:
            targets.setdefault(k, col)
    if not targets:
        return out, 0, []
    vals = {c: _strip(out[c]) for c in kinds if c in out}
    moved = 0
    notes = Counter()
    strong = ('email', 'id', 'phone', 'date')
    for src, src_kind in kinds.items():
        if src not in out or src_kind in ('text',):
            continue
        sv = vals[src]
        # read each distinct value once, then only visit the cells that hold another kind of value
        seen = kinds_of_values(pd.unique(sv[sv.ne('')]))
        ks = sv.map(seen)
        cand = ks.notna() & ks.ne(src_kind) & ks.isin(list(targets))
        for i in sv.index[cand.to_numpy()]:
            x = sv.at[i]
            k = ks.at[i]
            if k is None or k == src_kind or k not in targets:
                continue
            if k == 'date' and src_kind in ('date',):
                continue
            dest = targets[k]
            if dest == src:
                continue
            dv = vals[dest].at[i]
            if not dv:
                out.at[i, dest], out.at[i, src] = x, ''
                vals[dest].at[i], vals[src].at[i] = x, ''
                moved += 1
                notes[f'{KIND_NAMES[k]} moved from {src} to {dest}'] += 1
            elif kind_of_value(dv) == src_kind and src_kind in strong:  # each sits in the other's column: swap
                out.at[i, dest], out.at[i, src] = x, dv
                vals[dest].at[i], vals[src].at[i] = x, dv
                moved += 2
                notes[f'{KIND_NAMES[k]} and {KIND_NAMES[src_kind]} swapped between {src} and {dest}'] += 1
    # names sitting in an email/phone/ID column move to an empty name column
    if 'name' in targets:
        dest = targets['name']
        for src, src_kind in kinds.items():
            if src not in out or src_kind not in strong or src == dest:
                continue
            sv = vals[src]
            uniq = pd.unique(sv[sv.ne('')])
            kov = kinds_of_values(uniq)
            looks = {u: bool(NAME.match(u)) and kov[u] is None for u in uniq}
            for i in sv.index[sv.map(looks).eq(True).to_numpy()]:
                if not vals[dest].at[i]:
                    out.at[i, dest], out.at[i, src] = sv.at[i], ''
                    vals[dest].at[i], vals[src].at[i] = sv.at[i], ''
                    moved += 1
                    notes[f'names moved from {src} to {dest}'] += 1
    return out, moved, [f'{n} {t}' for t, n in notes.most_common()]


# --------------------------------------------------------------------------- filling from another table
def _norm_key(series, kind):
    from .nextvalue import _key
    if kind in ('id', 'code'):
        return _key(series)
    if kind == 'phone':
        d = texts(series).str.replace(r'\D', '', regex=True).str[-10:]
        return d.where(d.str.len() == 10, '')
    return texts(series).str.strip().str.casefold().str.replace(r'\s+', ' ', regex=True)


def _same(a, b, kind):
    """Two cells say the same thing (phones by their digits, text ignoring case and spaces)."""
    return _norm_key(pd.Series([a]), kind).iloc[0] == _norm_key(pd.Series([b]), kind).iloc[0]


def _styled(value, kind):
    """A value brought in from another table, written the way this table writes that kind."""
    if kind == 'phone':
        out = rules.normalize_phone(value)
        return value if out == 'INVALID PHONE' else out
    if kind == 'email':
        return value.strip().lower()
    return value


def fill_plan(frame, other, other_label):
    """How another table can complete this one: the key to match on, blanks it can fill, columns to add."""
    from .links import suggest
    from .sources import header_key
    prof, oprof = profile(frame), profile(other)
    best, found = None, []
    for s in suggest(frame, other, limit=6):
        lk, rk = s['left'], s['right']
        if prof.get(lk, {}).get('kind') in ('category', 'bool', 'blank') and not s.get('lookup') or s['overlap'] < 0.5:
            continue  # a category only links to a small lookup table keyed by it (hub codes, denial codes)
        kind = prof[lk]['kind'] if prof[lk]['kind'] in ('id', 'code', 'email', 'phone') else 'text'
        lkey, rkey = _norm_key(frame[lk], kind), _norm_key(other[rk], kind)
        rset = set(rkey[rkey.ne('')])
        rate = float(lkey[lkey.ne('')].isin(rset).mean()) if lkey.ne('').any() else 0.0
        if rate >= 0.3:
            found.append({'left': lk, 'right': rk, 'kind': kind, 'rate': rate})
    if not found:
        return None
    strong = ('id', 'code', 'email', 'phone')
    # an ID/email/phone beats a name: names repeat and are spelled many ways
    found.sort(key=lambda f: -(f['rate'] + (0.25 if f['kind'] in strong else 0)))
    best = found[0]
    backups = [f for f in found[1:] if f['left'] != best['left'] and f['kind'] in strong][:2]
    rkey = _norm_key(other[best['right']], best['kind'])
    same = {header_key(c): c for c in frame.columns}
    fill, add = {}, []
    for c in other.columns:
        if c == best['right'] or c in other.attrs.get('workbench_review_columns', []):
            continue
        v = texts(other[c]).str.strip()
        per = pd.DataFrame({'k': rkey, 'v': v})
        per = per[per.k.ne('') & per.v.ne('')]
        if not len(per):
            continue
        stable = float((per.groupby('k').v.nunique() == 1).mean())  # describes the person/item, not one row
        if stable < 0.95:
            continue
        hk = header_key(c)
        if hk in same and same[hk] != best['left']:
            fill[same[hk]] = c
        elif hk not in same:
            add.append(c)
    if not fill and not add:
        return None
    kinds = {c: prof.get(c, {}).get('kind', 'text') for c in fill}
    return {'source': other_label, 'left_key': best['left'], 'right_key': best['right'], 'key_kind': best['kind'],
            'match_rate': best['rate'], 'fill': fill, 'add': add, 'kinds': kinds,
            'backup_keys': [{'left': f['left'], 'right': f['right'], 'kind': f['kind']} for f in backups]}


def fill_from(frame, other, spec):
    """Fill blanks (never overwrite) and add describing columns from another table. Returns (frame, counts)."""
    out = frame.copy()
    keys = [{'left': spec['left_key'], 'right': spec['right_key'], 'kind': spec['key_kind']}] + list(spec.get('backup_keys', []))
    keys = [k for k in keys if k['left'] in out and k['right'] in other]
    counts = {'filled': 0, 'added_cells': 0, 'conflicts': 0, 'columns_added': []}

    def lookup(col):
        """For each row of this table: the other table's value, matched on the first key that works."""
        v = texts(other[col]).str.strip()
        result = pd.Series([None] * len(out), index=out.index, dtype=object)
        for k in keys:
            rkey = _norm_key(other[k['right']], k['kind'])
            per = pd.DataFrame({'k': rkey, 'v': v})
            per = per[per.k.ne('') & per.v.ne('')]
            one = per.groupby('k').v.nunique()
            one = one[one == 1].index  # keys with a single answer; ones that disagree are left blank
            firsts = per.drop_duplicates('k').set_index('k').v
            table = firsts[firsts.index.isin(one)].to_dict()
            lkey = _norm_key(out[k['left']], k['kind'])
            got = lkey.map(table)
            result = result.where(result.notna(), got)
        return result
    for dest, src in spec.get('fill', {}).items():
        if dest not in out or src not in other:
            continue
        kind = spec.get('kinds', {}).get(dest, 'text')
        found = lookup(src).map(lambda x: _styled(x, kind) if isinstance(x, str) else x)
        cur = texts(out[dest]).str.strip()
        can = cur.eq('') & found.notna()
        out.loc[can, dest] = found[can]
        counts['filled'] += int(can.sum())
        both = cur.ne('') & found.notna()
        kk = kind if kind in ('phone', 'email') else 'text'
        counts['conflicts'] += int((_norm_key(cur[both], kk).to_numpy() != _norm_key(found[both].astype(str), kk).to_numpy()).sum())
    for src in spec.get('add', []):
        if src not in other or src in out:
            continue
        out[src] = lookup(src).fillna('')
        counts['added_cells'] += int(out[src].ne('').sum())
        counts['columns_added'].append(src)
    return out, counts


# --------------------------------------------------------------------------- engine step (replayable)
def run(frame, step, references=None):
    """operation 'smart_fix' (column fixes), 'smart_move' (misplaced values) or 'smart_fill' (another table)."""
    op, p = step['operation'], step.get('params', {})
    if op == 'smart_fix':
        out = frame.copy()
        for f in p.get('fixes', []):
            if f['column'] in out:
                out[f['column']] = fix_values(f['kind'], texts(out[f['column']]), f['params']).to_numpy()
        return out
    if op == 'smart_move':
        return move_misplaced(frame, p.get('kinds', {}))[0]
    if op == 'smart_fill':
        other = (references or {}).get(p['source'])
        if other is None:
            raise ValueError(f"Open the table {p['source']} to fill from it.")
        return fill_from(frame, other, p)[0]
    raise ValueError('Unknown smart step: ' + op)
