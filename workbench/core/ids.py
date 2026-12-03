"""Explicit LNumber extraction and stable, key-based merging. No reporting adapters."""
import re
from collections import defaultdict
import pandas as pd
from .text import text
from . import rules


def numbers(value):
    value=text(value);found=[]
    for pattern in rules.id_patterns():
        found.extend((match.start(),rules.format_id(match.group(1))) for match in re.finditer(pattern,value,re.I))
    return list(dict.fromkeys(number for _,number in sorted(found)))


def check_output(frame,name,sources=(),replace=False):
    name=name.strip()
    if not name:raise ValueError('Name the output column.')
    if name in frame.attrs.get('workbench_review_columns',[]):raise ValueError('This name belongs to a Live report field. Choose a separate data output name.')
    if name in sources:raise ValueError('Use a separate output column; source columns stay unchanged.')
    if name in frame and not replace:raise ValueError(f'Output column "{name}" exists. Choose a different name or explicitly enable replacing that output.')
    return name


def diagnostic(frame,label,values):
    name=label;n=2
    while name in frame and name not in frame.attrs.get('workbench_review_columns',[]):name=f'{label} ({n})';n+=1
    frame[name]=values;frame.attrs['workbench_review_columns']=list(dict.fromkeys([*frame.attrs.get('workbench_review_columns',[]),name]))


def extract_named(frame,source,output,replace=False):
    if source not in frame:raise ValueError('Choose the column containing LNumbers.')
    output=check_output(frame,output,[source],replace);out=frame.copy();out.attrs['workbench_numeric_columns']=[c for c in out.attrs.get('workbench_numeric_columns',[]) if c!=output];values=[];notes=[]
    for value in frame[source]:
        ids=numbers(value);values.append('; '.join(ids) if ids else 'No match')
        notes.append('CHECK LNUMBER: blank source value' if not text(value).strip() else (f'Extracted {len(ids)} unique LNumber(s)' if ids else 'CHECK LNUMBER: no valid eight-digit ID found'))
    if output in out:out[output]=values
    else:out.insert(list(out.columns).index(source)+1,output,values)
    diagnostic(out,output+' • Review',notes);return out


def join_key(row,columns):
    values=tuple(text(row[c]).strip().casefold() for c in columns)
    return values if all(values) else None


def join_keys(frame,columns):
    """join_key for every row at once (same keys, in row order), without reading the table row by row."""
    from .text import texts
    columns=list(columns)
    if not columns:return [()]*len(frame)
    parts=[texts(frame[c]).str.strip().str.casefold() for c in columns]
    ok=parts[0].ne('')
    for p in parts[1:]:ok&=p.ne('')
    return [k if good else None for k,good in zip(zip(*[p.tolist() for p in parts]),ok.tolist())]


def merge_numbers(frame,columns,output,external=(),replace=False,separator='; '):
    if not columns and not external:raise ValueError('Choose local LNumber columns or add a source workbook.')
    if any(c not in frame for c in columns):raise ValueError('A local LNumber column is missing.')
    protected=list(columns)+[c for entry in external for c in entry.get('left',[])]
    output=check_output(frame,output,protected,replace)
    if not separator:raise ValueError('Choose a separator between LNumbers.')
    indexes=[]
    for entry in external:
        source=entry['frame'];left=entry['left'];right=entry['right'];values=entry['values'];label=entry.get('label','Reference')
        if not left or len(left)!=len(right):raise ValueError(label+': choose matching keys on both sides.')
        if len(set(left))!=len(left) or len(set(right))!=len(right):raise ValueError(label+': matching keys must be distinct.')
        if not values:raise ValueError(label+': select one or more LNumber columns.')
        if any(c not in frame for c in left) or any(c not in source for c in [*right,*values]):raise ValueError(label+': a mapped column is missing.')
        index=defaultdict(list)
        for pos,(_,row) in enumerate(source.iterrows()):
            key=join_key(row,right)
            if key is not None:index[key].append((pos,tuple(row[c] for c in values)))
        indexes.append((entry,index))
    merged=[];notes=[];origins=[]
    for _,row in frame.iterrows():
        result=[];invalid=0;refs=[];matched=0;blank_keys=0
        def consume(value):
            nonlocal invalid
            ids=numbers(value)
            if text(value).strip() and not ids:invalid+=1
            for number in ids:
                if number not in result:result.append(number)
        for col in columns:consume(row[col])
        for entry,index in indexes:
            key=join_key(row,entry['left'])
            if key is None:blank_keys+=1;continue
            for pos,source_values in index.get(key,[]):
                matched+=1;refs.append(f"{entry.get('label','Reference')} · row {pos+2}")
                for value in source_values:consume(value)
        merged.append(separator.join(result) if result else 'No match')
        note=f'Merged {len(result)} unique LNumber(s); {matched} source row(s) matched'
        if not result:note+=' · CHECK LNUMBER: no valid IDs to merge'
        if invalid:note+=f' · CHECK LNUMBER: ignored {invalid} nonempty value(s) without valid IDs'
        if blank_keys:note+=' · CHECK MATCH: blank key'
        if external and not matched:note+=' · CHECK MATCH: no source rows matched'
        notes.append(note);origins.append(' | '.join(dict.fromkeys(refs)))
    out=frame.copy();out.attrs['workbench_numeric_columns']=[c for c in out.attrs.get('workbench_numeric_columns',[]) if c!=output];out[output]=merged;diagnostic(out,output+' • Review',notes);diagnostic(out,output+' • Sources',origins);return out


def named_match(base,result,output,replace=False,sources=()):
    output=check_output(base,output,sources,replace)
    col=next((c for c in result if c not in base and (c=='Identity • Result' or c.startswith('Identity • Result ('))),None)
    if col is None:raise ValueError('The match did not produce a result column.')
    out=result.copy();out.attrs['workbench_numeric_columns']=[c for c in out.attrs.get('workbench_numeric_columns',[]) if c!=output];values=out[col].replace('CHECK SLATE','No match').copy();out=out.drop(columns=[col]);out[output]=values;return out
