"""Optional installed-desktop-Excel calculations on temporary data-only copies."""
import os,re,subprocess,tempfile,json
from pathlib import Path
from openpyxl import Workbook,load_workbook
from openpyxl.utils import get_column_letter

# Empty scratch workbooks contain no macros or user-defined VBA. Block network/DDE entry points.
BLOCKED={'WEBSERVICE','RTD','STOCKHISTORY','IMAGE','HYPERLINK','CALL','REGISTER','EXEC','REGISTER.ID','SQL.REQUEST','INDIRECT','PY','COPILOT','TRANSLATE','DETECTLANGUAGE','COLVALUES','RANGE','OFFSETROW'}
def validate_native(expression):
    code=''.join(part if not part.startswith(chr(34)) else '' for part in re.split(r'("(?:[^"]|"")*")',expression))
    names={n.upper() for n in re.findall(r'([A-Za-z_][A-Za-z_0-9.]*)\s*\(',code)}
    if names&BLOCKED or any(name.endswith('.'+blocked) for name in names for blocked in BLOCKED) or re.search(r'https?://|ftp://|\\\\|\|',code,re.I):raise ValueError('This formula requests an external service or executable connection. Formula tools run locally.')

def evaluate_excel(frame,expression,references=None,spill=False,bindings=None):
    if os.name!='nt':raise ValueError('Desktop Excel mode requires Windows and a locally installed Microsoft Excel. Use the local formula engine here.')
    expression=expression.strip()
    if not expression.startswith('='):expression='='+expression
    validate_native(expression)
    expression=rebind_native(expression,bindings or {},list(frame.columns))
    if len(frame.columns)>=16384 or len(frame)>1048575:raise ValueError('The table exceeds Excel limits.')
    with tempfile.TemporaryDirectory(prefix='DataWorkbench_formula_') as folder:
        book=Workbook();sheet=book.active;sheet.title='Data';aliases={};used={'data'}
        sheets=[('Data',frame)]
        for alias,ref in (references or {}).items():
            name=re.sub(r'[\\/*?:\[\]]','_',alias)[:31].strip(chr(39)) or 'Reference';base=name;num=2
            while name.casefold() in used:name=base[:26]+' '+str(num);num+=1
            used.add(name.casefold());aliases[alias]=name;sheets.append((name,ref))
        for label,table in sheets:
            ws=sheet if label=='Data' else book.create_sheet(label);ws.append(list(table.columns))
            for row in table.fillna('').itertuples(index=False,name=None):
                values=[]
                for value in row:
                    # Convert unambiguous numeric cells on scratch copies only; preserve leading-zero IDs.
                    s=str(value)
                    if re.fullmatch(r'[+-]?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?',s):value=float(s)
                    values.append(value)
                ws.append(values)
            for row in ws:
                for cell in row:
                    if isinstance(cell.value,str):cell.data_type='s'
        formula=expression
        for alias,name in aliases.items():formula=formula.replace("'"+alias.replace("'","''")+"'!","'"+name.replace("'","''")+"'!")
        def field(match):
            name=match[1]
            if name not in frame:raise ValueError('Missing formula field: '+name)
            return get_column_letter(list(frame.columns).index(name)+1)+'2'
        formula=''.join(part if part.startswith(chr(34)) else re.sub(r'\[([^\]]+)\]',field,re.sub(r'\[@\[([^\]]+)\]\]',field,part)) for part in re.split(r'("(?:[^"]|"")*")',formula))
        code=''.join(part if not part.startswith(chr(34)) else '' for part in re.split(r'("(?:[^"]|"")*")',formula))
        if '[' in code or ']' in code or re.search(r"['\"][^'\"]*:[\\/]",formula):raise ValueError('Use open local reference tables as worksheet aliases; external workbook links are not opened.')
        source=Path(folder)/'scratch.xlsx';result=Path(folder)/'calculated.xlsx';config=Path(folder)/'job.json';status=Path(folder)/'status.json';script=Path(folder)/'calculate.ps1';book.save(source)
        config.write_text(json.dumps({'source':str(source),'result':str(result),'status':str(status),'formula':formula,'column':len(frame.columns)+1,'rows':max(1,len(frame)),'spill':spill}),encoding='utf-8')
        script.write_text(r'''param([string]$Config)
$ErrorActionPreference='Stop'
$job=Get-Content -Raw -LiteralPath $Config | ConvertFrom-Json
$excel=$null;$book=$null
try {
 $excel=New-Object -ComObject Excel.Application
 $excel.Visible=$false;$excel.DisplayAlerts=$false;$excel.EnableEvents=$false;$excel.AutomationSecurity=3;$excel.AskToUpdateLinks=$false
 $book=$excel.Workbooks.Open($job.source,0,$false)
 $sheet=$book.Worksheets.Item('Data');$anchor=$sheet.Cells.Item(2,[int]$job.column)
 try {$anchor.Formula2=$job.formula} catch {$anchor.Formula=$job.formula}
 if(-not $job.spill -and $job.rows -gt 1){$sheet.Range($anchor,$sheet.Cells.Item([int]$job.rows+1,[int]$job.column)).FillDown()}
 $excel.CalculateFullRebuild()
 if($null -ne $excel.CircularReference){throw 'Formula has a circular reference. Keep its input ranges separate from its output.'}
 $height=[int]$job.rows;$width=1
 if($job.spill){try {$range=$anchor.SpillingToRange;$height=$range.Rows.Count;$width=$range.Columns.Count} catch {$height=1}}
 $book.SaveAs($job.result,51)
 @{height=$height;width=$width} | ConvertTo-Json | Set-Content -LiteralPath $job.status -Encoding UTF8
} finally {
 if($null -ne $book){$book.Close($false);[void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($book)}
 if($null -ne $excel){$excel.Quit();[void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($excel)}
 [GC]::Collect();[GC]::WaitForPendingFinalizers()
}
''',encoding='utf-8')
        done=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(script),'-Config',str(config)],capture_output=True,text=True,timeout=180,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if done.returncode or not result.exists():raise ValueError('Desktop Excel could not calculate the formula. Check that desktop Excel is installed and supports its functions. '+done.stderr.strip()[-500:])
        shape=json.loads(status.read_text(encoding='utf-8-sig'));height=int(shape['height']);width=int(shape['width'])
        if height*width>100000:raise ValueError('Excel result exceeds 100,000 cells.')
        loaded=load_workbook(result,data_only=True,read_only=True)
        try:return [[cell for cell in row] for row in loaded['Data'].iter_rows(min_row=2,max_row=height+1,min_col=len(frame.columns)+1,max_col=len(frame.columns)+width,values_only=True)]
        finally:loaded.close()


def native_bindings(expression,columns):
    if '!' in expression:return {}
    names={}
    for part in re.split(r'("(?:[^"]|"")*")',expression):
        if part.startswith('"'):continue
        for match in re.finditer(r'(?<![A-Za-z0-9_$])\$?([A-Za-z]{1,3})\$?[0-9]+',part):
            index=0
            for char in match[1].upper():index=index*26+ord(char)-64
            if 1<=index<=len(columns):names[match[1].upper()]=columns[index-1]
    for part in re.split(r'("(?:[^"]|"")*")',expression):
        if part.startswith(chr(34)):continue
        for start,end in re.findall(r'\$?([A-Za-z]{1,3})\$?[0-9]+:\$?([A-Za-z]{1,3})\$?[0-9]+',part):
            def index(label):
                result=0
                for c in label.upper():result=result*26+ord(c)-64
                return result
            for i in range(index(start),min(index(end),len(columns))+1):names[get_column_letter(i)]=columns[i-1]
    return names

def native_fields(expression,columns,bindings=None):
    fields=set((bindings or native_bindings(expression,columns)).values())
    for part in re.split(r'("(?:[^"]|"")*")',expression):
        if part.startswith('"'):continue
        fields.update(name for name in re.findall(r'\[([^\]]+)\]',part) if name in columns)
    return list(fields)

def rebind_native(expression,bindings,columns):
    def rewrite(part):
        if part.startswith('"'):return part
        for a,b in re.findall(r'\$?([A-Za-z]{1,3})\$?[0-9]+:\$?([A-Za-z]{1,3})\$?[0-9]+',part):
            def idx(label):
                result=0
                for c in label.upper():result=result*26+ord(c)-64
                return result
            positions=[columns.index(bindings[get_column_letter(i)]) for i in range(idx(a),idx(b)+1) if get_column_letter(i) in bindings and bindings[get_column_letter(i)] in columns]
            if positions and positions!=list(range(positions[0],positions[0]+len(positions))):raise ValueError('The column order inside this Excel range changed. Use the Local engine, which saves named ranges, or update the Excel range explicitly.')
        def cell(match):
            prefix,letter,row=match.groups();name=bindings.get(letter.upper())
            if name is None:return match[0]
            if name not in columns:raise ValueError('Missing Excel formula field: '+name)
            return prefix+get_column_letter(columns.index(name)+1)+row
        return re.sub(r'(?<![A-Za-z0-9_$])(\$?)([A-Za-z]{1,3})(\$?[0-9]+)',cell,part)
    return ''.join(rewrite(part) for part in re.split(r'("(?:[^"]|"")*")',expression))
