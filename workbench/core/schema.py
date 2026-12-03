"""Column identity and non-destructive rebinding of working tool settings."""
from copy import deepcopy
import re
from .operations import remap_steps
from .field_refs import rebind as rebind_expression

IDS='workbench_column_ids'

def changes(before,after):
    names={id:name for name,id in after.items()}
    renamed={name:names[id] for name,id in before.items() if id in names and names[id]!=name}
    removed={name for name,id in before.items() if id not in names}
    return renamed,removed

def expression(value,mapping):
    return rebind_expression(value,mapping)

def rebind_steps(steps,mapping,reference=None):
    result=deepcopy(steps) if reference else remap_steps(steps,mapping)
    for s in result:
        p=s.setdefault('params',{})
        if reference:
            for ref in s.get('references',[]):
                if ref.get('alias')!=reference:continue
                ref['right']=[mapping.get(c,c) for c in ref.get('right',[])];ref['values']=[mapping.get(c,c) for c in ref.get('values',[])]
                if 'record_mapping' in ref:ref['record_mapping']={role:[mapping.get(c,c) for c in fields] for role,fields in ref['record_mapping'].items()}
                if 'identity_mapping' in ref:ref['identity_mapping']={role:mapping.get(c,c) for role,c in ref['identity_mapping'].items()}
                if 'destinations' in ref:ref['destinations']={mapping.get(c,c):dest for c,dest in ref['destinations'].items()}
                if 'output_names' in p:p['output_names']={mapping.get(c,c):v for c,v in p['output_names'].items()}
                if 'compare_pairs' in p:p['compare_pairs']=[[a,mapping.get(b,b)] for a,b in p['compare_pairs']]
        else:
            if 'output' in p:p['output']=mapping.get(p['output'],p['output'])
            if 'outputs' in p:p['outputs']=[mapping.get(c,c) for c in p['outputs']]
            if 'output_names' in p:p['output_names']={c:mapping.get(v,v) for c,v in p['output_names'].items()}
    return result
