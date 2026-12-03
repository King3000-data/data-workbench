"""Versioned, local, data-free recipe storage."""
from copy import deepcopy
from pathlib import Path
import json
import os
import tempfile
from .operations import TOOLS,remap_steps
from .extended_tools import main_bindings
from .field_refs import names as formula_names

FORMAT='data-workbench-tools'

def validate_recipe(recipe):
    if not isinstance(recipe,dict) or not isinstance(recipe.get('steps'),list):raise ValueError('Invalid workflow: expected a steps list.')
    if not isinstance(recipe.get('name'),str) or not recipe.get('name','').strip():raise ValueError('Name this tool or workflow.')
    if 'category' in recipe and (not isinstance(recipe['category'],str) or not 1<=len(recipe['category'].strip())<=40):raise ValueError('Use a category name with 1–40 characters.')
    if len(recipe['name'])>80:raise ValueError('Tool names can contain at most 80 characters.')
    if len(recipe['steps'])>200:raise ValueError('A workflow can contain at most 200 steps.')
    for step in recipe['steps']:
        if not isinstance(step,dict) or (step.get('operation') not in TOOLS.values() and not str(step.get('operation','')).startswith('plugin_')):raise ValueError('Workflow contains an unsupported tool.')
        if not isinstance(step.get('columns',[]),list) or not all(isinstance(c,str) for c in step.get('columns',[])):raise ValueError('Invalid workflow column list.')
        if not isinstance(step.get('params',{}),dict):raise ValueError('Invalid workflow settings.')
        if not isinstance(step.get('references',[]),list):raise ValueError('Invalid reference mappings.')
        for ref in step.get('references',[]):
            if not isinstance(ref,dict) or not isinstance(ref.get('alias'),str):raise ValueError('Invalid reference alias.')
    # Force a JSON roundtrip: no DataFrames, source contents, or executable objects.
    return json.loads(json.dumps(recipe))

def input_fields(steps):
    required=[];produced=set()
    for s in steps:
        if not s.get('enabled',True):continue
        p=s.get('params',{});fields=[*s.get('columns',[]),*main_bindings(s)]
        for ref in s.get('references',[]):fields+=ref.get('left',[])
        if s['operation']=='formula':
            import re
            fields+=formula_names(p.get('formula',''))
        if s['operation'] in ('group','pivot'):fields+=[p[k] for k in ('value','pivot') if p.get(k)]
        for c in fields:
            if c not in produced and c not in required:required.append(c)
        for ref in s.get('references',[]):
            for dest in ref.get('destinations',{}).values():
                produced.add(dest)
        if p.get('output'):produced.add(p['output'])
        produced.update(p.get('outputs',[]));produced.update(p.get('route_destinations',{}).values())
        if s['operation']=='join':
            for ref in s.get('references',[]):produced.update(p.get('output_names',{}).get(c,p.get('prefix','Reference ')+c) for c in ref.get('values',[]))
    return required

def bind_recipe(recipe,mapping):
    recipe=validate_recipe(recipe);fields=input_fields(recipe['steps'])
    targets=[mapping.get(c,c) for c in fields]
    if len(targets)!=len(set(targets)):raise ValueError('Map each required field to a distinct input column.')
    out=deepcopy(recipe);out['steps']=remap_steps(recipe['steps'],mapping);return out

class RecipeStore:
    def __init__(self,path):self.path=Path(path)
    def read(self):
        if not self.path.exists():return {'format':FORMAT,'version':1,'recipes':[],'automatic':None}
        data=json.loads(self.path.read_text(encoding='utf-8'))
        if data.get('format')!=FORMAT or data.get('version')!=1:raise ValueError('Unsupported saved tools format.')
        GROUPS=['My tools']
        data.setdefault('categories',[]);data.setdefault('placements',{})
        for recipe in data.get('recipes',[]):
            validate_recipe(recipe);cat=recipe.get('category','My tools')
            if cat not in [*GROUPS,'My tools',*data['categories']]:data['categories'].append(cat)
        return data
    def write(self,data):
        self.path.parent.mkdir(parents=True,exist_ok=True);fd,tmp=tempfile.mkstemp(dir=self.path.parent,suffix='.json');os.close(fd)
        try:Path(tmp).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8');os.replace(tmp,self.path)
        finally:Path(tmp).unlink(missing_ok=True)
    def save(self,recipe):
        recipe=validate_recipe(recipe);data=self.read();data['recipes']=[r for r in data['recipes'] if r['name'].casefold()!=recipe['name'].casefold()]+[recipe];self.write(data)
    def remove(self,name):
        data=self.read();data.setdefault('placements',{}).pop('recipe:'+name,None);data['recipes']=[r for r in data['recipes'] if r['name']!=name]
        if data.get('automatic')==name:data['automatic']=None
        self.write(data)
    def automatic(self,name):
        data=self.read()
        if name is not None and name not in [r['name'] for r in data['recipes']]:raise ValueError('Choose an existing workflow.')
        data['automatic']=name;self.write(data)


def write_recipe(recipe,destination,inputs=()):
    recipe=validate_recipe(recipe);dest=Path(destination).resolve();protected={Path(p).resolve() for p in inputs}
    if dest.suffix.lower()!='.json':raise ValueError('Save recipes as .json files.')
    if dest in protected or (dest.exists() and any(p.exists() and os.path.samefile(dest,p) for p in protected)):raise ValueError('Source files cannot be overwritten.')
    fd,tmp=tempfile.mkstemp(dir=dest.parent,suffix='.json');os.close(fd)
    try:
        Path(tmp).write_text(json.dumps({'format':'data-workbench-recipe','version':1,'recipe':recipe},indent=2,ensure_ascii=False),encoding='utf-8');os.replace(tmp,dest)
    finally:Path(tmp).unlink(missing_ok=True)
    return str(dest)

# Ribbon layout is separate from immutable built-in operation definitions.
def _categories(self):
    GROUPS=[]
    data=self.read();return list(dict.fromkeys([*GROUPS,'My tools',*data.get('categories',[])]))
def _add_category(self,name):
    name=str(name).strip()
    if not name or len(name)>40:raise ValueError('Use a category name with 1–40 characters.')
    if any(c.casefold()==name.casefold() for c in self.categories()):raise ValueError('That category already exists.')
    data=self.read();data.setdefault('categories',[]).append(name);self.write(data)
def _place(self,item,category):
    if category not in self.categories():raise ValueError('Choose an existing category.')
    if item.startswith('builtin:'):
        if item[8:] not in TOOLS.values() and not item[8:].startswith('plugin_'):raise ValueError('Unknown built-in tool.')
    elif not item.startswith('recipe:') or not any(r['name']==item[7:] for r in self.read()['recipes']):raise ValueError('Unknown custom tool.')
    data=self.read();data.setdefault('placements',{})[item]=category;self.write(data)
def _rename_category(self,old,new):
    data=self.read()
    if old not in data.get('categories',[]):raise ValueError('Only categories you created can be renamed.')
    if not new.strip() or len(new.strip())>40 or any(c.casefold()==new.strip().casefold() for c in self.categories() if c!=old):raise ValueError('Choose a unique category name.')
    new=new.strip();data['categories']=[new if c==old else c for c in data['categories']];data['placements']={key:new if cat==old else cat for key,cat in data.get('placements',{}).items()}
    for recipe in data['recipes']:
        if recipe.get('category')==old:recipe['category']=new
    self.write(data)
def _delete_category(self,name,destination='My tools'):
    data=self.read()
    if name not in data.get('categories',[]):raise ValueError('Only categories you created can be deleted.')
    if destination==name or destination not in self.categories():raise ValueError('Choose a different destination category.')
    data['categories'].remove(name);data['placements']={key:destination if cat==name else cat for key,cat in data.get('placements',{}).items()}
    for recipe in data['recipes']:
        if recipe.get('category')==name:recipe['category']=destination
    self.write(data)
def _edit_custom(self,id,recipe):
    if not id.startswith('recipe:'):raise ValueError('Built-in tools cannot be edited or deleted. Create a custom copy instead.')
    old=id[7:];data=self.read();found=next((r for r in data['recipes'] if r['name']==old),None)
    if found is None:raise ValueError('The custom tool no longer exists.')
    recipe=validate_recipe(recipe)
    if any(r['name'].casefold()==recipe['name'].casefold() and r['name']!=old for r in data['recipes']):raise ValueError('That custom tool name already exists.')
    data['recipes']=[recipe if r['name']==old else r for r in data['recipes']]
    if data.get('automatic')==old:data['automatic']=recipe['name']
    placements=data.setdefault('placements',{})
    if id in placements:placements['recipe:'+recipe['name']]=placements.pop(id)
    self.write(data)
def _delete_custom(self,id):
    if not id.startswith('recipe:'):raise ValueError('Built-in tools cannot be edited or deleted.')
    self.remove(id[7:]);data=self.read();data.setdefault('placements',{}).pop(id,None);self.write(data)
RecipeStore.categories=_categories
RecipeStore.add_category=_add_category
RecipeStore.place=_place
RecipeStore.rename_category=_rename_category
RecipeStore.delete_category=_delete_category
RecipeStore.edit_custom=_edit_custom
RecipeStore.delete_custom=_delete_custom
