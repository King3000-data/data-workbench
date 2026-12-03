"""Local, undoable display formats. Raw values stay intact unless conversion is requested."""
from copy import deepcopy
from datetime import datetime,date,timedelta
from fractions import Fraction
from uuid import uuid4
import math,re

CATEGORIES=['General','Number','Currency','Accounting','Date','Time','Percentage','Fraction','Scientific','Text','Custom']
DATE_FORMATS=['mm/dd/yyyy','m/d/yyyy','yyyy-mm-dd','dd/mm/yyyy','dd-mmm-yyyy','mmmm d, yyyy','mm/dd/yyyy hh:mm','yyyy-mm-dd hh:mm:ss']
DEFAULTS={'General':'General','Number':'#,##0.00','Currency':'$#,##0.00','Accounting':'$#,##0.00;($#,##0.00)','Date':'mm/dd/yyyy','Time':'hh:mm:ss','Percentage':'0.00%','Fraction':'# ?/?','Scientific':'0.00E+00','Text':'@','Custom':'mm/dd/yyyy'}
FORMATS='workbench_formats';ROW_IDS='workbench_row_ids'

def parse_date(value,dayfirst=False,excel_serial=False):
    if isinstance(value,datetime):return value
    if isinstance(value,date):return datetime.combine(value,datetime.min.time())
    s=str(value).strip()
    if not s:return None
    if excel_serial and re.fullmatch(r'[0-9]+(?:\.[0-9]+)?',s):
        n=float(s)
        if 0<=n<=2958465:return datetime(1899,12,30)+timedelta(days=n)
    try:return datetime.fromisoformat(s.replace('Z','+00:00')).replace(tzinfo=None)
    except ValueError:pass
    patterns=['%m/%d/%Y %H:%M:%S','%m/%d/%Y %H:%M','%m/%d/%Y','%m/%d/%y','%Y/%m/%d','%d-%b-%Y','%B %d, %Y','%m/%d/%Y %I:%M:%S %p','%m/%d/%Y %I:%M %p']
    if dayfirst:patterns=['%d/%m/%Y %H:%M:%S','%d/%m/%Y %H:%M','%d/%m/%Y',*patterns]
    for fmt in patterns:
        try:return datetime.strptime(s,fmt)
        except ValueError:pass
    return None

def get_format(frame,column,row=None):
    data=frame.attrs.get(FORMATS,{});ids=frame.attrs.get(ROW_IDS,[])
    if row is not None and row in frame.index and len(ids)==len(frame):
        spec=data.get('cells',{}).get(ids[frame.index.get_loc(row)],{}).get(column)
        if spec is not None:return spec
    return data.get('columns',{}).get(column,{'category':'General','code':'General'})

def excel_date_code(value,code):
    # Tokens are converted directly, avoiding platform-specific %-d / %#d flags.
    tokens=re.compile(r'AM/PM|yyyy|mmmm|mmm|yy|mm|dd|hh|ss|m|d|h|s',re.I);time_part=False
    def render(match):
        nonlocal time_part
        t=match[0].lower()
        if t in ('h','hh'):time_part=True;v=value.hour%12 or 12 if 'AM/PM' in code.upper() else value.hour;return str(v).zfill(2) if t=='hh' else str(v)
        if t=='am/pm':return value.strftime('%p')
        if t in ('s','ss'):return str(value.second).zfill(2) if t=='ss' else str(value.second)
        if t in ('m','mm'):
            minute=time_part or code[match.end():].lower().startswith(':s');v=value.minute if minute else value.month;return str(v).zfill(2) if len(t)==2 else str(v)
        return {'yyyy':str(value.year),'yy':f'{value.year%100:02}','mmmm':value.strftime('%B'),'mmm':value.strftime('%b'),'d':str(value.day),'dd':f'{value.day:02}'}[t]
    return ''.join(part[1:-1] if part.startswith(chr(34)) else tokens.sub(render,part) for part in re.split(r'("[^"]*")',code))

def formatted(value,spec):
    import pandas as pd
    if value is None or pd.isna(value):return ''
    category=spec.get('category','General');code=spec.get('code',DEFAULTS.get(category,'General'));s=str(value)
    if not s or category in ('General','Text'):return s
    date_like=category in ('Date','Time') or category=='Custom' and bool(re.search(r'y|dd|hh|ss',code,re.I))
    if date_like:
        parsed=parse_date(value,spec.get('dayfirst',False))
        if parsed is None and category=='Time':
            for f in ('%H:%M:%S','%H:%M','%I:%M %p'):
                try:parsed=datetime.strptime(s,f);break
                except ValueError:pass
        if parsed is None and re.fullmatch(r'[0-9]+(?:\.[0-9]+)?',s):
            n=float(s)
            if 0<=n<=2958465:parsed=datetime(1899,12,30)+timedelta(days=n)
        if parsed is None:return s
        return excel_date_code(parsed,code)
    try:n=float(s.replace(',',''))
    except (TypeError,ValueError):return s
    if not math.isfinite(n):return s
    decimals=len(re.search(r'\.([0#]+)',code)[1]) if re.search(r'\.([0#]+)',code) else 0
    if category=='Scientific' or 'E+' in code.upper():return f'{n:.{decimals}E}'
    if category=='Fraction':
        whole=int(n);fraction=Fraction(abs(n-whole)).limit_denominator(100);return (str(whole)+' ' if whole else '-' if n<0 else '')+str(fraction) if fraction else str(whole)
    percent='%' in code;number=f'{abs(n)*(100 if percent else 1):{"," if "," in code else ""}.{min(decimals,15)}f}'
    symbol=next((c for c in code if c in '$€£¥'),'');result=symbol+number+('%' if percent else '')
    return '('+result+')' if n<0 and '(' in code else '-'+result if n<0 else result

def display_value(frame,row,column):return formatted(frame.at[row,column],get_format(frame,column,row))

def apply_format(frame,columns,rows,spec,remove_time=False):
    if spec.get('category') not in CATEGORIES:raise ValueError('Choose a format category.')
    if not columns or any(c not in frame for c in columns):raise ValueError('Choose valid data columns.')
    if len(str(spec.get('code','')))>120:raise ValueError('Format codes can contain at most 120 characters.')
    out=frame.copy(deep=True);out.attrs=deepcopy(frame.attrs)
    if ROW_IDS not in out.attrs:out.attrs[ROW_IDS]=[uuid4().hex for _ in range(len(out))]
    metadata=out.attrs.setdefault(FORMATS,{'columns':{},'cells':{}})
    targets=list(out.index if rows is None else rows)
    if any(i not in out.index for i in targets):raise ValueError('A selected row is no longer available.')
    if rows is None:
        for c in columns:metadata['columns'][c]=dict(spec)
        for overrides in metadata['cells'].values():
            for c in columns:overrides.pop(c,None)
    else:
        for row in targets:
            id=out.attrs[ROW_IDS][out.index.get_loc(row)];overrides=metadata['cells'].setdefault(id,{})
            for c in columns:overrides[c]=dict(spec)
    if remove_time:
        from .history import TableSession
        out=TableSession.invalidate_checks(out)
        from .ids import diagnostic
        for c in columns:
            out[c]=out[c].astype(object);notes=[]
            for row in targets:
                value=out.at[row,c];parsed=parse_date(value,spec.get('dayfirst',False),spec.get('category') in ('Date','Time'))
                if parsed:out.at[row,c]=parsed.date().isoformat();notes.append('Removed time; date retained')
                else:notes.append('CHECK DATE: not a recognized date; original value retained')
            all_notes=['Outside formatting scope']*len(out)
            for row,note in zip(targets,notes):all_notes[out.index.get_loc(row)]=note
            diagnostic(out,c+' • Format review',all_notes)
    return out

def export_cell(cell,frame,row,column):
    spec=get_format(frame,column,row);category=spec.get('category','General');code=spec.get('code','General');value=frame.at[row,column]
    if category=='Text':cell.value=str(value);cell.data_type='s';cell.number_format='@';return
    if category=='General':return
    if category in ('Date','Time') or category=='Custom' and re.search(r'y|dd|hh|ss',code,re.I):
        parsed=parse_date(value,spec.get('dayfirst',False))
        if parsed is None and category=='Time':
            for fmt in ('%H:%M:%S','%H:%M','%I:%M %p'):
                try:parsed=datetime.strptime(str(value),fmt);break
                except ValueError:pass
        if parsed is None and re.fullmatch(r'[0-9]+(?:\.[0-9]+)?',str(value)):
            n=float(value)
            if 0<=n<=2958465:parsed=datetime(1899,12,30)+timedelta(days=n)
        if parsed is not None:cell.value=parsed;cell.data_type='d';cell.number_format=code
    else:
        try:
            n=float(str(value).replace(',',''))
            if math.isfinite(n):cell.value=n;cell.data_type='n';cell.number_format=code
        except (TypeError,ValueError):pass

def formatted_frame(frame):
    out=frame.copy()
    for c in frame:out[c]=[display_value(frame,i,c) for i in frame.index]
    return out


def date_predicate(spec):
    mode=spec['mode'];dayfirst=spec.get('dayfirst',False);serial=spec.get('excel_serial',False);value=spec.get('value','')
    start=end=None;number=None
    if mode in ('date_between','date_before','date_after'):
        start=parse_date(value,dayfirst);end=parse_date(spec.get('end',''),dayfirst)
        if start is None or mode=='date_between' and end is None:raise ValueError('Enter valid dates, such as 2026-10-29.')
        if mode=='date_between' and start>end:raise ValueError('Start date must be before or equal to end date.')
    if mode in ('date_year','date_month'):
        try:number=int(value)
        except (ValueError,TypeError):raise ValueError('Enter a whole year or month number.')
        if not 1<=number<=(12 if mode=='date_month' else 9999):raise ValueError('Enter a valid year or a month from 1 to 12.')
    def matches(raw):
        d=parse_date(raw,dayfirst,serial)
        if mode=='date_values':return d.date().isoformat() in spec.get('values',[]) if d else str(raw) in spec.get('raw_values',[])
        if d is None:return False
        if mode=='date_year':return d.year==number
        if mode=='date_month':return d.month==number
        if mode=='date_between':return start.date()<=d.date()<=end.date()
        return d.date()<start.date() if mode=='date_before' else d.date()>start.date()
    return matches


def import_excel_formats(frame,path,sheet=None):
    """Restore number/date display formats from XLSX without editing the source."""
    from openpyxl import load_workbook
    from openpyxl.styles.numbers import is_date_format
    from collections import Counter
    if not len(frame):return frame
    book=load_workbook(path,read_only=True,data_only=True,keep_links=False)
    try:
        ws=book[sheet] if isinstance(sheet,str) else book.worksheets[sheet or 0];rows=[]
        for row in ws.iter_rows(min_row=2,max_row=len(frame)+1,max_col=len(frame.columns)):rows.append([cell.number_format or 'General' for cell in row])
        if not any(code not in ('General','') for row in rows for code in row):return frame
        out=frame.copy(deep=True);out.attrs=deepcopy(frame.attrs);out.attrs[ROW_IDS]=[uuid4().hex for _ in range(len(out))];formats={'columns':{},'cells':{}}
        def spec(code):
            category='Text' if code=='@' else 'Date' if is_date_format(code) and re.search(r'y|d',code,re.I) else 'Time' if is_date_format(code) else 'Percentage' if '%' in code else 'Scientific' if 'E+' in code.upper() else 'Accounting' if '$' in code and '(' in code else 'Currency' if any(c in code for c in '$£€¥') else 'Fraction' if '?/?' in code else 'Number' if re.search(r'0|#',code) else 'General' if code=='General' else 'Custom'
            return {'category':category,'code':code}
        for j,c in enumerate(out):
            codes=[row[j] for row in rows];default=Counter(codes).most_common(1)[0][0]
            if default!='General':formats['columns'][c]=spec(default)
            for i,code in enumerate(codes):
                if code!=default:formats['cells'].setdefault(out.attrs[ROW_IDS][i],{})[c]=spec(code)
        out.attrs[FORMATS]=formats;return out
    finally:book.close()
