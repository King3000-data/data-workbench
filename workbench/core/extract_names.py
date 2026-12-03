"""Explicit extraction conditions; names are never inferred from unrelated prose."""
import re
from .text import text

MODES=['After delimiter','Before delimiter','Between delimiters','Regular expression']
def extract_names(work,columns,params):
    if len(columns)!=1:raise ValueError('Choose one column containing the name to extract.')
    mode=params.get('mode','After delimiter');delimiter=params.get('delimiter',' - ');end=params.get('end_delimiter',';');occurrence=params.get('occurrence','Last');condition=params.get('when_blank','');otherwise=params.get('otherwise','No match')
    if mode not in MODES or occurrence not in {'First','Last'}:raise ValueError('Choose valid extraction settings.')
    if mode!='Regular expression' and not delimiter:raise ValueError('Enter a nonblank delimiter (spaces count).')
    if mode=='Between delimiters' and not end:raise ValueError('Enter the closing delimiter.')
    if condition and condition not in work:raise ValueError('The blank-condition column is missing.')
    if otherwise not in {'No match','Keep condition column value'}:raise ValueError('Choose the result when the blank condition is not met.')
    pattern=None
    if mode=='Regular expression':
        try:pattern=re.compile(params.get('pattern',r'Name:\s*([^;\n]+)'),re.I if params.get('ignore_case',True) else 0)
        except re.error as exc:raise ValueError('Invalid name capture pattern: '+str(exc)) from exc
        if pattern.groups<1:raise ValueError('The extraction pattern needs a capture group, such as Name:\\s*(.+).')
    values=[];notes=[]
    for _,row in work.iterrows():
        source=text(row[columns[0]]);fold=source.casefold() if params.get('ignore_case',True) else source;candidate='';reason=''
        if condition and text(row[condition]).strip() and text(row[condition]).strip().casefold()!='no match':
            values.append(text(row[condition]) if otherwise=='Keep condition column value' else 'No match');notes.append('Blank-column condition not met; '+condition);continue
        required=params.get('required_text','');excluded=[x.strip() for x in params.get('excluded_text','').split('|') if x.strip()]
        test=lambda value:value.casefold() if params.get('ignore_case',True) else value
        if required and test(required) not in fold:reason='Required text not present'
        elif any(test(token) in fold for token in excluded):reason='Excluded text present'
        elif mode=='Regular expression':
            matches=list(pattern.finditer(source))
            if matches:
                match=matches[-1] if occurrence=='Last' else matches[0];candidate=match.group('name') if 'name' in pattern.groupindex else match.group(1);candidate=candidate or ''
            else:reason='Capture pattern did not match'
        else:
            position=source.rfind(delimiter) if occurrence=='Last' else source.find(delimiter)
            if position<0:reason='Opening delimiter not present'
            elif mode=='Before delimiter':candidate=source[:position]
            else:
                candidate=source[position+len(delimiter):]
                if mode=='Between delimiters':
                    stop=candidate.find(end)
                    if stop<0:candidate='';reason='Closing delimiter not present'
                    else:candidate=candidate[:stop]
        candidate=candidate.strip()
        if candidate:
            parts=re.findall(r"[^\W\d_]+(?:['’-][^\W\d_]+)*",candidate,re.UNICODE)
            if params.get('two_parts',True) and len(parts)<2:reason='Fewer than two name parts';candidate=''
            elif params.get('reject_digits',True) and any(c.isdigit() for c in candidate):reason='Candidate contains digits';candidate=''
        values.append(candidate or 'No match');notes.append('Extracted using '+mode if candidate else reason or 'No extracted name')
    return values,notes
