"""Keep unparseable values visible; separate parsing from date display formats."""
from datetime import datetime
import re
from .cell_formats import parse_date
from .text import text

def parse_dates(values,params):
    fmt=params.get('format','Automatic').strip();invalid=params.get('on_invalid','Keep original')
    if invalid not in {'Keep original','Blank invalid values'}:raise ValueError('Choose what to do with invalid dates.')
    aliases={'MM/DD/YYYY':'%m/%d/%Y','DD/MM/YYYY':'%d/%m/%Y','YYYY-MM-DD':'%Y-%m-%d'};fmt=aliases.get(fmt.upper(),fmt)
    if fmt.casefold()!='automatic' and ('%' not in fmt or any(code not in 'aAbBcdHIjmMpSUwWxXyYfzZGVu%' for code in re.findall(r'%(.)',fmt))):raise ValueError('Use Automatic or a date pattern such as %m/%d/%Y (MM/DD/YYYY also works).')
    output=[];notes=[]
    for value in values:
        original=text(value);parsed=None
        if original.strip():
            try:parsed=parse_date(value,dayfirst=params.get('dayfirst',False)) if fmt.casefold()=='automatic' else datetime.strptime(original.strip(),fmt)
            except (ValueError,TypeError,OverflowError):pass
        if parsed is None:
            output.append(value if invalid=='Keep original' else '');notes.append('CHECK DATE: kept original; input does not match '+fmt if original.strip() and invalid=='Keep original' else 'CHECK DATE: explicitly blanked invalid value' if original.strip() else 'Blank date');continue
        has_time=any([parsed.hour,parsed.minute,parsed.second,parsed.microsecond]);output.append(parsed.strftime('%Y-%m-%d') if params.get('remove_time',False) or not has_time else parsed.isoformat(sep=' ',timespec='microseconds' if parsed.microsecond else 'seconds'));notes.append('Parsed date'+('; time removed explicitly' if params.get('remove_time',False) else '; time retained' if has_time else ''))
    return output,notes
