"""Two-column comparisons with explicit population and nonmatching sentinels."""
from .text import text
from .ids import numbers

def compare_columns(frame,rows,columns,params):
    if len(columns)!=2:raise ValueError('Select exactly two columns. The first listed column is A; the second is B.')
    a,b=columns;mode=params.get('mode','Same row');result=params.get('result','Status');unit=params.get('unit','Whole cell')
    if mode not in {'Same row','Anywhere in column B'}:raise ValueError('Choose Same row or Anywhere in column B.')
    if result not in {'Status','Matching values','Differences'}:raise ValueError('Choose Status, Matching values or Differences.')
    if unit not in {'Whole cell','LNumbers in each cell'}:raise ValueError('Choose Whole cell or LNumbers in each cell.')
    def values(value):
        value=text(value)
        if not value.strip() or value.strip().casefold()=='no match':return {}
        raw=numbers(value) if unit=='LNumbers in each cell' else [value]
        out={}
        for item in raw:
            key=item.strip() if params.get('trim',True) else item
            if not params.get('case_sensitive',False):key=key.casefold()
            if key:out.setdefault(key,item)
        return out
    right=[values(v) for v in frame[b]];lookup={}
    if mode=='Anywhere in column B':
        for entry in right:
            for key,value in entry.items():lookup.setdefault(key,value)
    output=[];notes=[]
    for row in rows:
        left=values(frame.at[row,a]);target=lookup if mode=='Anywhere in column B' else values(frame.at[row,b]);common=[key for key in left if key in target]
        status='No match' if not left or not target else ('Match' if (bool(common) if mode=='Anywhere in column B' else left.keys()==target.keys()) else ('Different' if mode=='Same row' else 'No match'))
        if result=='Status':value=status
        elif result=='Matching values':value='; '.join(target[key] for key in common) or 'No match'
        else:
            missing=[value for key,value in left.items() if key not in target]
            if mode=='Same row':missing += [value for key,value in target.items() if key not in left]
            value='; '.join(dict.fromkeys(missing)) or 'No match'
        output.append(value);notes.append(status+'; '+mode+'; A: '+a+'; B: '+b)
    return output,notes
