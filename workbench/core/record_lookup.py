"""Typed multi-field record lookup; candidates remain traceable and conflicts explicit.

Speed: tables are read as plain rows (not pandas' slow row-by-row Series), and the keys in a cell (IDs, emails,
phone digits, name words) are worked out once per distinct text and remembered, since the same names, emails and
phones repeat across thousands of rows and reference files. The answers are the same as before.
"""
from collections import defaultdict
import functools
import re
from . import rules
from .text import normalize,text,name_parts
from .ids import numbers

ROLES={'name':'Full name','email':'Email','id':'LNumber / ID text','phone':'Phone','service':'Service / embedded name','first':'First name','middle':'Middle name','last':'Last name'}
PRIORITY=('id','email','phone','name','parts')
LABELS={'id':'LNumber','email':'Email','phone':'Phone','name':'Full name (case/order ignored)','parts':'First/last name'}
EMAIL=re.compile(r'[A-Z0-9.!#$%&\x27*+/=?^_`{|}~-]+@[A-Z0-9](?:[A-Z0-9.-]*[A-Z0-9])?\.[A-Z]{2,}',re.I)

def usable(value):
    value=normalize(value)
    return '' if value.casefold() in {'','no match','invalid l#','check slate'} else value

# each worked out once per distinct cell text (cleared when the lookup finishes)
@functools.lru_cache(maxsize=None)
def _usable(value):return usable(value)
@functools.lru_cache(maxsize=8)
def _patterns(patterns):return tuple(re.compile(p,re.I) for p in patterns)
@functools.lru_cache(maxsize=None)
def _ids(value):
    # numbers(value), with its patterns compiled once instead of looked up on every call
    found=[]
    for pattern in _patterns(tuple(rules.id_patterns())):
        found.extend((m.start(),rules.format_id(m.group(1))) for m in pattern.finditer(value))
    return tuple(dict.fromkeys(number for _,number in sorted(found)))
@functools.lru_cache(maxsize=None)
def _emails(value):return tuple(x.casefold() for x in EMAIL.findall(value))
@functools.lru_cache(maxsize=None)
def _phone(value):
    value=re.split(r'\s*(?:ext\.?|extension|x)\s*',value,flags=re.I)[0];digits=re.sub(r'\D','',value)
    return rules.phone_digits(digits)
@functools.lru_cache(maxsize=None)
def _name(value):
    words=re.findall(r"[^\W_]+(?:['’-][^\W_]+)*",value.casefold(),re.UNICODE)
    if len(words)<2:return None,None
    given,family=name_parts(value)
    return tuple(sorted(words)),((given,family) if given and family else None)
@functools.lru_cache(maxsize=None)
def _scanned(value):
    return tuple(x.casefold() for x in EMAIL.findall(value)),tuple(rules.format_id(m) for m in re.findall(rules.prefixed_pattern(),value,re.I))
def _forget():
    for f in (_usable,_ids,_emails,_phone,_name,_scanned):f.cache_clear()

def row_keys(row,mapping,options,scan_columns=()):
    keys={role:set() for role in PRIORITY};names=[]
    def cells(role):return [v for v in (_usable(text(row[c])) for c in mapping.get(role,[])) if v]
    for value in cells('id'):keys['id'].update(_ids(value))
    for value in cells('email'):keys['email'].update(_emails(value))
    for value in cells('phone'):
        digits=_phone(value)
        if digits:keys['phone'].add(digits)
    names.extend(cells('name'))
    first=cells('first');last=cells('last');middle=cells('middle')
    if first and last:
        for given in first:
            for family in last:names.append(' '.join([given,*middle,family]))
    if not names and options.get('service_fallback',True):
        for value in cells('service'):
            if ' - ' in value:names.append(value.split(' - ',1)[1].strip())
    for value in names:
        words,parts=_name(value)
        if words:
            keys['name'].add(words)
            if parts:keys['parts'].add(parts)
    if options.get('scan_all',False):
        for column in scan_columns:
            emails,ids=_scanned(_usable(text(row[column])));keys['email'].update(emails);keys['id'].update(ids)
    if not options.get('first_last',True):keys['parts'].clear()
    return keys

def validate_mapping(mapping,columns,label,allow_scan=False):
    if not isinstance(mapping,dict):raise ValueError(label+': map available identity fields.')
    for role,fields in mapping.items():
        if role not in ROLES or not isinstance(fields,list) or any(c not in columns for c in fields):raise ValueError(label+': a mapped identity column is missing.')
    if not any(mapping.values()) and not allow_scan:raise ValueError(label+': map at least one name, email, LNumber, phone or Service field.')

def _rows(frame,columns):
    """The table's rows as plain dicts of just these columns (much faster than iterrows)."""
    columns=[c for c in dict.fromkeys(columns) if c in frame.columns]
    sub=frame.loc[:,columns]
    sub.columns=range(len(columns))   # duplicate or odd column names can't confuse the dicts
    position={c:i for i,c in enumerate(columns)}
    return position,sub.itertuples(index=False,name=None)

class _Row:
    __slots__=('values','position')
    def __init__(self,values,position):self.values=values;self.position=position
    def __getitem__(self,column):return self.values[self.position[column]]

def lookup_records(work,references,params):
    try:return _lookup_records(work,references,params)
    finally:_forget()

# The reference side (every person in the other workbooks, indexed by ID, email, phone and name) is the slow
# part, and it is the same for every preview while you set the tool up, and for Apply. It is kept, keyed by what it
# was built from: the reference rows themselves (a fingerprint of the columns used), the mapping, the options and
# the ID/phone settings. Any change to any of those builds it again. At most a few are kept.
_INDEXES={}
_KEEP=3

def _fingerprint(frame,columns):
    import hashlib
    import pandas as pd
    h=hashlib.blake2b(digest_size=16)
    h.update(repr((len(frame),list(columns))).encode())
    if len(columns):h.update(pd.util.hash_pandas_object(frame.loc[:,list(columns)].astype(str),index=False).to_numpy().tobytes())
    return h.hexdigest()

def _reference_index(references,params):
    import json
    scan=params.get('scan_all',False)
    key=[json.dumps({'first_last':params.get('first_last',True),'service_fallback':params.get('service_fallback',True),'scan_all':scan},sort_keys=True),
         repr(rules.id_patterns()),repr(rules._phone())]
    for ref in references:
        frame=ref['frame'];refmap=ref.get('record_mapping',{});validate_mapping(refmap,frame.columns,ref['label'],scan)
        if len(ref.get('values',[]))!=1 or ref['values'][0] not in frame:raise ValueError(ref['label']+': choose one column to return.')
        wanted=list(dict.fromkeys([c for cols in refmap.values() for c in cols]+[ref['values'][0]]+(list(frame.columns) if scan else [])))
        key.append(json.dumps([ref['label'],ref['values'][0],refmap],sort_keys=True)+_fingerprint(frame,wanted))
    key=tuple(key)
    if key in _INDEXES:
        _INDEXES[key]=_INDEXES.pop(key)   # most recently used last
        return _INDEXES[key]
    records=[];index={role:defaultdict(set) for role in PRIORITY}
    for ref in references:
        frame=ref['frame'];refmap=ref.get('record_mapping',{})
        wanted=[c for cols in refmap.values() for c in cols]+[ref['values'][0]]+(list(frame.columns) if scan else [])
        where,rows=_rows(frame,wanted)
        for position,values in enumerate(rows):
            row=_Row(values,where)
            keys=row_keys(row,refmap,params,frame.columns);i=len(records);returned=text(row[ref['values'][0]])
            if ref['values'][0] in refmap.get('id',[]):
                valid=numbers(returned);returned=valid[0] if len(valid)==1 else ''
            # only what the matching reads later: its IDs and emails, the value, and where it came from
            records.append((frozenset(keys['id']),frozenset(keys['email']),returned,ref['label'],position+2))
            for role,tokens in keys.items():
                for token in tokens:index[role][token].add(i)
    built=(records,{role:dict(tokens) for role,tokens in index.items()})
    _INDEXES[key]=built
    while len(_INDEXES)>_KEEP:_INDEXES.pop(next(iter(_INDEXES)))
    return built

def _lookup_records(work,references,params):
    mapping=params.get('record_mapping',{});validate_mapping(mapping,work.columns,'Working table',params.get('scan_all',False))
    if not references:raise ValueError('Add at least one reference file and choose its return column.')
    records,index=_reference_index(references,params)
    values=[];notes=[]
    wanted=[c for cols in mapping.values() for c in cols]+(list(work.columns) if params.get('scan_all',False) else [])
    where,rows=_rows(work,wanted or list(work.columns[:1]))
    for values_ in rows:
        row=_Row(values_,where)
        if params.get('cancelled_delete',False) and any(re.search(r'cancel(?:l)?ed',text(row[c]),re.I) for c in mapping.get('service',[])):
            values.append('DELETE');notes.append('Cancelled Service rule');continue
        keys=row_keys(row,mapping,params,work.columns);hits={role:set().union(*(index[role].get(token,set()) for token in tokens)) if tokens else set() for role,tokens in keys.items()};method=next((role for role in PRIORITY if hits[role]),None)
        if method is None:values.append('No match');notes.append('No matching mapped identity information');continue
        # Strong evidence must not point to different people. Names are fallbacks.
        candidates=set().union(*(hits[role] for role in ('id','email','phone'))) if method in {'id','email','phone'} else hits[method]
        matched=[records[i] for i in sorted(candidates)];identifiers=set().union(*(record[0] for record in matched));returned={}
        for record in matched:
            value=record[2];key=normalize(value).casefold()
            if key and key!='no match':returned.setdefault(key,value)
        sources=' | '.join(record[3]+' row '+str(record[4]) for record in matched);reason=LABELS[method]+'; sources: '+sources
        # A duplicate name that resolves to different IDs is ambiguous even when the return field agrees.
        emails=set().union(*(record[1] for record in matched))
        if len(identifiers)>1 or not identifiers and len(emails)>1 or len(returned)>1:
            values.append('No match');notes.append('CHECK AMBIGUOUS: conflicting records or returned values; '+reason+'; candidates: '+' | '.join(returned.values()));continue
        if not returned:values.append('No match');notes.append('Matched record has no returned value; '+reason);continue
        values.append(next(iter(returned.values())));notes.append('Matched by '+reason)
    return values,notes
