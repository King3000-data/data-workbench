"""Explicit same-row combination and conditional updates of the working copy."""
from collections import defaultdict
import re
from .text import text
from .ids import numbers,join_key,diagnostic

METHODS=['Join values','First nonblank','Last nonblank','Specific column','Fixed value']
WRITE_MODES=['Fill blanks only','Fill blanks and No match','Replace with nonblank result','Replace even with blank result']
NO_MATCH_WORDS={'no match','#n/a','not found'}
CONDITIONS=['Always','Is blank','Is not blank','Equals','Does not equal','Contains','Does not contain','Matches pattern','Greater than','Less than']


def combine_columns(work,columns,p,references=()):
    target=text(p.get('output')).strip()
    hidden=set(work.attrs.get('workbench_review_columns',[]))
    if not target or target in hidden:raise ValueError('Choose a data target column or enter a new column name.')
    if p.get('target_exists') and target not in work:raise ValueError('The target column is missing: '+target)
    mode=p.get('write_mode','Fill blanks only');method=p.get('method','Join values')
    if mode not in WRITE_MODES or method not in METHODS:raise ValueError('Choose a supported combine method and write mode.')
    order=p.get('source_order') or list(columns)
    if len(order)!=len(set(order)) or set(order)!=set(columns):raise ValueError('Source priority must contain each selected source column exactly once. Review Sources / conditions.')
    if not order and not references and method!='Fixed value':raise ValueError('Select source columns or add a reference mapping.')
    if any(c not in work or c in hidden for c in order):raise ValueError('A source column is missing or belongs to the report.')
    pick=p.get('pick_column','')
    if method=='Specific column' and pick not in order:raise ValueError('Choose one of the selected source columns in Sources / conditions.')
    if references and method=='Specific column':raise ValueError('Specific column uses a local column. Remove reference mappings or choose another method.')
    kind=p.get('value_kind','Cell values')
    if kind not in ['Cell values','LNumbers']:raise ValueError('Choose Cell values or LNumbers.')
    delimiter=p.get('separator','; ')
    if method=='Join values' and not isinstance(delimiter,str):raise ValueError('Enter a delimiter.')
    empty_tokens={text(v).strip().casefold() for v in p.get('blank_values',[])}
    def blank(v):
        s=text(v).strip()
        return not s or s.casefold() in empty_tokens
    if method=='Fixed value' and blank(p.get('value','')) and mode!='Replace even with blank result':raise ValueError('Enter a fixed value. To clear cells explicitly, choose Replace even with blank result.')
    rule=p.get('condition',{});op=rule.get('operator','Always');field=rule.get('column','');expected=text(rule.get('value'))
    if op not in CONDITIONS:raise ValueError('Choose a supported row condition.')
    if op!='Always' and (field not in work or field in hidden):raise ValueError('Choose an existing data column for the row condition.')
    pattern=None;threshold=None
    if op=='Matches pattern':
        if not expected:raise ValueError('Enter a condition pattern.')
        try:pattern=re.compile(expected,0 if rule.get('case_sensitive') else re.I)
        except re.error as exc:raise ValueError('Invalid condition pattern: '+str(exc)) from exc
    if op in ['Greater than','Less than']:
        try:threshold=float(expected)
        except ValueError:raise ValueError('Enter a numeric comparison value.')
    def allowed(row):
        if op=='Always':return True
        v=row[field]
        if op=='Is blank':return blank(v)
        if op=='Is not blank':return not blank(v)
        actual=text(v).strip();comparison=expected
        if not rule.get('case_sensitive'):actual=actual.casefold();comparison=comparison.casefold()
        if op=='Equals':return actual==comparison
        if op=='Does not equal':return actual!=comparison
        if op=='Contains':return comparison in actual
        if op=='Does not contain':return comparison not in actual
        if op=='Matches pattern':return bool(pattern.search(text(v)))
        try:n=float(actual)
        except ValueError:return False
        return n>threshold if op=='Greater than' else n<threshold
    indexes=[]
    for ref in references:
        left=ref.get('left',[]);right=ref.get('right',[]);values=ref.get('values',[]);frame=ref['frame']
        if not left or len(left)!=len(right) or len(left)!=len(set(left)) or len(right)!=len(set(right)):raise ValueError('Map distinct matching keys in both tables.')
        if not values or any(c not in work or c in hidden for c in left) or any(c not in frame for c in [*right,*values]):raise ValueError('A reference key or returned value column is missing.')
        # Updating a matching key could change the meaning of the next replay.
        if target in left:raise ValueError('Choose a target that is not a reference matching key.')
        index=defaultdict(list)
        for _,r in frame.iterrows():
            key=join_key(r,right)
            if key is not None:index[key].extend((r[c],ref.get('label','Reference')+' / '+c) for c in values)
        indexes.append((left,index))
    values=[];notes=[];changed=False
    for _,row in work.iterrows():
        original=row[target] if target in work else ''
        # Test preservation before inspecting any source, including invalid text.
        if mode=='Fill blanks only' and not blank(original):values.append(original);notes.append('Unchanged');continue
        if mode=='Fill blanks and No match' and not blank(original) and text(original).strip().casefold() not in NO_MATCH_WORDS:values.append(original);notes.append('Unchanged');continue
        if not allowed(row):values.append(original);notes.append('Unchanged');continue
        cells=[(p.get('value',''),'fixed value')] if method=='Fixed value' else [(row[c],c) for c in ([pick] if method=='Specific column' else order)]
        for left,index in indexes:cells.extend(index.get(join_key(row,left),[]))
        if p.get('require_all_sources',False) and any(blank(row[c]) for c in order):values.append(original);notes.append('Unchanged');continue
        candidates=[]
        for raw,source in cells:
            if blank(raw):continue
            parts=numbers(raw) if kind=='LNumbers' else (text(raw).split(p['split_separator']) if p.get('split_separator') else [raw])
            for value in parts:
                if p.get('trim_sources',True) and isinstance(value,str):value=value.strip()
                if not blank(value):candidates.append((value,source))
        if method in ['First nonblank','Specific column','Fixed value']:candidates=candidates[:1]
        elif method=='Last nonblank':candidates=candidates[-1:]
        if p.get('unique',True) or kind=='LNumbers':
            seen=set();unique=[]
            for value,source in candidates:
                key=text(value).casefold() if p.get('ignore_case',False) else text(value)
                if key not in seen:unique.append((value,source));seen.add(key)
            candidates=unique
        result=delimiter.join(text(v) for v,_ in candidates) if method=='Join values' else (candidates[0][0] if candidates else '')
        if not candidates and mode!='Replace even with blank result':values.append(original);notes.append('Unchanged');continue
        values.append(result)
        if text(result)==text(original):notes.append('Unchanged')
        else:changed=True;notes.append('Combined from '+', '.join(dict.fromkeys(source for _,source in candidates)) if candidates else 'Cleared by explicit blank-result mode')
    out=work.copy()
    if changed or target not in out:
        out[target]=values
        # Combining text changes numeric output metadata but never other columns.
        if method=='Join values' or kind=='LNumbers':out.attrs['workbench_numeric_columns']=[c for c in out.attrs.get('workbench_numeric_columns',[]) if c!=target]
    diagnostic(out,target+' • Combine review',notes)
    return out
