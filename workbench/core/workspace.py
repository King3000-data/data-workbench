"""Independent local documents, safe transfers, and multi-sheet copy exports."""
from dataclasses import dataclass,field
from pathlib import Path
from copy import deepcopy
from itertools import chain
import math
import os
import re
import tempfile
import uuid
import pandas as pd
from .history import TableSession
from .files import data_only,read_table,fast_xlsx
from .text import text

@dataclass
class Document:
    label:str
    session:TableSession=field(default_factory=TableSession)
    id:str=field(default_factory=lambda:uuid.uuid4().hex)
    sources:set=field(default_factory=set)
    original_columns:set=field(default_factory=set)
    saved_revision:int=0
    page:int=0
    scroll_top:int=0
    selected_columns:list=field(default_factory=list)
    selected_rows:set=field(default_factory=set)
    events:list=field(default_factory=list)
    view:tuple=(0.0,0.0)
    origin:dict=field(default_factory=dict)
    base_frame:object=None
    minimized:bool=False
    pinned:list=field(default_factory=list)
    steps:list=field(default_factory=list)
    schema_seen:dict=field(default_factory=dict)
    @property
    def dirty(self):return self.session.revision!=self.saved_revision
    @property
    def readonly(self):return bool(self.origin.get('linked'))

class Workspace:
    def __init__(self):self.documents=[];self.active=None;self.protected_paths=set()
    def add(self,frame,label='Untitled',sources=(),origin=None):
        doc=Document(label=label);doc.session.reset(frame);doc.sources={str(Path(p).resolve()) for p in sources};doc.original_columns=set(doc.session.df);doc.base_frame=frame.copy(deep=True)
        doc.session.df.attrs['workbench_column_ids']={c:uuid.uuid4().hex for c in doc.session.df};doc.schema_seen=dict(doc.session.df.attrs['workbench_column_ids'])
        doc.origin=dict(origin or {});self.protected_paths.update(doc.sources);self.documents.append(doc);self.active=doc.id;return doc
    def get(self,id):return next(d for d in self.documents if d.id==id)
    def activate(self,id):
        doc=self.get(id);doc.minimized=False;self.active=id;return doc
    def minimize(self,id):
        self.get(id).minimized=True
        if self.active==id:self.active=next((d.id for d in self.documents if not d.minimized),None)
    def close(self,id):
        self.documents=[d for d in self.documents if d.id!=id]
        if self.active==id:self.active=next((d.id for d in self.documents if not d.minimized),None)
    def refresh_link(self,id):
        doc=self.get(id)
        if not doc.readonly:raise ValueError('This table is an editable copy, not a linked source.')
        origin=doc.origin;frame=read_table(origin['path'],origin.get('sheet'),origin.get('encoding','Auto (BOM / UTF-8)'))
        doc.session.reset(frame);doc.base_frame=frame.copy(deep=True);doc.saved_revision=0;doc.selected_rows.clear();doc.selected_columns=[];doc.page=0;doc.original_columns=set(frame);return doc


def transfer(source,target,columns=None,rows=None,mode='columns'):
    source=data_only(source);columns=list(columns) if columns is not None else list(source)
    if not columns or any(c not in source for c in columns):raise ValueError('Choose valid columns to copy.')
    incoming=source.loc[rows,columns].reset_index(drop=True) if rows is not None else source[columns].reset_index(drop=True)
    incoming.attrs={'workbench_numeric_columns':[c for c in source.attrs.get('workbench_numeric_columns',[]) if c in columns]}
    if mode=='replace':return incoming.copy()
    clean=data_only(target)
    if mode=='append':
        if set(incoming)!=set(clean):raise ValueError('Appending rows requires the same column names in both tables.')
        out=pd.concat([clean,incoming[clean.columns]],ignore_index=True);out.attrs={'workbench_numeric_columns':[c for c in clean if c in clean.attrs.get('workbench_numeric_columns',[]) and c in incoming.attrs.get('workbench_numeric_columns',[])]};return out
    if mode!='columns':raise ValueError('Unknown copy mode.')
    if len(clean) not in (0,len(incoming)):raise ValueError('Column copying uses row order and requires equal row counts. Use a key-based join for different tables.')
    if set(columns)&set(clean):raise ValueError('Destination already contains: '+', '.join(sorted(set(columns)&set(clean)))+'. Rename columns first or choose a new table.')
    out=clean.reindex(range(len(incoming))).copy()
    for c in incoming:out[c]=incoming[c].values
    out.attrs['workbench_numeric_columns']=list(dict.fromkeys([*clean.attrs.get('workbench_numeric_columns',[]),*incoming.attrs.get('workbench_numeric_columns',[])]))
    return out


def write_workbook(tables,destination,inputs=()):
    """Atomic, reviewed-data-only XLSX. Never overwrites a source or alias."""
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Font,PatternFill
    from openpyxl.utils import get_column_letter
    dest=Path(destination).resolve();protected={Path(p).resolve() for p in inputs}
    if dest.suffix.lower()!='.xlsx':raise ValueError('Use .xlsx for a multiple-sheet workbook.')
    if dest in protected or (dest.exists() and any(p.exists() and os.path.samefile(p,dest) for p in protected)):raise ValueError('Source files cannot be overwritten.')
    if not tables:raise ValueError('Choose at least one table.')
    prepared=[];names=set()
    for label,frame in tables:
        if not label or len(label)>31 or re.search(r'[\\/*?:\[\]]',label) or label.startswith("'") or label.endswith("'"):raise ValueError('Sheet names must be 1–31 characters without Excel-reserved characters.')
        if label.casefold() in names:raise ValueError('Sheet names must be unique (case-insensitive).')
        names.add(label.casefold());clean=data_only(frame)
        if len(clean)>1048575 or len(clean.columns)>16384:raise ValueError('A table exceeds Excel worksheet limits.')
        if any(len(str(c))>32767 or clean[c].map(lambda v:len(text(v))).gt(32767).any() for c in clean):raise ValueError('A value exceeds the Excel cell text limit.')
        # openpyxl forbids these controls; validate before starting streaming worksheets.
        if any(re.search(r'[\x00-\x08\x0b-\x0c\x0e-\x1f]',str(c)) for c in clean):raise ValueError('Remove invalid control characters from headings before exporting Excel.')
        if any(clean[c].map(text).map(lambda v:bool(re.search(r'[\x00-\x08\x0b-\x0c\x0e-\x1f]',v))).any() for c in clean):raise ValueError('Remove invalid control characters before exporting Excel.')
        prepared.append((label,clean))
    fd,tmp=tempfile.mkstemp(dir=dest.parent,suffix='.xlsx');os.close(fd)
    try:
        if fast_xlsx(prepared,tmp):
            os.replace(tmp,dest);return str(dest)
        book=Workbook(write_only=True)
        for label,frame in prepared:
            ws=book.create_sheet(label);ws.freeze_panes='A2'
            for i,row in enumerate(chain([list(frame)],frame.itertuples(index=False,name=None))):
                cells=[]
                for j,value in enumerate(row):
                    cell=WriteOnlyCell(ws,value=text(value));cell.data_type='s'
                    if i and frame.columns[j] in frame.attrs.get('workbench_numeric_columns',[]):
                        try:
                            numeric=float(value)
                            if math.isfinite(numeric):cell.value=int(numeric) if numeric.is_integer() else numeric;cell.data_type='n'
                        except (ValueError,TypeError):pass
                    if i and frame.attrs.get('workbench_formats'):
                        from .cell_formats import export_cell
                        export_cell(cell,frame,frame.index[i-1],frame.columns[j])
                    if not i:cell.font=Font(bold=True,color='FFFFFF');cell.fill=PatternFill('solid',fgColor='10243C')
                    cells.append(cell)
                ws.append(cells)
            ws.auto_filter.ref=f'A1:{get_column_letter(len(frame.columns))}{len(frame)+1}'
        book.save(tmp);os.replace(tmp,dest)
    finally:
        if Path(tmp).exists():Path(tmp).unlink()
    return str(dest)
