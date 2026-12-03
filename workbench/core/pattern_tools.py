"""Local explainable pattern review and conservative copy/fill cleanup rules."""
from collections import Counter,defaultdict
import re
from . import rules
from .text import text,normalize
from .ids import numbers,diagnostic

KINDS=['Email','Phone','LNumber','Possible name']
EMAIL=re.compile(r'[A-Z0-9.!#$%&\x27*+/=?^_`{|}~-]+@[A-Z0-9](?:[A-Z0-9.-]*[A-Z0-9])?\.[A-Z]{2,}',re.I)
NAME=re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*(?:\s+[^\W\d_]+(?:['’-][^\W\d_]+)*){1,4}",re.UNICODE)

def recognized(value):
    value=normalize(value);found={kind:[] for kind in KINDS}
    if not value or value.casefold()=='no match':return found
    found['Email']=list(dict.fromkeys(v.casefold() for v in EMAIL.findall(value)))
    found['LNumber']=list(dict.fromkeys(rules.format_id(v) for v in re.findall(rules.prefixed_pattern(),value,re.I)))
    phone=re.fullmatch(r'\+?[\d\s().-]+(?:\s*(?:ext\.?|x)\s*\d+)?',value,re.I)
    if phone:
        pieces=re.split(r'\s*(?:ext\.?|x)\s*',value,flags=re.I);digits=rules.phone_digits(pieces[0])
        if digits:found['Phone']=[rules.format_phone_digits(digits,pieces[1].strip() if len(pieces)>1 else '')]
    if NAME.fullmatch(value) and not any(found[k] for k in ['Email','Phone','LNumber']):found['Possible name']=[value]
    return found

def kind_of(value):
    value=normalize(value)
    if not value or value.casefold()=='no match':return 'Blank'
    found=recognized(value);types=[kind for kind,values in found.items() if values]
    if len(types)>1:return 'Mixed recognizable values'
    if types:return types[0]
    if re.fullmatch(r'\d{%d}'%rules.current()['id']['digits'],value):return '%d-digit ID candidate (review)'%rules.current()['id']['digits']
    return 'Other text / number'

def profile(frame,columns):
    groups=[];expected={}
    for column in columns:
        if column not in frame:raise ValueError('A selected column is missing: '+column)
        counts=Counter(kind_of(value) for value in frame[column]);nonblank=len(frame)-counts['Blank'];dominant=max(((count,kind) for kind,count in counts.items() if kind!='Blank'),default=(0,'Blank'))
        expected[column]=dominant[1] if nonblank and dominant[0]/nonblank>=.6 else 'Mixed'
        patterns=defaultdict(list)
        for row,value in frame[column].items():
            kind=kind_of(value);signature=re.sub(r'[A-Za-z]','A',re.sub(r'\d','9',text(value)))[:70]
            patterns[(kind,signature)].append((row,text(value)))
        for (kind,signature),rows in patterns.items():groups.append({'column':column,'kind':kind,'count':len(rows),'pattern':signature,'example':rows[0][1][:140],'row':int(rows[0][0])+2,'expected':expected[column]})
    return groups,expected

def profile_result(frame,columns):
    out=frame.copy(deep=True);groups,expected=profile(frame,columns);out.attrs['workbench_pattern_profile']=groups
    for column in columns:
        notes=[]
        for value in frame[column]:
            kind=kind_of(value);dominant=expected[column];notes.append(('CHECK PATTERN: ' if kind not in {'Blank',dominant} and dominant!='Mixed' else 'Pattern: ')+kind+'; dominant: '+dominant)
        diagnostic(out,column+' • Pattern review',notes)
    return out

def route_values(frame,columns,params):
    destinations=params.get('route_destinations',{});mode=params.get('routing_mode','Separate output columns')
    if not destinations:raise ValueError('Choose at least one destination in Cleanup destinations.')
    if mode not in {'Separate output columns','Fill blank destinations'}:raise ValueError('Choose Separate output columns or Fill blank destinations.')
    if any(kind not in KINDS for kind in destinations):raise ValueError('Unsupported detected value type.')
    if any(not isinstance(v,str) or not v.strip() for v in destinations.values()) or len(set(destinations.values()))!=len(destinations):raise ValueError('Choose distinct nonblank destination names.')
    out=frame.copy(deep=True)
    for kind,dest in destinations.items():
        if dest in frame.attrs.get('workbench_review_columns',[]):raise ValueError('Choose data columns, not a report field.')
        if mode=='Separate output columns' and dest in frame:raise ValueError('Destination '+dest+' already exists. Choose a new name or explicitly use Fill blank destinations.')
        if dest not in out:out[dest]='No match' if mode=='Separate output columns' else ''
        notes=[]
        for row in frame.index:
            existing=text(out.at[row,dest]);blank=not existing.strip() or params.get('no_match_blank',True) and existing.strip().casefold()=='no match'
            if mode=='Fill blank destinations' and not blank:notes.append('Existing populated destination retained');continue
            found={}
            for column in columns:
                for value in recognized(frame.at[row,column])[kind]:found.setdefault(value.casefold(),value)
            if len(found)>1:notes.append('CHECK CONFLICT: multiple '+kind+' candidates; destination retained');continue
            if not found:notes.append('No recognized '+kind+' value');continue
            out.at[row,dest]=next(iter(found.values()));notes.append(('POSSIBLE NAME (explicitly enabled): ' if kind=='Possible name' else 'Copied '+kind+': ')+', '.join(columns))
        diagnostic(out,dest+' • Cleanup review',notes);out.attrs['workbench_numeric_columns']=[c for c in out.attrs.get('workbench_numeric_columns',[]) if c!=dest]
    return out
