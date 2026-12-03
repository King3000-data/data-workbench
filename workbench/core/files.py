"""Local file I/O; selected-sheet exports, source protection and atomic writes."""
import re
from pathlib import Path
from itertools import chain
import math
import os
import tempfile
import pandas as pd
from .text import text


def data_only(frame):
    """Omit only application-generated diagnostics, never same-named source data."""
    hidden=set(frame.attrs.get('workbench_review_columns',[]))
    out=frame.drop(columns=[c for c in frame if c in hidden]).copy()
    out.attrs.pop('workbench_review_columns',None)
    if not len(out.columns):raise ValueError('No data columns remain to save.')
    return out


def fast_xlsx(tables,path):
    """Write sheets with xlsxwriter when it is installed (about 4x faster than openpyxl).
    Same output: text kept as text, numeric columns as numbers, styled header, frozen top row and
    filters. Returns False (nothing written) when xlsxwriter is missing or cells carry custom formats."""
    if any(frame.attrs.get('workbench_formats') for _,frame in tables):return False
    try:import xlsxwriter
    except ImportError:return False
    book=xlsxwriter.Workbook(path,{'constant_memory':True,'strings_to_numbers':False,'strings_to_formulas':False,'strings_to_urls':False})
    try:
        head=book.add_format({'bold':True,'font_color':'#FFFFFF','bg_color':'#10243C'})
        for name,frame in tables:
            ws=book.add_worksheet(name);ws.freeze_panes(1,0)
            ws.write_row(0,0,[text(c) for c in frame.columns],head)
            numeric=set(frame.attrs.get('workbench_numeric_columns',[]))
            cols=[]
            for c in frame.columns:
                values=[text(v) for v in frame[c].tolist()]
                if c in numeric:
                    def conv(v):
                        try:
                            n=float(v)
                            return (int(n) if n.is_integer() else n) if math.isfinite(n) else v
                        except (TypeError,ValueError):return v
                    values=[conv(v) for v in values]
                cols.append(values)
            write_string,write_number=ws.write_string,ws.write_number
            for i in range(len(frame)):
                r=i+1
                for j,col in enumerate(cols):
                    v=col[i]
                    if v=='':continue
                    if isinstance(v,str):write_string(r,j,v)
                    else:write_number(r,j,v)
            if len(frame.columns):ws.autofilter(0,0,len(frame),len(frame.columns)-1)
    finally:
        book.close()
    return True


def sheet_title(name):
    """A name Excel accepts for a sheet: no []:*?/\\, at most 31 characters, not blank."""
    name=re.sub(r'[\[\]:*?/\\]','_',str(name or '')).strip().strip("'")[:31]
    return name or 'Data'


def write_copy(frame,destination,inputs,sheet='Reviewed data'):
    frame=data_only(frame)
    dest=Path(destination).resolve()
    sheet=sheet_title(sheet)
    if not dest.parent.is_dir():raise ValueError(f'The folder {dest.parent} does not exist. Choose another place to save.')
    protected={Path(p).resolve() for p in inputs}
    if dest in protected or (dest.exists() and any(p.exists() and os.path.samefile(dest,p) for p in protected)):
        raise ValueError('Source files cannot be overwritten. Choose a different destination.')
    if dest.suffix.lower() not in ['.xlsx','.csv']:raise ValueError('Use .xlsx or .csv.')
    fd,temp=tempfile.mkstemp(dir=dest.parent,suffix=dest.suffix);os.close(fd)
    try:
        if dest.suffix.lower()=='.csv':
            from .cell_formats import formatted_frame
            (formatted_frame(frame) if frame.attrs.get('workbench_formats') else frame).to_csv(temp,index=False,encoding='utf-8-sig')
        else:
            from openpyxl import Workbook
            from openpyxl.cell import WriteOnlyCell
            from openpyxl.styles import Font,PatternFill
            if len(frame)>1048575 or len(frame.columns)>16384:raise ValueError('The data exceeds Excel worksheet limits. Choose CSV.')
            if any(len(text(c))>32767 or frame[c].map(lambda value:len(text(value))).gt(32767).any() for c in frame):
                raise ValueError('A value exceeds the Excel cell text limit. Choose CSV.')
            if fast_xlsx([(sheet,frame)],temp):
                _replace(temp,dest);return str(dest)
            wb=Workbook(write_only=True);ws=wb.create_sheet(sheet);ws.freeze_panes='A2'
            for number,row in enumerate(chain([list(frame.columns)],frame.itertuples(index=False,name=None))):
                cells=[]
                for index,raw_value in enumerate(row):
                    value=text(raw_value)
                    cell=WriteOnlyCell(ws,value=value);cell.data_type='s'
                    if number>0 and frame.columns[index] in frame.attrs.get('workbench_numeric_columns',[]):
                        try:
                            numeric=float(value)
                            if math.isfinite(numeric):cell.value=int(numeric) if numeric.is_integer() else numeric;cell.data_type='n'
                        except (TypeError,ValueError):pass
                    if number>0 and frame.attrs.get('workbench_formats'):
                        from .cell_formats import export_cell
                        export_cell(cell,frame,frame.index[number-1],frame.columns[index])
                    if number==0:cell.font=Font(bold=True,color='FFFFFF');cell.fill=PatternFill('solid',fgColor='10243C')
                    cells.append(cell)
                ws.append(cells)
            from openpyxl.utils import get_column_letter
            if len(frame.columns):ws.auto_filter.ref=f'A1:{get_column_letter(len(frame.columns))}{len(frame)+1}'
            wb.save(temp)
        _replace(temp,dest)
    finally:
        if Path(temp).exists():Path(temp).unlink()
    return str(dest)


def _replace(temp,dest):
    """Put the finished file in place; a file open in Excel can't be replaced, so say so plainly."""
    try:os.replace(temp,dest)
    except PermissionError:
        raise ValueError(f'{Path(dest).name} is open in Excel or another program, so it can\'t be replaced. Close it and save again, or use Save as… to pick another name.') from None


def excel_engine(path):
    """python-calamine reads .xlsx about 5x faster with identical text values; fall back to the default."""
    if Path(path).suffix.lower() not in ('.xlsx','.xlsm'):return None
    try:
        import python_calamine  # noqa: F401
        return 'calamine'
    except ImportError:
        return None


def sheet_names(path):
    engine=excel_engine(path)
    try:
        with pd.ExcelFile(path,engine=engine) as book:return [str(s) for s in book.sheet_names]
    except Exception:
        if engine is None:raise
        with pd.ExcelFile(path) as book:return [str(s) for s in book.sheet_names]


def sheet_shapes(path):
    """{sheet: (rows, columns)} from each sheet's own size note, read without loading any sheet (a big workbook
    answers at once). Rows exclude the header. Sheets without the note, and non-.xlsx files, are left out."""
    import re
    import zipfile
    out = {}
    try:
        with zipfile.ZipFile(path) as z:
            book = z.read('xl/workbook.xml').decode('utf-8', 'replace')
            rels = z.read('xl/_rels/workbook.xml.rels').decode('utf-8', 'replace')
            targets = {m[0]: m[1] for m in re.findall(r'<Relationship[^>]*Id="([^"]+)"[^>]*Target="([^"]+)"', rels)}
            targets.update({m[1]: m[0] for m in re.findall(r'<Relationship[^>]*Target="([^"]+)"[^>]*Id="([^"]+)"', rels)})
            for name, rid in re.findall(r'<sheet[^>]*name="([^"]+)"[^>]*r:id="([^"]+)"', book):
                target = targets.get(rid, '')
                member = target.lstrip('/') if target.startswith('/') else 'xl/' + target
                try:
                    with z.open(member) as f:
                        head = f.read(4096).decode('utf-8', 'replace')
                except KeyError:
                    continue
                m = re.search(r'<dimension ref="[A-Z]+\d+:([A-Z]+)(\d+)"', head)
                if m:
                    letters = m[1]
                    cols = 0
                    for ch in letters:
                        cols = cols * 26 + ord(ch) - 64
                    import html
                    out[html.unescape(name)] = (max(int(m[2]) - 1, 0), cols)
    except (OSError, KeyError, zipfile.BadZipFile):
        return {}
    return out


def has_number_formats(path):
    """True unless the workbook's styles use only the General format (then no cell can carry one)."""
    import zipfile
    try:
        with zipfile.ZipFile(path) as z:
            styles=z.read('xl/styles.xml').decode('utf-8','replace')
    except Exception:
        return True
    import re as _re
    xfs=_re.search(r'<cellXfs[^>]*>(.*?)</cellXfs>',styles,_re.S)
    if not xfs:return False
    ids=_re.findall(r'<xf\b[^>]*?numFmtId="(\d+)"',xfs.group(1))
    return any(i!='0' for i in ids)


def read_table(path,sheet=None,encoding='Auto (BOM / UTF-8)'):
    """Read strictly, with known BOM detection. No lossy decode or encoding guess."""
    path=Path(path)
    if path.suffix.lower()!='.csv':
        engine=excel_engine(path)
        try:frame=pd.read_excel(path,sheet_name=sheet or 0,dtype=str,keep_default_na=False,engine=engine)
        except Exception:
            if engine is None:raise
            frame=pd.read_excel(path,sheet_name=sheet or 0,dtype=str,keep_default_na=False)
        if path.suffix.lower()=='.xlsx' and has_number_formats(path):
            from .cell_formats import import_excel_formats
            frame=import_excel_formats(frame,path,sheet)
        return frame
    if encoding=='Auto (BOM / UTF-8)':
        with path.open('rb') as stream:header=stream.read(4)
        if header.startswith((b'\xff\xfe\x00\x00',b'\x00\x00\xfe\xff')):encoding='utf-32'
        elif header.startswith((b'\xff\xfe',b'\xfe\xff')):encoding='utf-16'
        else:encoding='utf-8-sig'
    if path.stat().st_size==0:raise ValueError('This file is empty: it has no columns or rows.')
    auto=encoding=='utf-8-sig'
    try:
        return _read_csv(path,encoding)
    except (UnicodeError,LookupError) as exc:
        if auto:
            # Excel on Windows saves CSV as Windows text (cp1252: é, ñ, ü, €). Strict decoding: if that fails too,
            # nothing is guessed and you're asked to choose.
            try:
                raw=path.read_bytes().decode('cp1252')
                letters=[c for c in raw if c.isalpha()]
                odd=sum(1 for c in letters if ord(c)>127)
                # plausible Western text: accents here and there, not a page of symbols (Japanese read the wrong way)
                if letters and odd<=0.25*len(letters) and not re.search(r'Ã[\x80-\xbf]|â€|Ž|“[A-Za-z]',raw):
                    frame=_read_csv(path,'cp1252');frame.attrs['workbench_read_note']='Read as Windows text (cp1252), the way Excel saves CSV files.'
                    return frame
            except (UnicodeError,LookupError):pass
        raise ValueError('Could not read this CSV using '+encoding+'. Choose the source CSV encoding and click Reload. No characters were discarded.') from exc


def _read_csv(path,encoding):
    """A CSV with its own separator (, ; tab |) and rows longer than the header kept whole (extra columns added)."""
    import csv,io
    with open(path,encoding=encoding,errors='strict',newline='') as stream:text_=stream.read()
    if not text_.strip():raise ValueError('This file is empty: it has no columns or rows.')
    sample=text_[:200000]
    first=sample.splitlines()[0] if sample.splitlines() else ''
    counts={d:first.count(d) for d in (',',';','\t','|')}
    sep=max(counts,key=counts.get) if max(counts.values()) else ','
    if sep!=',' and counts[',']:  # both appear in the header: let the csv sniffer decide on a few lines
        try:sep=csv.Sniffer().sniff('\n'.join(sample.splitlines()[:20]),delimiters=',;\t|').delimiter
        except csv.Error:pass
    rows=csv.reader(io.StringIO(text_),delimiter=sep)
    header=next(rows,[])
    widest=max([len(header)]+[len(r) for r in rows])
    names=list(header)+[f'Column {i+1}' for i in range(len(header),widest)]
    frame=pd.read_csv(io.StringIO(text_),sep=sep,dtype=str,keep_default_na=False,header=0,names=names,index_col=False,engine='python')
    if widest>len(header):frame.attrs['workbench_read_note']=f'Some rows had more values than there are headings; they were kept in {", ".join(names[len(header):])}.'
    return frame
