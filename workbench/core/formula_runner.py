"""Transactional scalar and spill formula application."""
import pandas as pd
import numpy as np
from .formulas import Formula,FormulaError,array,CellError
from .files import data_only
from .ids import check_output,diagnostic

def calculate(frame,work,out,params,rows,refs):
    expression=params.get('formula','');engine=params.get('engine','Local');spill=params.get('mode','Each row')=='Spill array';output=params.get('output','Calculated');replace=params.get('replace',False)
    if spill and rows is not None:raise ValueError('Spill arrays require Entire table scope.')
    source_expression=expression
    if engine=='Auto' and params.get('native_bindings'):
        from .excel_native import rebind_native
        expression=rebind_native(expression,params['native_bindings'],list(data_only(frame)))
    formula=None
    if engine!='Desktop Excel':
        try:formula=Formula(expression,list(data_only(frame)),data_only(frame))
        except FormulaError:
            if engine!='Auto':raise
    if formula is None:
        from .excel_native import evaluate_excel,native_fields
        matrix=evaluate_excel(data_only(frame),source_expression,{k:data_only(v) for k,v in refs.items()},spill,params.get('native_bindings'))
        fields=native_fields(source_expression,list(data_only(frame)),params.get('native_bindings'))
    elif spill:
        value=formula.evaluate(work.iloc[0] if len(work) else {});matrix=np.asarray(value,dtype=object)
        if matrix.ndim==0:matrix=matrix.reshape(1,1)
        elif matrix.ndim==1:matrix=matrix.reshape(-1,1)
        if matrix.ndim!=2:raise ValueError('Spill result must have at most two dimensions.')
        matrix=matrix.tolist();fields=list(formula.fields)
    else:
        matrix=[];fields=list(formula.fields)
        for index,row in work.iterrows():
            try:
                value=formula.evaluate(row)
                if array(value):
                    values=np.asarray(value,dtype=object)
                    if values.size!=1:raise FormulaError('Array result: choose Spill array mode, or aggregate it with SUM / TEXTJOIN.')
                    value=values.ravel()[0]
                matrix.append([value])
            except FormulaError as exc:matrix.append([CellError(str(exc))])
    if engine=='Auto' and formula is not None and not spill and any(isinstance(line[0],CellError) and 'desktop excel' in line[0].message.lower() for line in matrix):
        from .excel_native import evaluate_excel,native_fields
        matrix=evaluate_excel(data_only(frame),source_expression,{k:data_only(v) for k,v in refs.items()},spill,params.get('native_bindings'));fields=native_fields(source_expression,list(data_only(frame)),params.get('native_bindings'));formula=None
    if not spill and rows is not None and formula is None:matrix=[matrix[frame.index.get_loc(i)] for i in work.index]
    if not matrix:matrix=[];width=1
    else:width=len(matrix[0])
    if not spill and width!=1:raise ValueError('Choose Spill array for a multi-column result.')
    names=params.get('outputs') or ([output] if width==1 else [output+' '+str(i+1) for i in range(width)])
    if len(names)!=width or len(set(names))!=len(names):raise ValueError('Provide one unique output name for each spill column.')
    for name in names:check_output(out,name,fields,replace)
    if spill and len(matrix)>len(out):
        attrs=out.attrs.copy();out=pd.concat([out,pd.DataFrame('',index=range(len(matrix)-len(out)),columns=out.columns)],ignore_index=True);out.attrs=attrs
    for col,name in enumerate(names):
        values=[];notes=[]
        for line in matrix:
            value=line[col];error=isinstance(value,CellError) or isinstance(value,str) and value.startswith(('#REF!','#NAME?','#SPILL!','#VALUE!','#DIV/0!'))
            values.append('#ERROR' if isinstance(value,CellError) else '' if value is None else value);notes.append('CHECK FORMULA: '+(value.message if isinstance(value,CellError) else str(value)) if error else 'Calculated')
        if spill:values+=['']*(len(out)-len(values));notes+=['Outside spill']*(len(out)-len(notes))
        out[name]=values;diagnostic(out,name+' • Formula review',notes)
        out.attrs['workbench_numeric_columns']=[c for c in out.attrs.get('workbench_numeric_columns',[]) if c!=name]+([name] if all(isinstance(v,(int,float)) and not isinstance(v,bool) for v in values if v!='') else [])
    return out
