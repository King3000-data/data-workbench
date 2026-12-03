"""General tools migrated from the older cleanup and identity screens."""
from collections import defaultdict
from . import text as logic
from .files import data_only
from .ids import diagnostic,join_key,check_output

MAIN_FIELDS={'name':'Full name','email':'Email','phone':'Phone','service':'Service / appointment text','fallback':'Existing LNumber'}
REFERENCE_FIELDS={'id':'LNumber','email':'Email','phone':'Phone','full':'Full name','given':'First name','surname':'Last name'}

def main_bindings(step):
    p=step.get('params',{})
    extra=[p['output']] if p.get('target_exists') and p.get('output') else []
    if p.get('condition',{}).get('operator','Always')!='Always' and p.get('condition',{}).get('column'):extra.append(p['condition']['column'])
    return extra+list(p.get('source_order',[]))+([p['pick_column']] if p.get('method')=='Specific column' and p.get('pick_column') else [])+ [c for fields in p.get('record_mapping',{}).values() for c in fields]+list(p.get('native_bindings',{}).values())+list(p.get('existing_destinations',[]))+list(p.get('main_mapping',{}).values())+[p[k] for k in ('first','middle','last','when_blank') if p.get(k)]

def identity_result(work,step,references):
    p=step.get('params',{});mapping=p.get('main_mapping',{})
    if not any(mapping.get(k) for k in MAIN_FIELDS):raise ValueError('Map at least one working identity field in Settings.')
    if not references:raise ValueError('Add at least one identity reference mapping.')
    entries=[]
    for ref in references:
        fields=ref.get('identity_mapping',{})
        entries.append({'frame':ref['frame'],'mapping':fields,'label':ref['label']})
    canonical=work.copy();temp={}
    for field in MAIN_FIELDS:
        col=mapping.get(field)
        if col and col not in work:raise ValueError('Missing identity field: '+col)
        temp[field]=work[col].map(logic.text).tolist() if col else ['']*len(work)
    # Service-name fallback is useful across exports. Cancellation labels are opt-in.
    if not p.get('cancelled_delete',False):
        for i,service in enumerate(temp['service']):
            if not temp['name'][i] and not temp['email'][i] and ' - ' in service:temp['name'][i]=service.split(' - ',1)[1].strip()
        temp['service']=['']*len(work)
    import pandas as pd
    canonical=pd.DataFrame(temp,index=work.index)
    phone_mode=p.get('phone_mode','phone') if mapping.get('phone') else 'formula'
    result=logic.match_many(canonical,entries,{k:k for k in MAIN_FIELDS},phone_mode,p.get('first_match',False))
    extra=list(result.columns[len(canonical.columns):]);values=[];notes=[]
    for _,row in result.iterrows():
        value=logic.text(row[extra[0]]);reason=logic.text(row[extra[1]])
        if value=='CHECK SLATE':value='No match';reason='CHECK IDENTITY: '+reason
        values.append(value);notes.append(reason+'; candidates: '+logic.text(row[extra[2]])+'; sources: '+logic.text(row[extra[4]]))
    return values,notes

def ordered_names(work,columns,p):
    if p.get('order','Last, First Middle') not in {'Last, First Middle','First Middle Last'}:raise ValueError('Choose a valid name order.')
    target='surname_first' if p.get('order','Last, First Middle')=='Last, First Middle' else 'given_first'
    if p.get('name_source','Full name column')=='Separate name columns':
        args={k:p.get(k) or None for k in ('first','middle','last')};result=logic.reorder_names(work,target,**args)
    else:
        if len(columns)!=1:raise ValueError('Choose one full-name column, or map separate name columns in Settings.')
        result=logic.reorder_names(work,target,column=columns[0],surname_words=int(p.get('surname_words',1)))
    extra=list(result.columns[len(work.columns):]);return result[extra[0]].tolist(),result[extra[1]].tolist()

def update_fields(out,work,refs,p):
    if not refs:raise ValueError('Add a reference mapping with destination fields.')
    mode=p.get('mode','Fill blanks')
    if mode not in {'Fill blanks','Fill blanks and No match','Replace with nonblank source'}:raise ValueError('Choose an update mode.')
    no_match_words={'no match','#n/a','not found'}
    proposals=defaultdict(lambda:defaultdict(list));destinations=set();keys=set()
    for ref in refs:
        left=ref['left'];right=ref['right'];source=ref['frame'];targets=ref.get('destinations',{})
        if not left or len(left)!=len(right):raise ValueError('Map matching keys in both tables.')
        if any(c not in work for c in left) or any(c not in source for c in right):raise ValueError('An update matching key is missing.')
        if not targets:raise ValueError('Map returned reference values to destination fields.')
        if any(c not in source for c in targets):raise ValueError('An update value field is missing.')
        if len(set(targets.values()))!=len(targets):raise ValueError('Choose distinct destinations within each reference.')
        keys.update(left);lookup={}
        for _,row in source.iterrows():
            key=join_key(row,right)
            if key is None:continue
            if key in lookup:raise ValueError(ref['label']+': duplicate matching keys; resolve them before updating.')
            lookup[key]=row
        for dest in targets.values():
            if not isinstance(dest,str) or not dest.strip():raise ValueError('Name every destination field.')
            destinations.add(dest)
        for index,row in work.iterrows():
            hit=lookup.get(join_key(row,left))
            if hit is None:continue
            for source_col,dest in targets.items():
                value=logic.text(hit[source_col])
                if value.strip():proposals[index][dest].append(value)
    if keys&destinations:raise ValueError('Update destinations cannot overwrite matching keys.')
    for dest in sorted(destinations):
        if dest in out.attrs.get('workbench_review_columns',[]):raise ValueError('Choose a data destination, not a Live report field.')
        if dest not in out:out[dest]='No match'
        notes=[]
        for index in work.index:
            values=list(dict.fromkeys(proposals[index][dest]));existing=logic.text(out.at[index,dest])
            if len(values)>1:notes.append('CHECK UPDATE: conflicting reference values; current value retained')
            elif not values:notes.append('No match; current value retained')
            elif mode=='Fill blanks' and dest in work and existing.strip():notes.append('Existing value retained')
            elif mode=='Fill blanks and No match' and dest in work and existing.strip() and existing.strip().casefold() not in no_match_words:notes.append('Existing value retained')
            else:out.at[index,dest]=values[0];notes.append('Updated from reference')
        diagnostic(out,dest+' • Update review',notes)
        out.attrs['workbench_numeric_columns']=[c for c in out.attrs.get('workbench_numeric_columns',[]) if c!=dest]
    return out
