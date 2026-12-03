"""Explicit keyed lookups and duplicate counts across independent files."""
from collections import Counter,defaultdict
from .ids import check_output,diagnostic,join_key,join_keys
from .text import text


def validate_source(frame,entry,need_values=True):
    source=entry['frame'];left=entry.get('left',[]);right=entry.get('right',[]);values=entry.get('values',[]);label=entry.get('label','Reference')
    if not left or len(left)!=len(right) or len(set(left))!=len(left) or len(set(right))!=len(right):raise ValueError(label+': map distinct matching keys on both sides.')
    if need_values and not values:raise ValueError(label+': select the value column(s) to return.')
    if any(c not in frame for c in left) or any(c not in source for c in [*right,*values]):raise ValueError(label+': a mapped column is missing.')


def match_values(frame,external,output,replace=False):
    if not external:raise ValueError('Add at least one reference file and map its matching keys and return columns.')
    output=check_output(frame,output,[c for e in external for c in e.get('left',[])],replace);indexes=[]
    for entry in external:
        validate_source(frame,entry);lookup=defaultdict(list)
        source=entry['frame'];positions={c:i for i,c in enumerate(source.columns)}
        for pos,row in enumerate(source.itertuples(index=False,name=None)):
            key=tuple(text(row[positions[c]]).strip().casefold() for c in entry['right'])
            if all(key):lookup[key].append((pos,tuple(text(row[positions[c]]).strip() for c in entry['values'])))
        indexes.append((entry,lookup))
    output_values=[];notes=[];origins=[]
    for _,row in frame.iterrows():
        values=[];seen=set();hits=0;sources=[]
        for entry,lookup in indexes:
            key=join_key(row,entry['left'])
            for pos,returned in lookup.get(key,[]):
                hits+=1;sources.append(f"{entry.get('label','Reference')} · row {pos+2}")
                for value in returned:
                    if value and value not in seen:seen.add(value);values.append(value)
        output_values.append('; '.join(values) if values else 'No match')
        notes.append('CHECK MATCH: no matching source rows' if not hits else ('CHECK MATCH: matched rows have blank return values' if not values else f'Matched {hits} source row(s); returned {len(values)} unique value(s)'))
        origins.append(' | '.join(dict.fromkeys(sources)))
    out=frame.copy();out.attrs['workbench_numeric_columns']=[c for c in out.attrs.get('workbench_numeric_columns',[]) if c!=output];out[output]=output_values;diagnostic(out,output+' • Review',notes);diagnostic(out,output+' • Sources',origins);return out


def count_duplicates(frame,keys,output,external=(),include_main=True,total=False,replace=False):
    if not keys or any(c not in frame for c in keys):raise ValueError('Choose the main-file column(s) that define a duplicate.')
    output=check_output(frame,output,keys,replace);counts=Counter()
    main_keys=join_keys(frame,keys)
    if include_main:counts.update(key for key in main_keys if key is not None)
    lookups=[]
    for entry in external:
        validate_source(frame,entry,need_values=False)
        if entry['left']!=keys:raise ValueError(entry.get('label','Reference')+': use the same selected main-file duplicate keys for every reference mapping.')
        counter=Counter(k for k in join_keys(entry['frame'],entry['right']) if k is not None)
        lookups.append((entry,counter))
    result=[];notes=[]
    for _,row in frame.iterrows():
        key=join_key(row,keys);main_count=counts.get(key,0) if key is not None else 0
        if include_main and key is not None and not total:main_count=max(0,main_count-1)
        reference_count=0
        for entry,lookup in lookups:
            mapped_key=join_key(row,entry['left'])
            if mapped_key is not None:reference_count+=lookup.get(mapped_key,0)
        number=main_count+reference_count;result.append(number)
        notes.append('CHECK MATCH: blank main-file duplicate key' if key is None else ('DUPLICATE: ' if number>(1 if include_main and total else 0) else '')+f'{main_count} main-file occurrence(s); {reference_count} reference occurrence(s)')
    out=frame.copy();out.attrs['workbench_numeric_columns']=[c for c in out.attrs.get('workbench_numeric_columns',[]) if c!=output];out[output]=result;out.attrs['workbench_numeric_columns']=list(dict.fromkeys([*out.attrs.get('workbench_numeric_columns',[]),output]));diagnostic(out,output+' • Review',notes);return out
