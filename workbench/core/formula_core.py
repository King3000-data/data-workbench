"""Small, local Excel-style row expression interpreter. Never executes Python."""
import math
import re
from datetime import datetime
from decimal import Decimal,ROUND_HALF_UP,localcontext
from .text import text, capitalize_name

FUNCTIONS = {'IF','IFERROR','AND','OR','NOT','CONCAT','CONCATENATE','TEXTJOIN','LEFT','RIGHT','MID','LEN','TRIM','LOWER','UPPER','PROPER','SUBSTITUTE','TEXTBEFORE','TEXTAFTER','FIND','SEARCH','ISNUMBER','ISBLANK','VALUE','ROUND','ABS','SUM','MIN','MAX','DATE','YEAR','MONTH','DAY'}
TOKEN = re.compile(r'\s*(?:("(?:[^"]|"")*")|(\[@\[[^\]]+\]\]|\[[^\]]+\])|(\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)|(\$?[A-Za-z_][A-Za-z_0-9.]*\$?\d*)|(<>|<=|>=|[=<>+*/^&(),;:%-]))')

class FormulaError(ValueError):pass

class Formula:
    def __init__(self, expression, columns):
        if len(expression)>8000:raise FormulaError('Formula is too long (maximum 8,000 characters).')
        self.source=expression;self.columns=list(columns);self.tokens=[];self.fields=set();self.pos=0
        source=expression.strip().removeprefix('=');offset=0
        while offset<len(source):
            m=TOKEN.match(source,offset)
            if not m:raise FormulaError('Unsupported syntax near '+source[offset:offset+30])
            kind=next(i for i,v in enumerate(m.groups()) if v is not None);self.tokens.append((kind,m.group(kind+1)));offset=m.end()
        if not self.tokens:raise FormulaError('Enter a formula.')
        if len(self.tokens)>1200:raise FormulaError('Formula is too complex.')
        try:self.tree=self.parse()
        except RecursionError as exc:raise FormulaError('Formula nesting is too deep.') from exc
        if self.pos!=len(self.tokens):raise FormulaError('Unexpected token '+self.tokens[self.pos][1])
        self._check(self.tree)
    def peek(self):return self.tokens[self.pos][1] if self.pos<len(self.tokens) else ''
    def pop(self):
        if self.pos>=len(self.tokens):raise FormulaError('Formula ended unexpectedly.')
        token=self.tokens[self.pos];self.pos+=1;return token
    def expect(self,value):
        if self.pop()[1]!=value:raise FormulaError('Expected '+value)
    def parse(self,minimum=0):
        kind,value=self.pop()
        if value in ('+','-'):node=('unary',value,self.parse(5))
        elif value=='(':node=self.parse();self.expect(')')
        elif kind==0:node=('literal',value[1:-1].replace('""','"'))
        elif kind==2:node=('literal',float(value) if any(c in value.lower() for c in '.e') else int(value))
        elif kind==1:
            field=value[3:-2] if value.startswith('[@[') else value[1:-1].removeprefix('@');node=self.field(field)
        elif kind==3:
            upper=value.upper()
            if self.peek()=='(':
                self.pop();args=[]
                if self.peek()!=')':
                    while True:
                        args.append(self.parse())
                        if self.peek() not in (',',';'):break
                        self.pop()
                self.expect(')');node=('call',upper,args)
            elif upper in ('TRUE','FALSE'):node=('literal',upper=='TRUE')
            else:
                match=re.fullmatch(r'\$?([A-Za-z]+)\$?(\d+)',value)
                if not match:raise FormulaError('Use [Column name] for a field, or a supported function: '+value)
                if match[2]!='2':raise FormulaError('Only same-row references such as A2 are supported. Use [Column name] for reusable tools.')
                index=0
                for c in match[1].upper():index=index*26+ord(c)-64
                if index>len(self.columns):raise FormulaError('Column reference is outside the table: '+value)
                node=self.field(self.columns[index-1])
        else:raise FormulaError('Unexpected token '+value)
        precedence={'=':1,'<>':1,'<':1,'>':1,'<=':1,'>=':1,'&':2,'+':3,'-':3,'*':4,'/':4,'^':6}
        while self.peek():
            op=self.peek()
            if op=='%':self.pop();node=('binary','/',node,('literal',100));continue
            level=precedence.get(op,0)
            if not level or level<minimum:break
            self.pop();node=('binary',op,node,self.parse(level if op=='^' else level+1))
        return node
    def field(self,name):
        if name not in self.columns:raise FormulaError('Missing formula field: '+name)
        self.fields.add(name);return ('field',name)
    def _check(self,node):
        if node[0]=='call':
            arities={'IF':(2,3),'IFERROR':(2,2),'NOT':(1,1),'LEFT':(1,2),'RIGHT':(1,2),'MID':(3,3),'LEN':(1,1),'TRIM':(1,1),'LOWER':(1,1),'UPPER':(1,1),'PROPER':(1,1),'SUBSTITUTE':(3,4),'TEXTBEFORE':(2,3),'TEXTAFTER':(2,3),'FIND':(2,3),'SEARCH':(2,3),'ISNUMBER':(1,1),'ISBLANK':(1,1),'VALUE':(1,1),'ROUND':(2,2),'ABS':(1,1),'DATE':(3,3),'YEAR':(1,1),'MONTH':(1,1),'DAY':(1,1),'TEXTJOIN':(3,200)}
            low,high=arities.get(node[1],(1,200))
            if not low<=len(node[2])<=high:raise FormulaError(node[1]+': wrong number of arguments.')
            if node[1] not in FUNCTIONS:raise FormulaError('Unsupported Excel function: '+node[1])
            for child in node[2]:self._check(child)
        elif node[0]=='binary':self._check(node[2]);self._check(node[3])
        elif node[0]=='unary':self._check(node[2])
    def canonical(self):
        """Persist name-based references so column reordering never changes a formula."""
        def render(n):
            if n[0]=='field':return '['+n[1]+']'
            if n[0]=='literal':return '"'+n[1].replace('"','""')+'"' if isinstance(n[1],str) else ('TRUE' if n[1] is True else 'FALSE' if n[1] is False else str(n[1]))
            if n[0]=='unary':return '('+n[1]+render(n[2])+')'
            if n[0]=='binary':return '('+render(n[2])+n[1]+render(n[3])+')'
            return n[1]+'('+','.join(render(a) for a in n[2])+')'
        return '='+render(self.tree)
    def evaluate(self,row):
        try:
            result=self._eval(self.tree,row)
            if isinstance(result,(float,int)) and not isinstance(result,bool) and not math.isfinite(result):raise FormulaError('Result is not a finite number.')
            return result
        except (ValueError,TypeError,IndexError,ArithmeticError) as exc:raise FormulaError(str(exc)) from exc
    def _eval(self,n,row):
        kind=n[0]
        if kind=='literal':return n[1]
        if kind=='field':return row[n[1]]
        if kind=='unary':return number(self._eval(n[2],row))*(1 if n[1]=='+' else -1)
        if kind=='binary':
            op=n[1];a=self._eval(n[2],row);b=self._eval(n[3],row)
            if op=='&':return string(a)+string(b)
            if op in ('=','<>','<','>','<=','>='):
                if isinstance(a,str) and isinstance(b,str):x,y=a.casefold(),b.casefold()
                else:
                    try:x,y=number(a),number(b)
                    except ValueError:x,y=string(a).casefold(),string(b).casefold()
                return {'=':lambda:x==y,'<>':lambda:x!=y,'<':lambda:x<y,'>':lambda:x>y,'<=':lambda:x<=y,'>=':lambda:x>=y}[op]()
            a,b=number(a),number(b)
            if op=='^' and (abs(b)>100 or abs(a)>1e100):raise FormulaError('Exponent exceeds the supported limit.')
            return {'+':lambda:a+b,'-':lambda:a-b,'*':lambda:a*b,'/':lambda:a/b,'^':lambda:a**b}[op]()
        name,args=n[1:]
        if name=='IF':
            if len(args) not in (2,3):raise FormulaError('IF requires two or three arguments.')
            return self._eval(args[1],row) if truth(self._eval(args[0],row)) else (self._eval(args[2],row) if len(args)==3 else False)
        if name=='IFERROR':
            if len(args)!=2:raise FormulaError('IFERROR requires two arguments.')
            try:return self._eval(args[0],row)
            except (ValueError,TypeError,IndexError,ArithmeticError):return self._eval(args[1],row)
        values=[self._eval(a,row) for a in args]
        try:return call(name,values)
        except IndexError as exc:raise FormulaError(name+': wrong number of arguments.') from exc

def string(v):
    if v is True:return 'TRUE'
    if v is False:return 'FALSE'
    if isinstance(v,float) and v.is_integer():return str(int(v))
    return text(v)
def number(v):
    if string(v).strip()=='':return 0
    return float(v)
def truth(v):
    if isinstance(v,str):
        if v.upper() in ('TRUE','FALSE'):return v.upper()=='TRUE'
        return number(v)!=0
    return bool(v)
def call(name,v):
    s=lambda i:string(v[i]);n=lambda i:int(number(v[i]))
    if name=='AND':return all(truth(x) for x in v)
    if name=='OR':return any(truth(x) for x in v)
    if name=='NOT':return not truth(v[0])
    if name in ('CONCAT','CONCATENATE'):return ''.join(map(string,v))
    if name=='TEXTJOIN':return s(0).join(string(x) for x in v[2:] if not truth(v[1]) or string(x)!='')
    if name=='LEN':return len(s(0))
    if name in ('LEFT','RIGHT'):
        count=n(1) if len(v)>1 else 1
        if count<0:raise FormulaError('Character count cannot be negative.')
        return s(0)[:count] if name=='LEFT' else (s(0)[-count:] if count else '')
    if name=='MID':
        if n(1)<1 or n(2)<0:raise FormulaError('MID requires a positive start and nonnegative length.')
        return s(0)[n(1)-1:n(1)-1+n(2)]
    if name=='TRIM':return ' '.join(s(0).split())
    if name=='LOWER':return s(0).lower()
    if name=='UPPER':return s(0).upper()
    if name=='PROPER':return capitalize_name(s(0))
    if name=='SUBSTITUTE':
        if len(v)==3:return s(0).replace(s(1),s(2)) if s(1) else s(0)
        count=n(3)
        if count<1 or not s(1):raise FormulaError('SUBSTITUTE occurrence must be positive.')
        parts=s(0).split(s(1))
        return s(1).join(parts[:count])+s(2)+s(1).join(parts[count:]) if len(parts)>count else s(0)
    if name in ('TEXTBEFORE','TEXTAFTER'):
        occurrence=n(2) if len(v)>2 else 1
        if not s(1) or occurrence==0:raise FormulaError('Choose a delimiter and nonzero occurrence.')
        parts=s(0).split(s(1))
        if len(parts)<=abs(occurrence):raise FormulaError('Delimiter occurrence was not found.')
        index=occurrence if occurrence>0 else len(parts)+occurrence
        return s(1).join(parts[:index] if name=='TEXTBEFORE' else parts[index:])
    if name in ('FIND','SEARCH'):
        needle,hay=s(0),s(1);start=n(2)-1 if len(v)>2 else 0
        if start<0:raise FormulaError('Start position must be positive.')
        if name=='SEARCH':needle,hay=needle.casefold(),hay.casefold()
        return hay.index(needle,start)+1
    if name=='ISNUMBER':return isinstance(v[0],(int,float)) and not isinstance(v[0],bool)
    if name=='ISBLANK':return s(0)==''
    if name=='VALUE':return number(v[0])
    if name=='ROUND':
        digits=n(1)
        if abs(digits)>100:raise FormulaError('ROUND supports -100 to 100 decimal places.')
        with localcontext() as context:
            context.prec=400;return float(Decimal(str(number(v[0]))).quantize(Decimal(1).scaleb(-digits),rounding=ROUND_HALF_UP))
    if name=='ABS':return abs(number(v[0]))
    if name=='SUM':return sum(number(x) for x in v)
    if name=='MIN':return min(number(x) for x in v)
    if name=='MAX':return max(number(x) for x in v)
    if name=='DATE':return datetime(n(0),n(1),n(2)).strftime('%Y-%m-%d')
    if name in ('YEAR','MONTH','DAY'):
        date=datetime.fromisoformat(s(0));return {'YEAR':date.year,'MONTH':date.month,'DAY':date.day}[name]
    raise FormulaError('Unsupported function: '+name)
