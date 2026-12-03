"""Editable data rules and app settings: one place for formats that used to be hard-coded.

Defaults reproduce the 6.x behaviour exactly (L + eight digits, US ten-digit phones).
Settings live in the user's profile, never inside the project folder.
"""
from copy import deepcopy
from pathlib import Path
import json
import os
import re
import tempfile
import threading

APP_DIR = Path(os.environ.get('APPDATA', Path.home() / '.config')) / 'JaredKing' / 'DataWorkbench'
SETTINGS_PATH = APP_DIR / 'studio_settings.json'

DEFAULTS = {
    'id': {
        'label': 'LNumber',      # what the ID is called everywhere in the studio
        'prefix': 'L',           # letter(s) written before the digits
        'digits': 8,             # exact number of digits
        'accept_bare_digits': True,  # treat a standalone run of digits as an ID
        'letter_o_is_zero': True,    # "L1234O678" -> L12340678 when normalizing
    },
    'phone': {
        'digits': 10,
        'country_code': '1',     # stripped when a number has digits + 1 leading digits
        'format': '(AAA) BBB-CCCC',  # A/B/C = area / exchange / line digits in order
        'extension': ' ext. ',
    },
    'dates': {'display': 'mm/dd/yyyy', 'dayfirst': False},
    'region': {'country': 'US'},  # how numbers (1,234.50 or 1.234,50) and dates (03/04 = March 4 or 3 April) are read
    'studio': {
        'theme': 'auto',         # auto | light | dark
        'motion': True,          # the background colours drift slowly; off = a still background
        'workspace': '',         # folder shown in the Files panel
        'recent': [],            # recently opened files
        'favorites': [],         # tool ids pinned to the top
        'preview_rows': 200,
        'live_preview': True,
        'cleanup': {},           # which standard-cleanup fixes are ticked by default
    },
}

# country: (name, decimal mark, day written first in 03/04/2025)
COUNTRIES = {
    'US': ('United States', '.', False), 'CA': ('Canada', '.', False), 'PH': ('Philippines', '.', False),
    'GB': ('United Kingdom', '.', True), 'IE': ('Ireland', '.', True), 'AU': ('Australia', '.', True), 'NZ': ('New Zealand', '.', True),
    'IN': ('India', '.', True), 'ZA': ('South Africa', '.', True), 'MX': ('Mexico', '.', True), 'CH': ('Switzerland', '.', True),
    'JP': ('Japan', '.', False), 'CN': ('China', '.', False), 'KR': ('South Korea', '.', False),
    'DE': ('Germany', ',', True), 'FR': ('France', ',', True), 'ES': ('Spain', ',', True), 'IT': ('Italy', ',', True),
    'NL': ('Netherlands', ',', True), 'BE': ('Belgium', ',', True), 'AT': ('Austria', ',', True), 'PT': ('Portugal', ',', True),
    'BR': ('Brazil', ',', True), 'AR': ('Argentina', ',', True), 'CO': ('Colombia', ',', True), 'CL': ('Chile', ',', True),
    'SE': ('Sweden', ',', True), 'NO': ('Norway', ',', True), 'DK': ('Denmark', ',', True), 'FI': ('Finland', ',', True),
    'PL': ('Poland', ',', True), 'TR': ('Turkey', ',', True),
}


def country():
    s = _cache if _cache is not None else load()  # read often (per column), so no copy
    return (s.get('region') or {}).get('country', 'US')


def decimal_comma():
    """True where 1.234,50 is how numbers are written (most of Europe and South America)."""
    return COUNTRIES.get(country(), COUNTRIES['US'])[1] == ','


def day_first():
    """True where 03/04/2025 means 3 April."""
    return COUNTRIES.get(country(), COUNTRIES['US'])[2]


_lock = threading.Lock()
_cache = None


def _merge(base, extra):
    out = deepcopy(base)
    for key, value in (extra or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict) and out[key]:
            out[key] = _merge(out[key], value)
        elif key in out:
            out[key] = value
    return out


def validate(settings):
    s = _merge(DEFAULTS, settings)
    ident = s['id']
    if not re.fullmatch(r'[A-Za-z]{0,4}', str(ident['prefix'])):
        raise ValueError('ID prefix: use up to four letters (or leave blank).')
    if not isinstance(ident['digits'], int) or not 3 <= ident['digits'] <= 20:
        raise ValueError('ID digits: choose a whole number from 3 to 20.')
    if not str(ident['label']).strip() or len(str(ident['label'])) > 30:
        raise ValueError('ID name: use 1-30 characters.')
    phone = s['phone']
    if not isinstance(phone['digits'], int) or not 7 <= phone['digits'] <= 15:
        raise ValueError('Phone digits: choose a whole number from 7 to 15.')
    if not re.fullmatch(r'[0-9]{0,3}', str(phone['country_code'])):
        raise ValueError('Country code: up to three digits.')
    slots = sum(ch in 'ABC' for ch in phone['format'])
    if phone['format'] and slots != phone['digits']:
        raise ValueError(f"Phone format needs exactly {phone['digits']} A/B/C digit slots (it has {slots}).")
    if s['region']['country'] not in COUNTRIES:
        raise ValueError('Choose a country from the list.')
    s['dates']['dayfirst'] = COUNTRIES[s['region']['country']][2]  # the country decides how 03/04 is read
    s['studio']['motion'] = bool(s['studio'].get('motion', True))
    if s['studio']['theme'] not in ('auto', 'light', 'dark'):
        raise ValueError('Theme must be auto, light or dark.')
    s['studio']['recent'] = [str(p) for p in s['studio']['recent']][:12]
    s['studio']['favorites'] = [str(p) for p in s['studio']['favorites']][:40]
    return s


def load(path=None):
    global _cache
    path = Path(path or SETTINGS_PATH)
    with _lock:
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            data = {}
        try:
            _cache = validate(data)
        except ValueError:
            _cache = deepcopy(DEFAULTS)
        return deepcopy(_cache)


def save(settings, path=None):
    global _cache
    path = Path(path or SETTINGS_PATH)
    clean = validate(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix='.json')
    os.close(fd)
    try:
        Path(tmp).write_text(json.dumps(clean, indent=2, ensure_ascii=False), encoding='utf-8')
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)
    with _lock:
        _cache = clean
    return deepcopy(clean)


def current():
    return deepcopy(_cache) if _cache is not None else load()


def use(settings):
    """Apply settings in memory only (tests, previews)."""
    global _cache
    with _lock:
        _cache = validate(settings)


# ---------------------------------------------------------------- ID rules
def _id():
    return (_cache or load())['id']


def id_label():
    return _id()['label']


def id_patterns():
    """Regexes whose group(1) is the digit run: prefixed first, then bare digits."""
    r = _id()
    n = r['digits']
    prefix = re.escape(r['prefix'])
    found = []
    if r['prefix']:
        found.append(rf'(?<![A-Za-z0-9]){prefix}[\s:#-]*([0-9]{{{n}}})(?![A-Za-z0-9])')
    if r['accept_bare_digits'] or not r['prefix']:
        found.append(rf'(?<![A-Za-z0-9])([0-9]{{{n}}})(?![A-Za-z0-9])')
    return found


def prefixed_pattern():
    """Only explicitly prefixed IDs (used when scanning free text)."""
    r = _id()
    if not r['prefix']:
        return rf'(?<!\w)([0-9]{{{r["digits"]}}})(?!\w)'
    return rf'(?<!\w){re.escape(r["prefix"])}[\s:#-]*([0-9]{{{r["digits"]}}})(?!\w)'


def looks_like_id(value):
    """An ID written with its prefix (any case/spacing), e.g. 'l 12345678'."""
    r = _id()
    if not r['prefix']:
        return False
    return bool(re.fullmatch(re.escape(r['prefix']) + rf'[\s:#-]*[0-9]{{{r["digits"]}}}', str(value).strip(), re.I))


def format_id(digits):
    return _id()['prefix'].upper() + digits


def valid_id(value):
    r = _id()
    return bool(re.fullmatch(re.escape(r['prefix'].upper()) + rf'[0-9]{{{r["digits"]}}}', str(value)))


def invalid_id_text():
    return 'INVALID ' + (_id()['prefix'].upper() + '#' if _id()['prefix'] else 'ID')


_DIGITISH = re.compile(r'[0-9O]')


def normalize_id(value):
    """Standalone ID normalizer; identical to engine.lnumber with the default rules."""
    r = _id()
    s = re.sub(r'\s+', '', str(value)).upper()
    if s and not _DIGITISH.search(s):
        return invalid_id_text()  # no digit (or letter O read as zero) at all: can't be an ID; most text, quickly
    if r['letter_o_is_zero']:
        head = r['prefix'].upper()
        body = s[len(head):] if head and s.startswith(head) else s
        s = (head if head and s.startswith(head) else '') + body.replace('O', '0')
    if not s:
        return ''
    prefix = r['prefix'].upper()
    if prefix and s.startswith(prefix):
        s = s[len(prefix):]
    return prefix + s if re.fullmatch(rf'[0-9]{{{r["digits"]}}}', s) else invalid_id_text()


def extract_digits(value):
    """Old 'Identity' extractor: digits after the last colon, first N used."""
    r = _id()
    original = str(value).strip()
    if not original:
        return '', 'Blank'
    answer = original.rsplit(':', 1)[-1]
    digits = ''.join(c for c in answer if c in '0123456789')
    n = r['digits']
    if len(digits) < n:
        return invalid_id_text(), f'Fewer than {n} digits'
    return format_id(digits[:n]), (f'Extra digits: first {n} used' if len(digits) > n else f'{n} digits extracted')


# ------------------------------------------------------------- phone rules
def _phone():
    return (_cache or load())['phone']


def phone_digits(value):
    """Return the national digits of a phone number, or '' when invalid."""
    r = _phone()
    digits = re.sub(r'\D', '', str(value))
    cc = r['country_code']
    if cc and len(digits) == r['digits'] + len(cc) and digits.startswith(cc):
        digits = digits[len(cc):]
    return digits if len(digits) == r['digits'] else ''


def format_phone_digits(digits, extension=''):
    r = _phone()
    if not r['format']:
        out = digits
    else:
        it = iter(digits)
        out = ''.join(next(it) if ch in 'ABC' else ch for ch in r['format'])
    return out + (r['extension'] + extension if extension else '')


def normalize_phone(value):
    """Identical to engine.phone with the default rules."""
    s = str(value).strip()
    if not s:
        return ''
    m = re.fullmatch(r'(.+?)(?:\s*(?:ext\.?|x|#)\s*([0-9]+))?', s, re.I)
    digits = phone_digits(m[1]) if m else ''
    if not digits:
        return 'INVALID PHONE'
    return format_phone_digits(digits, m[2] if m and m[2] else '')



# ------------------------------------------------------------- remembered answers
# Cleaning asks about the same values many times (what is this column? fix it, move it, match on it). The answers
# only change when the settings change, so they are remembered per settings object.
def _remember(fn):
    import functools
    memo = {}
    owner = [None]  # the settings the answers belong to (held, so a new settings object always starts afresh)

    @functools.wraps(fn)
    def wrapper(value):
        if owner[0] is not _cache or len(memo) > 200000:
            memo.clear()
            owner[0] = _cache
        key = value if isinstance(value, str) else str(value)
        try:
            return memo[key]
        except KeyError:
            out = memo[key] = fn(value)
            return out
    wrapper.uncached = fn
    return wrapper


normalize_id = _remember(normalize_id)
looks_like_id = _remember(looks_like_id)
phone_digits = _remember(phone_digits)
normalize_phone = _remember(normalize_phone)
