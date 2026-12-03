"""Named, non-destructive extraction from messy text using explicit rules."""
import html,re
from .extract_names import extract_names
from .pattern_tools import recognized,EMAIL
from .text import text
from .ids import numbers

MODES=['Emails','Phone numbers','LNumbers','URLs','After delimiter','Before delimiter','Between delimiters','Regular expression']
def extract_values(work,columns,params):
    if not columns:raise ValueError('Select the columns to extract from.')
    mode=params.get('mode','Emails');result=params.get('take','All unique');separator=params.get('separator','; ')
    if mode not in MODES or result not in {'All unique','First','Last'}:raise ValueError('Choose valid extraction settings.')
    values=[];notes=[]
    capture=None
    if mode=='Regular expression':
        try:capture=re.compile(params.get('pattern',r'Code:\s*([^;\n]+)'),re.I if params.get('ignore_case',True) else 0)
        except re.error as exc:raise ValueError('Invalid capture pattern: '+str(exc)) from exc
        if not capture.groups:raise ValueError('Use a capturing group, such as Code: (.+).')
    if mode in MODES[4:7]:
        if len(columns)!=1:raise ValueError('Delimiter / capture rules require one selected source column.')
        p={**params,'two_parts':False,'reject_digits':False};found,review=extract_names(work,columns,p);return found,review
    for _,row in work.iterrows():
        found=[]
        for column in columns:
            value=html.unescape(text(row[column])).translate(str.maketrans({'＠':'@','．':'.'}))
            condition=value.casefold() if params.get('ignore_case',True) else value
            test=lambda v:v.casefold() if params.get('ignore_case',True) else v
            if params.get('required_text') and test(params['required_text']) not in condition:continue
            if any(test(word.strip()) in condition for word in params.get('excluded_text','').split('|') if word.strip()):continue
            if mode=='Emails' and params.get('deobfuscate',False):
                value=re.sub(r'\s*[\[(]\s*at\s*[\])]\s*','@',value,flags=re.I);value=re.sub(r'\s*[\[(]\s*dot\s*[\])]\s*','.',value,flags=re.I)
            if params.get('repair_spacing',False) and mode=='Emails':
                value=re.sub(r'\s*@\s*','@',value);value=re.sub(r'(?<=\w)\s*\.\s*(?=\w)','.',value)
            if mode=='Regular expression':found += [(match.group('value') if 'value' in capture.groupindex else match.group(1)) or '' for match in capture.finditer(value)]
            elif mode=='Emails':found+=EMAIL.findall(value)
            elif mode=='LNumbers':found+=numbers(value)
            elif mode=='URLs':found += [v.rstrip('.,;:!?)]}') for v in re.findall(r'https?://[^\s<>"\x27]+',value,re.I)]
            else:
                for match in re.finditer(r'(?<!\w)(?:\+?1[\s.-]*)?(?:\(\d{3}\)|\d{3})[\s.-]*\d{3}[\s.-]*\d{4}(?:\s*(?:ext\.?|x)\s*\d+)?(?!\w)',value,re.I):found+=recognized(match[0])['Phone']
        unique={}
        for value in found:
            value=value.strip()
            if value:unique.setdefault(value.casefold() if mode in {'Emails','LNumbers','Phone numbers'} or mode=='Regular expression' and params.get('ignore_case',True) else value,value.lower() if mode=='Emails' and params.get('lowercase',True) else value)
        matches=list(unique.values());chosen=matches[:1] if result=='First' else matches[-1:] if result=='Last' else matches;values.append(separator.join(chosen) or 'No match');notes.append(('Extracted '+str(len(matches))+' unique '+mode if matches else 'No '+mode+' found')+('; optional email repair enabled' if mode=='Emails' and (params.get('deobfuscate') or params.get('repair_spacing')) else ''))
    return values,notes
