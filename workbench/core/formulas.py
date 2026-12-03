"""Bounded local formula language with lexical LET/LAMBDA, ranges and arrays."""
import re,math
import numpy as np
from .formula_core import Formula as Core,FormulaError,string,number,truth,call as scalar_call,FUNCTIONS as CORE_FUNCTIONS
FUNCTIONS=CORE_FUNCTIONS|{'LET','LAMBDA','SEQUENCE','FILTER','UNIQUE','SORT','MAP','BYROW','BYCOL','REDUCE','SCAN','INDEX','MATCH','XLOOKUP','VLOOKUP','HSTACK','VSTACK','TRANSPOSE','ROWS','COLUMNS','TAKE','DROP','TEXTSPLIT','COLUMN','RANGE','AVERAGE','COUNT','COUNTA','TEXT','OFFSETROW','COLVALUES'}
TOKEN=re.compile(r'\s*(?:("(?:[^"]|"")*")|(\[@\[[^\]]+\]\]|\[[^\]]+\])|(\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)|(\$?[A-Za-z_][A-Za-z_0-9.]*\$?\d*)|(<>|<=|>=|[=<>+*/^&(),;:%{}-]))')
LIMIT=100000
class CellError:
    def __init__(self,message):self.message=message
    def __str__(self):return '#ERROR'

def array(v):return isinstance(v,(np.ndarray,list,tuple))
def items(v):return np.asarray(v,dtype=object).ravel().tolist() if array(v) else [v]
def checked(v):
    if array(v) and np.asarray(v).size>LIMIT:raise FormulaError('Array exceeds 100,000 cells.')
    return v

def broadcast(fn,*values):
    if not any(array(v) for v in values):return fn(*values)
    arrays=np.broadcast_arrays(*[np.asarray(v,dtype=object) for v in values]);checked(arrays[0]);out=np.empty(arrays[0].shape,dtype=object)
    for index in np.ndindex(out.shape):
        try:out[index]=fn(*(a[index] for a in arrays))
        except (ValueError,TypeError,IndexError,ArithmeticError) as exc:out[index]=CellError(str(exc))
    return out

class LambdaValue:
    def __init__(self,names,body,formula,row,env):self.names=names;self.body=body;self.formula=formula;self.row=row;self.env=dict(env)
    def __call__(self,*args):
        if len(args)!=len(self.names):raise FormulaError('LAMBDA: argument count does not match its parameters.')
        return self.formula.eval_env(self.body,self.row,{**self.env,**dict(zip(self.names,args))})

class Formula(Core):
    def __init__(self,expression,columns,frame=None):
        self.frame=frame;self._env={};self._depth=0
        # The core parser uses the module tokenizer, so tokenize here without altering it.
        self.source=expression;self.columns=list(columns);self.tokens=[];self.fields=set();self.pos=0
        if len(expression)>16000:raise FormulaError('Formula exceeds 16,000 characters.')
        source=expression.strip().removeprefix('=');offset=0
        while offset<len(source):
            if not source[offset:].strip():break
            m=TOKEN.match(source,offset)
            if not m:raise FormulaError('Unsupported syntax near '+source[offset:offset+30]+'. For broader Excel syntax select Desktop Excel.')
            kind=next(i for i,v in enumerate(m.groups()) if v is not None);self.tokens.append((kind,m.group(kind+1)));offset=m.end()
        if not self.tokens:raise FormulaError('Enter a formula.')
        if len(self.tokens)>3000:raise FormulaError('Formula is too complex.')
        try:self.tree=self.parse();self._check(self.tree)
        except RecursionError as exc:raise FormulaError('Formula nesting is too deep.') from exc
        if self.pos!=len(self.tokens):raise FormulaError('Unexpected token '+self.tokens[self.pos][1])
    def cell(self,value):
        m=re.fullmatch(r'\$?([A-Za-z]+)\$?(\d+)',value)
        if not m:raise FormulaError('Expected a cell reference.')
        col=0
        for c in m[1].upper():col=col*26+ord(c)-64
        if not 1<=col<=len(self.columns):raise FormulaError('Column reference is outside the table: '+value)
        return self.columns[col-1],int(m[2])
    def parse(self,minimum=0):
        kind,value=self.pop()
        if value in ('+','-'):node=('unary',value,self.parse(5))
        elif value=='(':node=self.parse();self.expect(')')
        elif value=='{':
            rows=[[]]
            while self.peek()!='}':
                rows[-1].append(self.parse())
                if self.peek()==',':self.pop()
                elif self.peek()==';':self.pop();rows.append([])
                elif self.peek()!='}':raise FormulaError('Expected array separator.')
            self.expect('}')
            if len({len(r) for r in rows})!=1:raise FormulaError('Array rows must have equal widths.')
            node=('array',rows)
        elif kind==0:node=('literal',value[1:-1].replace('""','"'))
        elif kind==2:node=('literal',float(value) if any(c in value.lower() for c in '.e') else int(value))
        elif kind==1:node=self.field(value[3:-2] if value.startswith('[@[') else value[1:-1].removeprefix('@'))
        elif kind==3:
            upper=value.upper()
            if self.peek()=='(':
                self.pop();args=self.arguments();node=('call',upper,args)
            elif upper in ('TRUE','FALSE'):node=('literal',upper=='TRUE')
            elif re.fullmatch(r'\$?[A-Za-z]+\$?\d+',value):
                col,row=self.cell(value)
                if self.peek()==':':
                    self.pop();end_col,end_row=self.cell(self.pop()[1]);node=('range',col,row,end_col,end_row);self.fields.update(self.columns[self.columns.index(col):self.columns.index(end_col)+1]);node=(*node,not bool(re.search(r'\$[0-9]+$',value)),not bool(re.search(r'\$[0-9]+$',self.tokens[self.pos-1][1])))
                elif not re.search(r'\$[0-9]+$',value):
                    node=self.field(col) if row==2 else ('offset',col,row-2);self.fields.add(col)
                else:node=('range',col,row,col,row,False,False);self.fields.add(col)
            else:node=('name',upper)
        else:raise FormulaError('Unexpected token '+value)
        precedence={'=':1,'<>':1,'<':1,'>':1,'<=':1,'>=':1,'&':2,'+':3,'-':3,'*':4,'/':4,'^':6}
        while self.peek():
            op=self.peek()
            if op=='(':
                self.pop();node=('invoke',node,self.arguments());continue
            if op=='%':self.pop();node=('binary','/',node,('literal',100));continue
            level=precedence.get(op,0)
            if not level or level<minimum:break
            self.pop();node=('binary',op,node,self.parse(level if op=='^' else level+1))
        return node
    def arguments(self):
        args=[]
        if self.peek()!=')':
            while True:
                args.append(self.parse())
                if self.peek() not in (',',';'):break
                self.pop()
        self.expect(')');return args
    def _check(self,node,names=None):
        names=set(names or ());kind=node[0]
        if kind=='name':
            if node[1] not in names:raise FormulaError('Unknown formula variable: '+node[1])
        elif kind=='call':
            name,args=node[1:]
            if name not in FUNCTIONS and name not in names:raise FormulaError('Unsupported function: '+name+'. Select Desktop Excel for additional Excel functions.')
            if name=='LET':
                if len(args)<3 or len(args)%2!=1:raise FormulaError('LET needs name/value pairs followed by a result.')
                for i in range(0,len(args)-1,2):
                    if args[i][0]!='name':raise FormulaError('LET variable names must be identifiers, not cell addresses.')
                    self._check(args[i+1],names);names.add(args[i][1])
                self._check(args[-1],names);return
            if name=='LAMBDA':
                if not args or any(a[0]!='name' for a in args[:-1]):raise FormulaError('LAMBDA needs parameter names and a result expression.')
                if len(set(a[1] for a in args[:-1]))!=len(args)-1:raise FormulaError('LAMBDA parameter names must be distinct.')
                self._check(args[-1],names|{a[1] for a in args[:-1]});return
            for a in args:self._check(a,names)
            if name in CORE_FUNCTIONS:Core._check(self,('call',name,[('literal',0)]*len(args)))
        elif kind=='invoke':self._check(node[1],names);[self._check(a,names) for a in node[2]]
        elif kind=='array':
            for row in node[1]:
                for a in row:self._check(a,names)
        elif kind=='binary':self._check(node[2],names);self._check(node[3],names)
        elif kind=='unary':self._check(node[2],names)
    def canonical(self):
        def render(n):
            kind=n[0]
            if kind=='name':return n[1]
            if kind=='field':return '['+n[1]+']'
            if kind=='offset':return 'OFFSETROW(['+n[1]+'],'+str(n[2])+')'
            if kind=='range':
                cols=self.columns[self.columns.index(n[1]):self.columns.index(n[3])+1];flags=','+('TRUE' if n[5] else 'FALSE')+','+('TRUE' if n[6] else 'FALSE') if len(n)>5 else '';ranges=['RANGE(['+c+'],'+str(n[2])+',['+c+'],'+str(n[4])+flags+')' for c in cols]
                return ranges[0] if len(ranges)==1 else 'HSTACK('+','.join(ranges)+')'
            if kind=='array':return '{'+';'.join(','.join(render(a) for a in row) for row in n[1])+'}'
            if kind=='literal':return '"'+n[1].replace('"','""')+'"' if isinstance(n[1],str) else 'TRUE' if n[1] is True else 'FALSE' if n[1] is False else str(n[1])
            if kind=='unary':return '('+n[1]+render(n[2])+')'
            if kind=='binary':return '('+render(n[2])+n[1]+render(n[3])+')'
            if kind=='invoke':return render(n[1])+'('+','.join(render(a) for a in n[2])+')'
            return n[1]+'('+','.join(render(a) for a in n[2])+')'
        return '='+render(self.tree)
    def eval_env(self,node,row,env):
        old=self._env;self._env=env;self._depth+=1
        try:
            if self._depth>100:raise FormulaError('LAMBDA recursion limit reached.')
            return self._eval(node,row)
        finally:self._env=old;self._depth-=1
    def _range(self,start,r1,end,r2,relative_start=False,relative_end=False):
        if self.frame is None:raise FormulaError('Ranges require table context.')
        a=self.columns.index(start);b=self.columns.index(end);row=getattr(self._current_row,'name',0);position=self.frame.index.get_loc(row) if row in self.frame.index else 0
        if relative_start:r1+=position
        if relative_end:r2+=position
        if r1<1 or r2<r1 or b<a or r2>1048576:raise FormulaError('Range coordinates must be valid Excel cells and run forward.')
        if (r2-r1+1)*(b-a+1)>LIMIT:raise FormulaError('Range exceeds 100,000 cells.')
        columns=self.columns[a:b+1];result=np.asarray([[c if r==1 else self.frame.iloc[r-2][c] if 2<=r<=len(self.frame)+1 else '' for c in columns] for r in range(r1,r2+1)],dtype=object)
        return result[0,0] if result.size==1 else result
    def _eval(self,n,row):
        kind=n[0]
        if kind=='literal':return n[1]
        if kind=='field':return row[n[1]]
        if kind=='name':return self._env[n[1]]
        if kind=='offset':return self._offset(n[1],n[2],row)
        if kind=='range':
            if self.frame is None and n[2]==n[4]==2 and n[1]==n[3]:return row[n[1]]
            return self._range(*n[1:])
        if kind=='array':return checked(np.array([[self._eval(a,row) for a in r] for r in n[1]],dtype=object))
        if kind=='invoke':
            fn=self._eval(n[1],row)
            if not isinstance(fn,LambdaValue):raise FormulaError('Only a LAMBDA can be invoked.')
            return fn(*[self._eval(a,row) for a in n[2]])
        if kind=='unary':return broadcast(lambda v:number(v)*(1 if n[1]=='+' else -1),self._eval(n[2],row))
        if kind=='binary':
            a=self._eval(n[2],row);b=self._eval(n[3],row)
            def op(x,y):return Core._eval(self,('binary',n[1],('literal',x),('literal',y)),row)
            # Core re-enters self._eval, so evaluate scalar arithmetic directly.
            def scalar(x,y):
                if isinstance(x,CellError) or isinstance(y,CellError):raise FormulaError('An array input has an error.')
                operation=n[1]
                if operation=='&':return string(x)+string(y)
                if operation in ('=','<>','<','>','<=','>='):
                    if isinstance(x,str) and isinstance(y,str):x,y=x.casefold(),y.casefold()
                    else:
                        try:x,y=number(x),number(y)
                        except ValueError:x,y=string(x).casefold(),string(y).casefold()
                    return {'=':lambda:x==y,'<>':lambda:x!=y,'<':lambda:x<y,'>':lambda:x>y,'<=':lambda:x<=y,'>=':lambda:x>=y}[operation]()
                x,y=number(x),number(y)
                if operation=='^' and (abs(y)>100 or abs(x)>1e100):raise FormulaError('Exponent exceeds the supported limit.')
                return {'+':lambda:x+y,'-':lambda:x-y,'*':lambda:x*y,'/':lambda:x/y,'^':lambda:x**y}[operation]()
            return broadcast(scalar,a,b)
        name,args=n[1:]
        if name=='LET':
            env=dict(self._env)
            for i in range(0,len(args)-1,2):env[args[i][1]]=self.eval_env(args[i+1],row,env)
            return self.eval_env(args[-1],row,env)
        if name=='LAMBDA':return LambdaValue([a[1] for a in args[:-1]],args[-1],self,row,self._env)
        if name in self._env:
            fn=self._env[name]
            if not isinstance(fn,LambdaValue):raise FormulaError(name+' is not a LAMBDA.')
            return fn(*[self._eval(a,row) for a in args])
        if name=='COLUMN':
            if not args:return len(self.columns)+1
            arg=args[0]
            if arg[0]=='field':return self.columns.index(arg[1])+1
            if arg[0]=='range':return np.asarray([list(range(self.columns.index(arg[1])+1,self.columns.index(arg[3])+2))],dtype=object)
            raise FormulaError('COLUMN requires a cell or range reference.')
        if name=='COLVALUES':
            if len(args)!=1 or args[0][0]!='field':raise FormulaError('COLVALUES requires one named field, such as COLVALUES([Email]).')
            if self.frame is None:raise FormulaError('COLVALUES requires table context.')
            return checked(self.frame[args[0][1]].to_numpy(dtype=object).reshape(-1,1))
        if name=='OFFSETROW':
            if len(args)!=2 or args[0][0]!='field':raise FormulaError('Invalid saved relative reference.')
            return self._offset(args[0][1],int(self._eval(args[1],row)),row)
        if name=='RANGE':
            if len(args) not in (4,6) or args[0][0]!='field' or args[2][0]!='field':raise FormulaError('Invalid saved range.')
            return self._range(args[0][1],int(self._eval(args[1],row)),args[2][1],int(self._eval(args[3],row)),*(truth(self._eval(a,row)) for a in args[4:]))
        if name=='IF':
            condition=self._eval(args[0],row)
            if not array(condition):return self._eval(args[1],row) if truth(condition) else self._eval(args[2],row) if len(args)>2 else False
            return broadcast(lambda c,a,b:a if truth(c) else b,condition,self._eval(args[1],row),self._eval(args[2],row) if len(args)>2 else False)
        if name=='IFERROR':
            try:
                result=self._eval(args[0],row)
                if array(result):return broadcast(lambda value:self._eval(args[1],row) if isinstance(value,CellError) else value,result)
                return self._eval(args[1],row) if isinstance(result,CellError) else result
            except (ValueError,TypeError,IndexError,ArithmeticError):return self._eval(args[1],row)
        values=[self._eval(a,row) for a in args]
        return self.call_array(name,values)
    def _offset(self,col,offset,row):
        if self.frame is None:raise FormulaError('Relative references require table context.')
        key=getattr(row,'name',0);index=self.frame.index.get_loc(key) if key in self.frame.index else 0;target=index+offset
        return self.frame.iloc[target][col] if 0<=target<len(self.frame) else '' if target>=len(self.frame) else col if target==-1 else (_ for _ in ()).throw(FormulaError('Reference is before the worksheet.'))
    def call_array(self,name,v):
        flat=lambda x:items(x)
        if name=='SEQUENCE':
            rows=int(number(v[0]));cols=int(number(v[1])) if len(v)>1 else 1;start=number(v[2]) if len(v)>2 else 1;step=number(v[3]) if len(v)>3 else 1
            if rows<1 or cols<1 or rows*cols>LIMIT:raise FormulaError('SEQUENCE dimensions must be positive and at most 100,000 cells.')
            return (start+np.arange(rows*cols)*step).astype(object).reshape(rows,cols)
        if name in ('MAP','BYROW','BYCOL'):
            fn=v[-1]
            if not isinstance(fn,LambdaValue):raise FormulaError(name+' requires a LAMBDA as its last argument.')
            a=np.asarray(v[0],dtype=object)
            def scalar_result(*args):
                result=fn(*args)
                if array(result):
                    if np.asarray(result).size!=1:raise FormulaError(name+' LAMBDA must return one value per item.')
                    return np.asarray(result).ravel()[0]
                return result
            if name=='MAP':return broadcast(scalar_result,*v[:-1])
            a=np.atleast_2d(a);seq=a if name=='BYROW' else a.T
            return np.array([scalar_result(row) for row in seq],dtype=object).reshape(-1,1) if name=='BYROW' else np.array([scalar_result(row) for row in seq],dtype=object).reshape(1,-1)
        if name in ('REDUCE','SCAN'):
            acc=v[0];results=[]
            if not isinstance(v[2],LambdaValue):raise FormulaError(name+' requires a LAMBDA.')
            for value in flat(v[1]):acc=checked(v[2](acc,value));results.append(acc)
            return acc if name=='REDUCE' else np.asarray(results,dtype=object).reshape(np.asarray(v[1]).shape)
        if name=='FILTER':
            a=np.atleast_2d(np.asarray(v[0],dtype=object));mask=np.array([truth(x) for x in items(v[1])],dtype=bool)
            if len(mask)==len(a):result=a[mask]
            elif len(mask)==a.shape[1]:result=a[:,mask]
            else:raise FormulaError('FILTER dimensions do not match.')
            return result if result.size else v[2] if len(v)>2 else ''
        if name=='UNIQUE':
            a=np.atleast_2d(np.asarray(v[0],dtype=object));by_col=len(v)>1 and truth(v[1]);once=len(v)>2 and truth(v[2]);a=a.T if by_col else a;rows=[];seen={};keys=[]
            for row in a:
                key=tuple(('number',float(x)) if isinstance(x,(int,float)) and not isinstance(x,bool) else ('text',string(x).casefold()) for x in row);keys.append(key);seen[key]=seen.get(key,0)+1
            emitted=set()
            for key,row in zip(keys,a):
                if key not in emitted and (not once or seen[key]==1):emitted.add(key);rows.append(row)
            result=np.asarray(rows,dtype=object);return result.T if by_col else result
        if name=='SORT':
            a=np.atleast_2d(np.asarray(v[0],dtype=object));col=int(number(v[1]))-1 if len(v)>1 else 0;reverse=len(v)>2 and number(v[2])==-1;bycol=len(v)>3 and truth(v[3]);a=a.T if bycol else a
            if not 0<=col<a.shape[1]:raise FormulaError('SORT index is outside the array.')
            result=np.asarray(sorted(a.tolist(),key=lambda row:(0,float(row[col])) if isinstance(row[col],(int,float)) else (1,string(row[col]).casefold()),reverse=reverse),dtype=object);return result.T if bycol else result
        if name in ('ROWS','COLUMNS'):return np.atleast_2d(v[0]).shape[0 if name=='ROWS' else 1]
        if name=='TRANSPOSE':return np.atleast_2d(v[0]).T
        if name in ('HSTACK','VSTACK'):
            if sum(np.asarray(x).size for x in v)>LIMIT:raise FormulaError('Stack exceeds 100,000 cells.')
            return checked((np.hstack if name=='HSTACK' else np.vstack)([np.atleast_2d(x) for x in v]))
        if name in ('TAKE','DROP'):
            a=np.atleast_2d(v[0]);n=int(number(v[1]));return a[:n] if name=='TAKE' and n>0 else a[n:] if name=='TAKE' else a[n:] if n>0 else a[:n]
        if name=='INDEX':
            a=np.atleast_2d(v[0]);r=int(number(v[1]));c=int(number(v[2])) if len(v)>2 else 1
            if r<0 or c<0 or r>a.shape[0] or c>a.shape[1] or r==c==0:raise FormulaError('INDEX coordinates are outside the array.')
            return a[:,c-1:c] if r==0 else a[r-1:r,:] if c==0 else a[r-1,c-1]
        if name in ('XLOOKUP','MATCH','VLOOKUP'):
            if array(v[0]):
                shape=np.asarray(v[0]).shape;results=[self.call_array(name,[needle,*v[1:]]) for needle in items(v[0])];width=max(np.asarray(value).size for value in results)
                if width==1:return checked(np.asarray([np.asarray(value).ravel()[0] for value in results],dtype=object).reshape(shape))
                return checked(np.asarray([np.asarray(value).ravel().tolist() for value in results],dtype=object))
            if name=='MATCH' and (len(v)<3 or number(v[2])!=0):raise FormulaError('Local MATCH supports exact mode 0; use Desktop Excel for approximate modes.')
            if name=='VLOOKUP' and (len(v)<4 or truth(v[3])):raise FormulaError('Local VLOOKUP requires FALSE for exact matching; use Desktop Excel for approximate modes.')
            if name=='XLOOKUP' and len(v)>4 and number(v[4])!=0:raise FormulaError('Local XLOOKUP supports exact matching; use Desktop Excel for other modes.')
            if name=='XLOOKUP' and len(v)>5 and number(v[5]) not in (1,-1):raise FormulaError('Use Desktop Excel for binary XLOOKUP search modes.')
            needle=string(v[0]).casefold();source=np.atleast_2d(v[1]);lookup=flat(source[:,0] if name=='VLOOKUP' else v[1]);order=range(len(lookup)-1,-1,-1) if name=='XLOOKUP' and len(v)>5 and number(v[5])==-1 else range(len(lookup));index=next((i for i in order if string(lookup[i]).casefold()==needle),None)
            if index is None:
                if name=='XLOOKUP' and len(v)>3:return v[3]
                raise FormulaError('Lookup found no match.')
            if name=='MATCH':return index+1
            if name=='VLOOKUP':return source[index,int(number(v[2]))-1]
            return np.atleast_2d(v[2])[index,:] if np.atleast_2d(v[2]).shape[0]>1 else flat(v[2])[index]
        if name=='TEXTSPLIT':
            rows=string(v[0]).split(string(v[2])) if len(v)>2 else [string(v[0])];parts=[row.split(string(v[1])) for row in rows];width=max(map(len,parts));return np.array([r+['']*(width-len(r)) for r in parts],dtype=object)
        if name in ('SUM','MIN','MAX','AVERAGE','COUNT','COUNTA','AND','OR','CONCAT','CONCATENATE','TEXTJOIN'):
            if name=='TEXTJOIN':return string(v[0]).join(string(x) for a in v[2:] for x in flat(a) if not truth(v[1]) or string(x)!='')
            values=[x for a in v for x in flat(a)]
            if name=='COUNTA':return sum(string(x)!='' for x in values)
            if name in ('SUM','MIN','MAX','AVERAGE','COUNT') and any(array(a) for a in v):
                numeric=[]
                for x in values:
                    if string(x).strip()=='':continue
                    try:numeric.append(number(x))
                    except (ValueError,TypeError):continue
                if name=='COUNT':return len(numeric)
                if name=='AVERAGE':
                    if not numeric:raise FormulaError('AVERAGE found no numeric values.')
                    return sum(numeric)/len(numeric)
                return sum(numeric) if name=='SUM' else min(numeric) if name=='MIN' and numeric else max(numeric) if numeric else 0
            if name=='COUNT':return sum(isinstance(x,(int,float)) and not isinstance(x,bool) for x in values)
            if name=='AVERAGE':return sum(number(x) for x in values)/len(values)
            return scalar_call(name,values)
        if name=='TEXT':
            from .cell_formats import formatted
            return broadcast(lambda value,code:formatted(value,{'category':'Custom','code':string(code)}),*v)
        return broadcast(lambda *args:scalar_call(name,list(args)),*v)
    def evaluate(self,row):
        try:
            self._current_row=row;result=self._eval(self.tree,row)
            for value in items(result):
                if isinstance(value,(int,float)) and not math.isfinite(value):raise FormulaError('Result is not finite.')
            return checked(result)
        except (ValueError,TypeError,IndexError,ArithmeticError,KeyError) as exc:raise FormulaError(str(exc)) from exc
