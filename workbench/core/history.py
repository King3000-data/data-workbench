"""In-memory editable table with transactional history; no file I/O."""
from copy import deepcopy
from uuid import uuid4
import pandas as pd

class TableSession:
    def __init__(self):
        self.df=None;self.undo_stack=[];self.redo_stack=[];self.filters={};self.query='';self.revision=0;self.limit=30;self.memory_limit=256*1024*1024
    def snapshot(self):return (self.df.copy(deep=True),deepcopy(self.filters),self.query)
    def reset(self,df):
        candidate=df.copy(deep=True).reset_index(drop=True);candidate.columns=candidate.columns.map(str)
        if candidate.columns.duplicated().any():raise ValueError('Column names must be unique.')
        self.df=candidate;self.undo_stack=[];self.redo_stack=[];self.filters={};self.query='';self.revision=0
    def _trim(self):
        total=0;keep=[]
        for state in reversed(self.undo_stack):
            size=int(state[0].memory_usage(deep=True).sum())
            if keep and (len(keep)>=self.limit or total+size>self.memory_limit):break
            keep.append(state);total+=size
        self.undo_stack=list(reversed(keep))
    def commit(self,df,filters=None):
        if self.df is None:self.reset(df);return
        candidate=df.copy(deep=True)
        if 'workbench_row_ids' in self.df.attrs:
            ids=candidate.attrs.get('workbench_row_ids',[])
            if len(ids)==len(self.df) and not candidate.index.equals(self.df.index):candidate.attrs['workbench_row_ids']=[ids[self.df.index.get_loc(i)] if i in self.df.index else uuid4().hex for i in candidate.index]
            elif len(ids)!=len(candidate):candidate.attrs['workbench_row_ids']=[uuid4().hex for _ in range(len(candidate))]
        candidate=candidate.reset_index(drop=True);candidate.columns=candidate.columns.map(str)
        if candidate.columns.duplicated().any():raise ValueError('Column names must be unique.')
        if 'workbench_column_ids' in self.df.attrs:
            known=candidate.attrs.get('workbench_column_ids',self.df.attrs['workbench_column_ids'])
            candidate.attrs['workbench_column_ids']={c:known.get(c,uuid4().hex) for c in candidate}
        if 'workbench_formats' in candidate.attrs:
            formats=deepcopy(candidate.attrs['workbench_formats']);formats['columns']={c:v for c,v in formats.get('columns',{}).items() if c in candidate};ids=set(candidate.attrs.get('workbench_row_ids',[]));formats['cells']={id:{c:v for c,v in fields.items() if c in candidate} for id,fields in formats.get('cells',{}).items() if id in ids};candidate.attrs['workbench_formats']=formats
        if candidate.equals(self.df) and candidate.attrs==self.df.attrs:return
        self.undo_stack.append(self.snapshot());self.redo_stack=[];self._trim();self.df=candidate
        self.filters={c:spec for c,spec in (self.filters if filters is None else filters).items() if c in self.df};self.revision+=1
    def undo(self):
        if not self.undo_stack:return False
        self.redo_stack.append(self.snapshot());self.df,self.filters,self.query=self.undo_stack.pop();self.revision+=1;return True
    def redo(self):
        if not self.redo_stack:return False
        self.undo_stack.append(self.snapshot());self.df,self.filters,self.query=self.redo_stack.pop();self._trim();self.revision+=1;return True
    @staticmethod
    def invalidate_checks(frame):
        # Keys and duplicate counts may depend on other rows: invalidate the whole check.
        for col in frame.attrs.get('workbench_review_columns',[]):
            if col in frame:
                frame[col]='RECHECK: working data changed; reapply the tool to refresh this check'
        return frame
    def set_cells(self,rows,columns,value):
        if not rows or not columns:raise ValueError('Select rows and columns first.')
        out=self.df.copy();out=out.astype({c:object for c in columns});out.loc[list(rows),list(columns)]=value
        if out.equals(self.df):return
        self.commit(self.invalidate_checks(out))
    def delete_rows(self,rows):
        if not rows:raise ValueError('Select rows first.')
        self.commit(self.invalidate_checks(self.df.drop(index=list(rows))))
    def delete_columns(self,columns):
        if not columns:raise ValueError('Select columns first.')
        self.commit(self.invalidate_checks(self.df.drop(columns=list(columns))))
    def rename(self,mapping):
        if any(not str(v).strip() for v in mapping.values()):raise ValueError('Column names cannot be blank.')
        if any(c not in self.df for c in mapping):raise ValueError('A selected column is no longer available.')
        mapping=dict(mapping)
        # Only generated diagnostics follow an owning data heading; user columns remain data.
        for col in self.df.attrs.get('workbench_review_columns',[]):
            if col in mapping:continue
            for source,target in list(mapping.items()):
                if col.startswith(source+' • '):mapping[col]=target+col[len(source):];break
        out=self.df.rename(columns=mapping)
        if 'workbench_column_ids' in out.attrs:out.attrs['workbench_column_ids']={mapping.get(c,c):id for c,id in self.df.attrs['workbench_column_ids'].items()}
        if 'workbench_formats' in out.attrs:
            formats=deepcopy(out.attrs['workbench_formats']);formats['columns']={mapping.get(c,c):v for c,v in formats.get('columns',{}).items()};formats['cells']={id:{mapping.get(c,c):v for c,v in fields.items()} for id,fields in formats.get('cells',{}).items()};out.attrs['workbench_formats']=formats
        if 'workbench_steps' in out.attrs:
            from .schema import rebind_steps
            out.attrs['workbench_steps']=rebind_steps(out.attrs['workbench_steps'],mapping)
        out.attrs['workbench_review_columns']=[mapping.get(c,c) for c in self.df.attrs.get('workbench_review_columns',[])]
        if 'workbench_numeric_columns' in self.df.attrs:out.attrs['workbench_numeric_columns']=[mapping.get(c,c) for c in self.df.attrs['workbench_numeric_columns']]
        if out.columns.duplicated().any():raise ValueError('Column names must be unique.')
        self.commit(out,{mapping.get(c,c):spec for c,spec in self.filters.items()})
    def move(self,columns,target):
        selected=[c for c in self.df if c in columns]
        if not selected or target in selected:return
        remaining=[c for c in self.df if c not in selected];index=remaining.index(target) if target in remaining else len(remaining)
        self.commit(self.df[remaining[:index]+selected+remaining[index:]])
    def visible(self):
        if self.df is None:return []
        mask=pd.Series(True,index=self.df.index)
        hidden=set(self.df.attrs.get('workbench_review_columns',[]))
        if self.query:
            mask[:]=False
            for c in self.df:
                if c in hidden:continue
                mask|=self.df[c].fillna('').astype(str).str.contains(self.query,regex=False,case=False)
        for c,spec in self.filters.items():
            if c not in self.df or c in hidden:continue
            values=self.df[c].fillna('').astype(str);mode=spec['mode'];value=spec.get('value','')
            if mode=='values':part=values.isin(spec['values'])
            elif mode in ('date_values','date_between','date_before','date_after','date_year','date_month'):
                from .cell_formats import date_predicate
                part=values.map(date_predicate(spec))
            elif mode=='blank':part=values.str.strip().eq('')
            elif mode=='not blank':part=values.str.strip().ne('')
            elif mode in ['contains','does not contain']:
                part=values.str.contains(value,regex=False,case=False)
                if mode=='does not contain':part=~part
            elif mode=='equals':part=values.str.casefold().eq(value.casefold())
            else:
                try:threshold=float(value)
                except ValueError:raise ValueError('Enter a number for this filter.')
                numeric=pd.to_numeric(values,errors='coerce')
                part={'>':numeric.gt,'>=':numeric.ge,'<':numeric.lt,'<=':numeric.le}[mode](threshold)
            mask&=part
        return self.df.index[mask].tolist()
