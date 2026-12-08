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
            words=frozenset(w for tokens in keys['name'] for w in tokens)
            records.append((frozenset(keys['id']),frozenset(keys['email']),returned,ref['label'],position+2,words,ref['values'][0] in refmap.get('id',[])))
            for role,tokens in keys.items():
                for token in tokens:index[role][token].add(i)
    built=(records,{role:dict(tokens) for role,tokens in index.items()})
    _INDEXES[key]=built
    while len(_INDEXES)>_KEEP:_INDEXES.pop(next(iter(_INDEXES)))
    return built

CONFLICT_RULES=('Flag for review','Use the typed ID','Use the best name match')

def _name_score(row_words,record):
    """How many name words the row and a list record share (0 when either has no name)."""
    return len(row_words&record[5]) if row_words and record[5] else 0

def _people(matched,hits_by_record,row_words):
    """The matched records grouped into people: records sharing an ID (or, with no ID, the same returned value)
    are one person. Each person: its returned value, how it was found (id/email/phone/name) and its best name score."""
    people={}
    for i,record in matched:
        key=('id',record[0]) if record[0] else ('value',normalize(record[2]).casefold())
        person=people.setdefault(key,{'value':record[2],'via':set(),'score':0,'records':[]})
        if not normalize(person['value']) and normalize(record[2]):person['value']=record[2]
        person['via'].update(hits_by_record.get(i,()));person['score']=max(person['score'],_name_score(row_words,record));person['records'].append(record)
    return list(people.values())

def _via_words(via):
    words={'id':'the typed '+rules.id_label(),'email':'the email','phone':'the phone','name':'the name','parts':'the name'}
    return ' and '.join(dict.fromkeys(words[v] for v in PRIORITY if v in via))

def _lookup_records(work,references,params):
    mapping=params.get('record_mapping',{});validate_mapping(mapping,work.columns,'Working table',params.get('scan_all',False))
    if not references:raise ValueError('Add at least one reference file and choose its return column.')
    records,index=_reference_index(references,params)
    rule=params.get('conflict_rule',CONFLICT_RULES[0])
    if rule not in CONFLICT_RULES:rule=CONFLICT_RULES[0]
    keep_unlisted=params.get('keep_unlisted_ids',True)
    returns_id=bool(records) and all(record[6] for record in records)
    values=[];notes=[]
    wanted=[c for cols in mapping.values() for c in cols]+(list(work.columns) if params.get('scan_all',False) else [])
    where,rows=_rows(work,wanted or list(work.columns[:1]))
    for values_ in rows:
        row=_Row(values_,where)
        if params.get('cancelled_delete',False) and any(re.search(r'cancel(?:l)?ed',text(row[c]),re.I) for c in mapping.get('service',[])):
            values.append('DELETE');notes.append('Cancelled Service rule');continue
        keys=row_keys(row,mapping,params,work.columns);hits={role:set().union(*(index[role].get(token,set()) for token in tokens)) if tokens else set() for role,tokens in keys.items()};method=next((role for role in PRIORITY if hits[role]),None)
        row_words=set(w for tokens in keys['name'] for w in tokens)
        typed=sorted(keys['id']);unlisted=[t for t in typed if not index['id'].get(t)]
        if method is None:
            if keep_unlisted and returns_id and len(unlisted)==1:
                values.append(unlisted[0]);notes.append(f'CHECK LIST: {unlisted[0]} is not on the list; kept as typed');continue
            values.append('No match');notes.append('No matching mapped identity information');continue
        # Strong evidence must not point to different people. Names are fallbacks.
        strong=method in {'id','email','phone'}
        candidates=set().union(*(hits[role] for role in ('id','email','phone'))) if strong else hits[method]
        hits_by_record={}
        for role in PRIORITY:
            for i in hits[role]:hits_by_record.setdefault(i,set()).add(role)
        matched=[(i,records[i]) for i in sorted(candidates)];people=_people(matched,hits_by_record,row_words)
        sources=' | '.join(record[3]+' row '+str(record[4]) for _,record in matched);reason=LABELS[method]+'; sources: '+sources
        chosen=None;how=''
        usable_people=[person for person in people if normalize(person['value']) and normalize(person['value']).casefold()!='no match']
        if len(people)==1:chosen=people[0]
        elif len(usable_people)==1 and not any(person['records'][0][0] for person in people if person is not usable_people[0]):
            # the other matches are list rows with no ID and nothing to return (a blank or broken row): not a rival
            chosen=usable_people[0]
        elif not strong and len(usable_people)>1:
            best=max(person['score'] for person in usable_people);top=[person for person in usable_people if person['score']==best]
            if best>0 and len(top)==1:chosen=top[0];how='CHECK NAME: several people on the list share this name; chose the one whose full name matches best'
        elif strong and len(usable_people)>1:
            by_id=[person for person in usable_people if 'id' in person['via']]
            others=[person for person in usable_people if person not in by_id]
            best=max(person['score'] for person in usable_people)
            top=[person for person in usable_people if person['score']==best]
            def story():
                return '; '.join(f"{_via_words(person['via'])} point{'s' if len(person['via'])==1 else ''} to {person['value']}"+(' (the name matches)' if person['score'] else '') for person in usable_people)
            if len(by_id)==1 and by_id[0]['score']>0 and by_id[0]['score']>max((p['score'] for p in others),default=0):
                chosen=by_id[0];how='the name agrees with the typed ID; '+story()
            elif rule=='Use the typed ID' and len(by_id)==1:
                chosen=by_id[0];how='CHECK CONFLICT: kept the typed ID; '+story()
            elif rule=='Use the best name match' and best>0 and len(top)==1:
                chosen=top[0];how='CHECK CONFLICT: used the best name match; '+story()
            else:
                values.append('No match');notes.append('CHECK CONFLICT: '+story()+'; '+reason);continue
        if chosen is None:
            returned={normalize(p['value']).casefold():p['value'] for p in usable_people}
            values.append('No match');notes.append('CHECK AMBIGUOUS: conflicting records or returned values; '+reason+'; candidates: '+' | '.join(returned.values()));continue
        value=chosen['value']
        if not normalize(value) or normalize(value).casefold()=='no match':values.append('No match');notes.append('Matched record has no returned value; '+reason);continue
        # A duplicate name that resolves to different IDs is ambiguous even when the return field agrees.
        ids=set().union(*(record[0] for record in chosen['records']))
        emails=set().union(*(record[1] for record in chosen['records']))
        if len(ids)>1 or not ids and len(emails)>1:
            values.append('No match');notes.append('CHECK AMBIGUOUS: conflicting records or returned values; '+reason+'; candidates: '+value);continue
        note=('Matched by '+reason) if not how else (how+'; '+reason if how.startswith('CHECK') else 'Matched by '+LABELS[method]+'; '+how+'; sources: '+sources)
        if strong and row_words and chosen['score']==0 and any(record[5] for record in chosen['records']):
            note='CHECK NAME: the name on this row does not match the list; '+note
        if unlisted and returns_id and value not in unlisted:
            note+=f"; the typed {', '.join(unlisted)} is not on the list"
        values.append(value);notes.append(note)
    return values,notes
