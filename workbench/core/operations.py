"""Reusable general data operations. No enrollment/retention adapters."""
from copy import deepcopy
import re
import pandas as pd
from . import rules
from . import text as logic
from .text import texts,map_unique
from .files import data_only
from .ids import extract_named,merge_numbers,check_output,diagnostic,join_key,join_keys
from .matching import match_values,count_duplicates
from .history import TableSession
from .formulas import Formula
from .compare_columns import compare_columns
from .combine_columns import combine_columns
from .record_lookup import lookup_records
from .extract_names import extract_names
from .value_extraction import extract_values
from .date_parsing import parse_dates
from .pattern_tools import profile_result,route_values
from .field_refs import rebind as rebind_expression
from .extended_tools import identity_result,ordered_names,update_fields,main_bindings

TOOLS = {
'Trim spaces':'trim','Repair text':'repair','Clean name punctuation':'punctuation','Extract values':'extract_values','Extract names':'extract_names','Change name order':'name_order','Normalize LNumbers':'normalize_id','Normalize phone':'phone','Lowercase email':'clean_email','Find matching records':'lookup_records','Match identities':'identity','Flag matches':'flag_match','Update fields from references':'update','Capitalize names':'proper','Lowercase':'lower','Uppercase':'upper',
'Find and replace':'replace','Fill blanks':'fill','Fill down':'fill_down','Fill up':'fill_up',
'Split column':'split','Combine columns':'combine','Extract LNumbers':'extract','Merge LNumbers':'merge',
'Compare columns':'compare_columns','Match values':'match','Count duplicates':'duplicates','Remove duplicates':'deduplicate',
'Inspect column patterns':'profile','Fix shifted rows':'realign_rows','Clean misplaced values':'route_values','Validate required':'required','Validate email':'email','Validate pattern':'pattern','Validate allowed values':'allowed',
'Convert to numbers':'numeric','Parse dates':'date','Calculate formula':'formula','Sort rows':'sort',
'Append reference tables':'append','Join reference table':'join','Compare reference table':'compare','Compare tables (all changes)':'compare_all',
'Format cells':'format','Group summary':'group','Pivot summary':'pivot','Unpivot columns':'unpivot',
}
TABLE_TOOLS={'append','join','compare','compare_all','group','pivot','unpivot','sort'}
ROW_CHANGERS={'deduplicate',*TABLE_TOOLS}

def columns_of(frame):return [c for c in frame if c not in frame.attrs.get('workbench_review_columns',[])]

def _references(step,refs):
    entries=[]
    for spec in step.get('references',[]):
        alias=spec['alias']
        if alias not in refs:raise ValueError('Open or map reference table: '+alias)
        entries.append({'frame':data_only(refs[alias]),'left':spec.get('left',[]),'right':spec.get('right',[]),'values':spec.get('values',[]),'label':alias,'identity_mapping':spec.get('identity_mapping',{}),'record_mapping':spec.get('record_mapping',{}),'destinations':spec.get('destinations',{})})
    return entries

def _write(out,name,values,sources,replace=False,numeric=False):
    name=check_output(out,name,sources,replace);out[name]=values
    out.attrs['workbench_numeric_columns']=[c for c in out.attrs.get('workbench_numeric_columns',[]) if c!=name]+([name] if numeric else [])
    return name

# Tools that write one result column per row (or several, for Lookup / return fields) can fill an existing column
# instead of replacing it: only its blank cells, or its blank and "No match" cells, so a second lookup against
# another workbook fills what the first one couldn't find. They can also say what to write when nothing matches.
FILL_TOOLS={'lookup_records','join','match','flag_match','extract_values','extract_names'}
FILL_BLANK='Fill blank cells only';FILL_BOTH='Fill blank and No match cells';FILL_ALL='Replace every cell'
NO_MATCH_WORDS={'no match','#n/a','not found'}


def empty_cells(values,no_match=False):
    """True where a cell is blank (or, with no_match, says No match / #N/A / Not found)."""
    from .text import texts as _texts
    v=_texts(pd.Series(values)).str.strip()
    hit=v.eq('')
    if no_match:hit|=v.str.casefold().isin(NO_MATCH_WORDS)
    return hit


def _targets(op,p,refs,output):
    if op=='join' and p.get('return_mode','Values')=='Values' and refs:
        return [p.get('output_names',{}).get(c,p.get('prefix','Reference ')+c) for c in refs[0].get('values',[])]
    return [output]


def _finish_fill(op,p,refs,output,work,out):
    """The no-match text and the fill rule, after the tool has written its column(s)."""
    words=p.get('no_match_text');where=p.get('write_where')
    for col in _targets(op,p,refs,output):
        if col not in out:continue
        new=out[col]
        if words and words!='No match':
            say='' if words=='Leave blank' else str(p.get('no_match_custom','Not found'))
            miss=empty_cells(new.to_numpy(),True)&~empty_cells(new.to_numpy(),False)   # says No match (not blank)
            new=new.where(~miss.to_numpy(),say)
        if where in (FILL_BLANK,FILL_BOTH) and col in work:
            old=work[col]
            fill=empty_cells(old.to_numpy(),where==FILL_BOTH).to_numpy()
            new=new.where(fill,old)                                           # keep what was already found
        out[col]=new
    return out


def apply_step(frame,step,references=None,rows=None):
    """A step is transactional. For scoped counts, all main rows remain the population."""
    op=step['operation'];cols=step.get('columns',[]);p=step.get('params',{});refs=_references(step,references or {})
    if op not in TOOLS.values():raise ValueError('Unknown tool: '+op)
    if len(cols)!=len(set(cols)):raise ValueError('Choose each column only once.')
    bound=main_bindings(step)
    if any(c not in columns_of(frame) for c in bound):raise ValueError('A mapped working field is missing: '+', '.join(c for c in bound if c not in columns_of(frame)))
    if any(c not in columns_of(frame) for c in cols):raise ValueError('Missing input column: '+', '.join(c for c in cols if c not in columns_of(frame)))
    if op not in {'append','match','merge','formula','join','compare','compare_all','identity','flag_match','update','name_order','lookup_records','combine','realign_rows'} and not cols:raise ValueError('Choose input columns.')
    if rows is not None:
        if op in TABLE_TOOLS:raise ValueError('This table operation requires Entire table scope.')
        if not rows:raise ValueError('The chosen row scope is empty.')
        if any(i not in frame.index for i in rows):raise ValueError('Selected rows are no longer available.')
    if op=='format':
        from .cell_formats import apply_format
        return apply_format(frame,cols,rows,{'category':p.get('format_category','Date'),'code':p.get('code','mm/dd/yyyy'),'dayfirst':p.get('dayfirst',False)},p.get('remove_time',False))
    work=frame if rows is None else frame.loc[rows].copy()
    # Preserve historical checks, clearly labeled stale, while refreshing this step's diagnostics.
    out=TableSession.invalidate_checks(work.copy())
    output=p.get('output','Result');replace=p.get('replace',False)
    if op in FILL_TOOLS and p.get('write_where') in (FILL_BLANK,FILL_BOTH,FILL_ALL):replace=True   # filling an existing column is the point
    if op in {'trim','repair','proper','lower','upper','replace','fill','fill_down','fill_up','numeric','date','punctuation','normalize_id','phone','clean_email'}:
        for c in cols:
            values=texts(work[c]);notes=[]
            uniq=pd.unique(values.to_numpy());few=len(uniq)<=0.7*len(values)
            def per_value(run):
                # Same result as running on every row, computed once per distinct value when values repeat.
                if not few:return run(work)
                small=pd.DataFrame({c:uniq});res=run(small)
                lookup_new=dict(zip(uniq,res.iloc[:,-2]));lookup_note=dict(zip(uniq,res.iloc[:,-1]))
                return pd.DataFrame({'new':values.map(lookup_new),'note':values.map(lookup_note)},index=work.index)
            if op=='trim':new=map_unique(values,lambda x:' '.join(x.split()))
            elif op=='repair':
                checked=[logic.repair_text(x,p.get('replacements',()),p.get('misdecoded_as'),p.get('intended','utf-8')) for x in values];new=pd.Series([v[0] for v in checked],index=work.index);notes=[v[1]+'; '+v[2] for v in checked]
            elif op=='proper':
                result=per_value(lambda f:logic.capitalize_names(f,[c],p.get('lower_remaining',True),p.get('name_rules',False)));new=result.iloc[:,-2];notes=result.iloc[:,-1].tolist()
            elif op=='punctuation':
                result=per_value(lambda f:logic.clean_name_punctuation(f,[c],p.get('remove_word_end',True)));new=result.iloc[:,-2];notes=result.iloc[:,-1].tolist()
            elif op in {'normalize_id','phone'}:
                new=map_unique(values,rules.normalize_id if op=='normalize_id' else rules.normalize_phone);notes=['CHECK FORMAT: '+b if b.startswith('INVALID') else 'Normalized' for b in new]
                if p.get('keep_invalid'):  # can't be standardised (an overseas phone, an odd ID): keep it as written, flagged
                    bad=new.astype(str).str.startswith('INVALID');new=new.mask(bad,values.str.strip())
            elif op=='clean_email':new=values.str.strip().str.lower()
            elif op=='lower':new=values.str.lower()
            elif op=='upper':new=values.str.upper()
            elif op=='replace':
                if not p.get('find',''):raise ValueError('Enter text to find.')
                new=values.str.replace(p['find'],p.get('replacement',''),regex=False,case=p.get('case_sensitive',True))
            elif op=='fill':new=values.mask(values.str.strip().eq(''),p.get('value',''))
            elif op in {'fill_down','fill_up'}:
                # Fill only within the explicitly scoped rows.
                gap=values.str.strip().eq('')
                if p.get('also_no_match'):gap|=values.str.strip().str.casefold().isin(NO_MATCH_WORDS)   # a failed lookup is a gap too
                blanks=values.mask(gap).astype('string');new=(blanks.ffill() if op=='fill_down' else blanks.bfill()).fillna('')
            elif op=='numeric':
                prepared=values
                if p.get('thousands',False):
                    valid=values.str.fullmatch(r'[+-]?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?')|~values.str.contains(',',regex=False)
                    prepared=values.str.replace(',','',regex=False).where(valid,'invalid grouping')
                numeric=pd.to_numeric(prepared,errors='coerce');new=numeric.astype(object).where(numeric.notna(),'')
                notes=['CHECK NUMBER: invalid number' if str(v).strip() and pd.isna(n) else 'Converted to number' for v,n in zip(values,numeric)]
                out.attrs['workbench_numeric_columns']=list(dict.fromkeys([*out.attrs.get('workbench_numeric_columns',[]),c]))
            else:
                parsed,notes=parse_dates(work[c],p);new=pd.Series(parsed,index=work.index)
            out[c]=new
            if op not in {'numeric'}:out.attrs['workbench_numeric_columns']=[v for v in out.attrs.get('workbench_numeric_columns',[]) if v!=c]
            diagnostic(out,c+' • '+op+' review',notes or ['Changed' if a!=logic.text(b) else 'Unchanged' for a,b in zip(values,new)])
    elif op in {'identity','name_order'}:
        values,notes=identity_result(work,step,refs) if op=='identity' else ordered_names(work,cols,p)
        # Explicit name reordering may update an input in the in-memory working copy.
        # Matching keys and every other tool retain their existing source guards.
        protected=[] if op=='name_order' and replace else [*cols,*bound]
        _write(out,output,values,protected,replace);diagnostic(out,output+' • Review',notes)
    elif op=='update':out=update_fields(out,work,refs,p)
    elif op=='profile':out=profile_result(work,cols)
    elif op=='route_values':out=route_values(work,cols,p)
    elif op=='realign_rows':
        from .realign import realign_rows
        base=data_only(work);fixed,_=realign_rows(base)
        for c in base.columns:out[c]=fixed[c]
        diagnostic(out,'Shifted rows • Review',fixed[fixed.attrs['workbench_review_columns'][-1]].tolist())
    elif op=='extract_values':
        values,notes=extract_values(work,cols,p)
        _write(out,output,values,[*cols,*bound],replace);diagnostic(out,output+' • Extraction review',notes)
    elif op=='extract_names':
        values,notes=extract_names(work,cols,p)
        _write(out,output,values,[*cols,*bound],replace);diagnostic(out,output+' • Extraction review',notes)
    elif op=='lookup_records':
        values,notes=lookup_records(data_only(work),refs,p)
        _write(out,output,values,bound,replace);diagnostic(out,output+' • Match review',notes)
    elif op=='compare_columns':
        values,notes=compare_columns(frame,list(work.index),cols,p)
        _write(out,output,values,cols,replace);diagnostic(out,output+' • Comparison review',notes)
    elif op=='flag_match':
        if not refs:raise ValueError('Add a reference key mapping.')
        hits=set()
        for ref in refs:
            if not ref['left'] or len(ref['left'])!=len(ref['right']):raise ValueError('Map matching keys.')
            lookup=set(join_keys(ref['frame'],ref['right']));lookup.discard(None)
            hits.update(i for i,key in zip(work.index,join_keys(work,ref['left'])) if key in lookup)
        _write(out,output,['Match' if i in hits else 'No match' for i in work.index],[c for ref in refs for c in ref['left']],replace)
    elif op=='extract':
        if len(cols)!=1:raise ValueError('Extract LNumbers requires one source column.')
        out=extract_named(out,cols[0],output,replace)
    elif op=='merge':out=merge_numbers(out,cols,output,refs,replace)
    elif op=='match':out=match_values(out,refs,output,replace)
    elif op=='duplicates':
        counted=count_duplicates(frame,cols,output,refs,p.get('include_main',True),p.get('total',False),replace)
        previous=set(frame.attrs.get('workbench_review_columns',[]))
        fresh=[c for c in counted.attrs.get('workbench_review_columns',[]) if c not in previous or c.startswith(output+' • Review')]
        for c in [output,*fresh]:
            if c in counted:out[c]=counted.loc[work.index,c]
        out.attrs['workbench_review_columns']=list(dict.fromkeys([*out.attrs.get('workbench_review_columns',[]),*fresh]))
        out.attrs['workbench_numeric_columns']=deepcopy(counted.attrs.get('workbench_numeric_columns',[]))
    elif op=='deduplicate':
        if p.get('whole_row'):  # exact copies of a whole row: a blank in both is still the same row
            from .text import texts as _texts
            parts=[_texts(work[c]).str.strip().str.casefold().tolist() for c in cols];keys=list(zip(*parts)) if parts else [()]*len(work)
        else:keys=join_keys(work,cols)
        seen=set();keep=[]
        # A blank component never makes unrelated incomplete records duplicates.
        iterable=list(zip(work.index,keys));iterable=iterable[::-1] if p.get('keep','first')=='last' else iterable
        for i,key in iterable:
            if key is None or key not in seen:keep.append(i);seen.add(key)
        kept=set(keep);out=out.loc[[i for i in work.index if i in kept]]
    elif op in {'required','email','pattern','allowed'}:
        for c in cols:
            values=work[c].map(logic.text)
            if op=='required':ok=values.str.strip().ne('')
            elif op=='email':ok=values.str.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+')
            elif op=='pattern':
                pattern=p.get('pattern','')
                if not pattern:raise ValueError('Enter a validation pattern.')
                ok=values.str.fullmatch(pattern)
            else:ok=values.isin(p.get('allowed',[]))
            diagnostic(out,c+' • '+op+' validation',['Valid' if valid else 'CHECK '+op.upper()+': '+(v if v else '(blank)') for v,valid in zip(values,ok)])
    elif op=='combine' and 'write_mode' in p:out=combine_columns(work,cols,p,refs)
    elif op=='combine':
        values=work[cols].apply(lambda r:p.get('separator','; ').join(logic.text(v) for v in r if logic.text(v)!=''),axis=1)
        _write(out,output,values,cols,replace)
    elif op=='split':
        if len(cols)!=1:raise ValueError('Split requires one source column.')
        names=p.get('outputs',[]);delimiter=p.get('separator',';')
        if not names or len(names)!=len(set(names)) or not delimiter:raise ValueError('Enter unique output names and a nonempty separator.')
        for name in names:check_output(out,name,cols,replace)
        parts=work[cols[0]].map(logic.text).map(lambda v:v.split(delimiter,maxsplit=len(names)-1))
        for i,name in enumerate(names):_write(out,name,[v[i].strip() if i<len(v) else '' for v in parts],cols,replace)
    elif op=='formula':
        from .formula_runner import calculate
        out=calculate(frame,work,out,p,rows,references or {})
    elif op=='sort':
        if p.get('numeric',False):
            key=lambda s:pd.to_numeric(s,errors='coerce')
        else:key=lambda s:s.map(logic.text).str.casefold()
        out=out.sort_values(cols,ascending=not p.get('descending',False),kind='stable',key=key)
    elif op=='append':
        if not refs:raise ValueError('Choose reference tables to append.')
        base=data_only(out);tables=[base]
        for entry in refs:
            source=entry['frame'].rename(columns=dict(zip(entry['right'],entry['left'])))
            if source.columns.duplicated().any():raise ValueError('Append mapping would create duplicate columns.')
            if set(source.columns)!=set(base.columns):raise ValueError('Append requires the same mapped columns. Rename/map source columns first.')
            tables.append(source[base.columns])
        out=pd.concat(tables,ignore_index=True);out.attrs={'workbench_numeric_columns':[c for c in base if all(c in table.attrs.get('workbench_numeric_columns',[]) for table in tables)]}
        if 'workbench_formats' in frame.attrs:out.attrs['workbench_formats']=deepcopy(frame.attrs['workbench_formats'])
    elif op in {'join','compare','compare_all'}:
        if op=='join' and p.get('return_mode') in {'Match flag','Combined values'}:
            cloned=deepcopy(step);cloned['operation']='flag_match' if p['return_mode']=='Match flag' else 'match';return apply_step(frame,cloned,references,rows)
        if len(refs)!=1:raise ValueError('Separate returned columns use one mapped reference table. Choose Combined values to return into one column from several references.')
        ref=refs[0]
        if not ref['left'] or len(ref['left'])!=len(ref['right']):raise ValueError('Map matching keys.')
        if op=='join':
            # Aggregate matching values to preserve one row per main record.
            for c in ref['values']:
                name=p.get('output_names',{}).get(c,p.get('prefix','Reference ')+c)
                out=match_values(out,[dict(ref,values=[c])],name,replace)
        else:
            from collections import defaultdict
            lookup=defaultdict(list)
            for _,r in ref['frame'].iterrows():
                key=join_key(r,ref['right'])
                if key is not None:lookup[key].append(r)
            if 'compare_pairs' not in p and len(cols)!=len(ref['values']):raise ValueError('Choose the same number of main and reference comparison fields.')
            pairs=p.get('compare_pairs',list(zip(cols,ref['values'])))
            if not pairs:raise ValueError('Choose main and reference columns to compare.')
            for a,b in pairs:
                if a not in work or b not in ref['frame']:raise ValueError('A comparison field is missing.')
            status=[];main_keys=join_keys(work,ref['left'])
            from collections import Counter
            main_counts=Counter(k for k in main_keys if k is not None)
            for _,r in work.iterrows():
                key=join_key(r,ref['left']);hits=lookup.get(key,[])
                status.append(('Added' if op=='compare_all' else 'No match') if not hits else 'Ambiguous' if len(hits)>1 or main_counts[key]>1 else 'Unchanged' if all(logic.text(r[a])==logic.text(hits[0][b]) for a,b in pairs) else 'Changed')
            if op=='compare_all' and p.get('include_removed',True):
                removed=[]
                for _,r in ref['frame'].iterrows():
                    key=join_key(r,ref['right'])
                    if key is not None and key in main_counts:continue
                    record={c:'' for c in out.columns}
                    for a,b in [*zip(ref['left'],ref['right']),*pairs]:record[a]=r[b]
                    removed.append(record);status.append('Removed')
                if removed:
                    attrs=deepcopy(out.attrs);out=pd.concat([out,pd.DataFrame(removed)],ignore_index=True);out.attrs=attrs
            _write(out,output,status,[*ref['left'],*[a for a,b in pairs]],replace);diagnostic(out,output+' • Review',['CHECK COMPARISON: '+v if v!='Unchanged' else v for v in status])
    elif op in {'group','pivot'}:
        base=data_only(work);value=p.get('value');agg=p.get('aggregation','count')
        if agg not in {'count','sum','mean','min','max'}:raise ValueError('Choose a supported summary operation.')
        if op=='group':
            if output in cols or not output.strip():raise ValueError('Choose a separate, nonblank summary output name.')
            if agg=='count':out=base.groupby(cols,dropna=False,sort=False).size().reset_index(name=output)
            else:
                if value not in base or value in cols:raise ValueError('Choose a separate numeric value column.')
                base[value]=pd.to_numeric(base[value],errors='raise');out=base.groupby(cols,dropna=False,sort=False)[value].agg(agg).reset_index(name=output)
            out.attrs['workbench_numeric_columns']=[output]
        else:
            pivot=p.get('pivot')
            if pivot not in base or value not in base or pivot in cols or value in cols or value==pivot:raise ValueError('Choose distinct row keys, pivot field and value field.')
            base[value]=pd.to_numeric(base[value],errors='raise')
            out=base.pivot_table(index=cols,columns=pivot,values=value,aggfunc=agg,fill_value=0,sort=False).reset_index();out.columns=out.columns.map(str)
            out.attrs['workbench_numeric_columns']=[c for c in out if c not in cols]
    elif op=='unpivot':
        base=data_only(work);ids=[c for c in base if c not in cols];variable=p.get('variable','Field');value=p.get('value_name','Value')
        if variable==value or variable in ids or value in ids:raise ValueError('Choose distinct output names that do not replace retained fields.')
        out=base.melt(id_vars=ids,value_vars=cols,var_name=variable,value_name=value);out.attrs={}
    if op in FILL_TOOLS and (p.get('write_where') or p.get('no_match_text')) and not (op=='join' and p.get('return_mode') in {'Match flag','Combined values'}):
        out=_finish_fill(op,p,refs,output,work,out)
    if 'workbench_row_ids' in frame.attrs:
        from uuid import uuid4
        known=dict(zip(frame.index,frame.attrs['workbench_row_ids']));out.attrs['workbench_row_ids']=[known.get(i,uuid4().hex) if op not in {'group','pivot','unpivot'} else uuid4().hex for i in out.index]
    out=out.reset_index(drop=True) if rows is None else out
    if rows is not None:
        if op=='deduplicate':
            removed=set(work.index)-set(out.index);result=TableSession.invalidate_checks(frame.drop(index=list(removed))).reset_index(drop=True)
        else:result=logic.merge_tool_result(TableSession.invalidate_checks(frame.copy()),out,selected_rows=rows)
        if 'workbench_row_ids' in frame.attrs:
            ids=dict(zip(frame.index,frame.attrs['workbench_row_ids']));kept=[i for i in frame.index if op!='deduplicate' or i not in removed];result.attrs['workbench_row_ids']=[ids[i] for i in kept]
        return result
    if out.columns.duplicated().any():raise ValueError('Result contains duplicate column names.')
    return out


def execute(frame,steps,references=None,rows=None):
    out=frame.copy(deep=True)
    active=[s for s in steps if s.get('enabled',True)]
    if rows is not None and any(s['operation'] in ROW_CHANGERS for s in active[:-1]):raise ValueError('Put row-changing tools last when using a selected/filtered row scope.')
    for i,step in enumerate(active):
        try:out=apply_step(out,step,references,rows)
        except Exception as exc:raise ValueError(f"Step {i+1} ({step.get('name',step['operation'])}): {exc}") from exc
    return out


def remap_steps(steps,mapping):
    """Explicit semantic bindings; never guess from column position."""
    out=deepcopy(steps)
    for s in out:
        s['columns']=[mapping.get(c,c) for c in s.get('columns',[])]
        for ref in s.get('references',[]):ref['left']=[mapping.get(c,c) for c in ref.get('left',[])]
        p=s.setdefault('params',{})
        if s['operation'] in {'group','pivot'}:
            for key in ('value','pivot'):
                if key in p:p[key]=mapping.get(p[key],p[key])
        if 'source_order' in p:p['source_order']=[mapping.get(c,c) for c in p['source_order']]
        if 'pick_column' in p:p['pick_column']=mapping.get(p['pick_column'],p['pick_column'])
        if 'condition' in p:p['condition']['column']=mapping.get(p['condition'].get('column',''),p['condition'].get('column',''))
        if s['operation']=='combine' and p.get('target_exists') and 'output' in p:p['output']=mapping.get(p['output'],p['output'])
        for key in ('first','middle','last','when_blank'):
            if p.get(key):p[key]=mapping.get(p[key],p[key])
        if 'record_mapping' in p:p['record_mapping']={role:[mapping.get(c,c) for c in fields] for role,fields in p['record_mapping'].items()}
        if 'native_bindings' in p:p['native_bindings']={letter:mapping.get(c,c) for letter,c in p['native_bindings'].items()}
        if 'route_destinations' in p:p['route_destinations']={kind:mapping.get(c,c) for kind,c in p['route_destinations'].items()}
        if 'existing_destinations' in p:p['existing_destinations']=[mapping.get(c,c) for c in p['existing_destinations']]
        if 'main_mapping' in p:p['main_mapping']={role:mapping.get(c,c) for role,c in p['main_mapping'].items()}
        for ref in s.get('references',[]):
            if 'destinations' in ref:ref['destinations']={c:mapping.get(dest,dest) for c,dest in ref['destinations'].items()}
        if 'formula' in p:
            p['formula']=rebind_expression(p['formula'],mapping)
        if 'native_source' in p:p['native_source']=rebind_expression(p['native_source'],mapping)
        if 'compare_pairs' in p:p['compare_pairs']=[[mapping.get(a,a),b] for a,b in p['compare_pairs']]
    return out
