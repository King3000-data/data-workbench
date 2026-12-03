"""Independent, offline identity tools. No dependency on Data Workbench."""
import functools
import html
import re
import unicodedata
from collections import defaultdict
import pandas as pd

# Replace only known UTF-8 bytes misread as Windows-1252/Latin-1.
# This preserves accents and legitimate international characters.
REPAIRS={}
for char in "’‘“”–—…éèêëáàâäãåíìîïóòôöõúùûüñçÉÈÊËÁÀÂÄÃÅÍÌÎÏÓÒÔÖÕÚÙÛÜÑÇ":
    for encoding in ['cp1252','latin1']:
        try: REPAIRS[char.encode('utf-8').decode(encoding)]=char
        except UnicodeError: pass
REPAIRS.update({'â€™':"’",'Â\xa0':' ','Â ': ' '})


def text(value):
    return '' if value is None or pd.isna(value) else str(value)


def texts(series):
    """Fast, exact equivalent of series.map(text) for whole columns."""
    if series.dtype == object or pd.api.types.is_string_dtype(series.dtype):
        out = series.astype(object)
        mask = out.isna()
        if mask.any():
            out = out.where(~mask, '')
        return out.astype(str)
    return series.map(text)


def stripped(series):
    """texts(series).str.strip(), stripping each distinct value once (columns repeat the same few values a lot)."""
    import numpy as np
    values = texts(series)
    codes, uniq = pd.factorize(values.to_numpy(dtype=object))
    if len(uniq) > 0.5 * len(values):
        return values.str.strip()
    done = np.array([u.strip() for u in uniq], dtype=object)
    return pd.Series(done[codes] if len(codes) else values.to_numpy(dtype=object), index=series.index, dtype=object)


def map_unique(series, fn):
    """series.map(fn) on text, computing fn once per distinct value (exact; fast when values repeat)."""
    values = texts(series)
    uniq = pd.unique(values.to_numpy())
    if len(uniq) > 0.7 * len(values):
        return values.map(fn)
    lookup = {u: fn(u) for u in uniq}
    return values.map(lookup)


_REPAIR_ORDER=None
_QUOTES=str.maketrans({'’':"'",'‘':"'",'“':'"','”':'"','\xa0':' '})
_SPACES=re.compile(r'\s+')


def normalize(value):
    """Repair broken characters, unescape HTML, unify quotes and collapse spaces. Plain ASCII text without '&' can't
    contain any of that (every repair pattern and curly quote is non-ASCII), so it only has its spaces collapsed:
    the same answer, far faster. Results are remembered per distinct text."""
    value=text(value)
    if value.isascii() and '&' not in value:return _SPACES.sub(' ',value).strip()
    return _normalize_full(value)


@functools.lru_cache(maxsize=262144)
def _normalize_full(value):
    global _REPAIR_ORDER
    if _REPAIR_ORDER is None:_REPAIR_ORDER=sorted(REPAIRS.items(),key=lambda x:-len(x[0]))  # longest first, as always
    for _ in range(2):
        for broken,fixed in _REPAIR_ORDER:
            if broken in value:value=value.replace(broken,fixed)
        value=html.unescape(value)
    value=unicodedata.normalize('NFC',value).translate(_QUOTES)
    return _SPACES.sub(' ',value).strip()


def suspicious(value):
    value=text(value)
    return any(token in value for token in ['�','â€','Ã','Â'])


def extract(value):
    from . import rules
    return rules.extract_digits(text(value))


def valid_id(value):
    from . import rules
    return rules.valid_id(value)


def added_column(frame,label):
    name=label;n=2
    while name in frame:name=f'{label} ({n})';n+=1
    return name


def repair_text(value,replacements=(),misdecoded_as=None,intended='utf-8'):
    """Broad heuristic repair. Never claims recovery of information already lost."""
    try:
        from ftfy import fix_and_explain,TextFixerConfig
        from ftfy.badness import is_bad
    except ImportError as exc:
        raise ValueError('Expanded text repair needs ftfy. In the VS Code terminal run: python -m pip install -r requirements.txt') from exc
    original=text(value);working=original;manual=[]
    if misdecoded_as and misdecoded_as!='Automatic detection' and original:
        try:working=original.encode(misdecoded_as,errors='strict').decode(intended,errors='strict')
        except UnicodeError:
            return original,'CHECK ENCODING','Cannot reverse this value using the selected encoding pair; original retained'
        except LookupError as exc:raise ValueError('Unknown text-repair encoding. Enter a valid Python codec name.') from exc
        if working!=original:manual.append('Explicit encoding reversal: '+misdecoded_as+' → '+intended)
    config=TextFixerConfig(unescape_html=True,fix_latin_ligatures=False,
                          fix_character_width=False,replace_lossy_sequences=False,
                          remove_control_chars=False,normalization='NFC')
    result=fix_and_explain(working,config=config)
    fixed=re.sub(r'\s+',' ',result.text.replace('\xa0',' ')).strip()
    changes=manual+[str(action)+': '+str(parameter) for action,parameter in result.explanation or []]
    if fixed!=result.text:changes.append('Whitespace normalized')
    for before,after in replacements:
        if not before:raise ValueError('Custom replacement Find cannot be empty.')
        if before in fixed:
            fixed=fixed.replace(before,after);changes.append('User-defined replacement')
    problems=[]
    if '\ufffd' in fixed:problems.append('Replacement character remains; original text needed')
    if any(0xD800<=ord(c)<=0xDFFF for c in fixed):problems.append('Unpaired Unicode surrogate')
    if any(unicodedata.category(c)=='Cc' for c in fixed):problems.append('Control character remains')
    if is_bad(fixed):problems.append('Possible unresolved encoding error')
    if '\ufffd' in original and not problems:changes.append('Original contained lost characters; verify any manual correction')
    if problems:
        points=' '.join(f'U+{ord(c):04X}' for c in fixed[:32])
        changes+=problems+[f'Result code points (first 32): {points}']
    note='CHECK ENCODING' if problems else ('Changed' if original!=fixed else 'Unchanged')
    return fixed,note,'; '.join(dict.fromkeys(changes)) or 'No repair needed'


def repair_names(frame,columns,replacements=(),misdecoded_as=None,intended='utf-8'):
    if not columns:raise ValueError('Select at least one column.')
    missing=[c for c in columns if c not in frame]
    if missing:raise ValueError('Missing text columns: '+', '.join(missing))
    out=frame.copy()
    for col in columns:
        values=[repair_text(value,replacements,misdecoded_as,intended) for value in frame[col]]
        out[added_column(out,col+' • Cleaned')]=[v[0] for v in values]
        out[added_column(out,col+' • Review')]=[v[1] for v in values]
        out[added_column(out,col+' • Repair details')]=[v[2] for v in values]
    return out


def extract_ids(frame,column):
    out=frame.copy();values=[extract(v) for v in frame[column]]
    out[added_column(out,'L# • Extracted')]=[v[0] for v in values]
    out[added_column(out,'L# • Review')]=[v[1] for v in values]
    return out


def key(value):return normalize(value).casefold()


def name_parts(value):
    value=normalize(value)
    if ',' in value:
        last,first=value.split(',',1);value=first.strip()+' '+last.strip()
    words=value.replace(',',' ').split()
    return (key(words[0]),key(words[-1])) if words else ('','')


class Matcher:
    def __init__(self,reference,mapping):
        if not mapping.get('id') or mapping['id'] not in reference:raise ValueError('Map the reference L# column.')
        for field,col in mapping.items():
            if col and col not in reference:raise ValueError('Missing reference column: '+col)
        self.index={k:defaultdict(list) for k in ['email','phone','direct','alternate']}
        self.ids=[normalize(v) for v in reference[mapping['id']]]
        self.origins=[text(v) for v in reference[mapping['origin']]] if mapping.get('origin') else [f'Reference row {i+2}' for i in range(len(reference))]
        for pos,(_,row) in enumerate(reference.iterrows()):
            get=lambda field:key(row[mapping[field]]) if mapping.get(field) else ''
            given=get('given');family=get('surname');email=get('email');full=get('full')
            if full:self.index['direct'][full].append(pos)
            if full and not (given and family):given,family=name_parts(full)
            if email:self.index['email'][email].append(pos)
            if given and family:
                self.index['direct'][given+' '+family].append(pos)
                for part in family.split('-'):
                    part=part.strip()
                    if part:self.index['alternate'][(given,part)].append(pos)
            if mapping.get('phone'):
                number=''.join(c for c in text(row[mapping['phone']]) if c in '0123456789')
                if number:self.index['phone'][number].append(pos)

    def resolve(self,row,mapping,phone_mode='formula',first_match=False):
        get=lambda f:normalize(row[mapping[f]]) if mapping.get(f) else ''
        service=get('service')
        if re.search(r'cancel(?:l)?ed',service,re.I):return 'DELETE','Cancelled service','',0,''
        email=get('email');phone=get('phone');name=get('name')
        if not name and not email:name=service.split(' - ',1)[1].strip() if ' - ' in service else ''
        first,last=name_parts(name)
        alt=set()
        for given,family in [(first,last),(last,first)]:
            for part in family.split('-'):
                alt.update(self.index['alternate'].get((given,part.strip()),[]))
        phone_hits=self.index['email'].get(key(phone),[]) if phone_mode=='formula' else self.index['phone'].get(''.join(c for c in phone if c in '0123456789'),[])
        stages=[('Email',self.index['email'].get(key(email),[]) if email else []),
                ('Phone value in email column' if phone_mode=='formula' else 'Phone',phone_hits if phone else []),
                ('Full name',self.index['direct'].get(key(name),[]) if name else []),
                ('First/last name',sorted(alt) if name else [])]
        for method,hits in stages:
            if not hits:continue
            hits=list(dict.fromkeys(hits))
            candidates=list(dict.fromkeys(self.ids[i] for i in hits))
            origins=' | '.join(dict.fromkeys(self.origins[i] for i in hits))
            if len(candidates)>1 and not first_match:return 'CHECK SLATE','Ambiguous '+method,' | '.join(candidates),len(hits),origins
            chosen=candidates[0]
            if not valid_id(chosen):return 'CHECK SLATE','Invalid reference L# ('+method+')',' | '.join(candidates),len(hits),origins
            return chosen,method+(' • first reference row' if len(candidates)>1 else ''),' | '.join(candidates),len(hits),origins
        fallback=get('fallback')
        if valid_id(fallback):return fallback,'Existing L# fallback','',0,''
        return 'CHECK SLATE','Invalid fallback L#' if fallback else 'No match','',0,''


def match_rows(frame,reference,mapping,reference_mapping,phone_mode='formula',first_match=False):
    for field in ['service','email','phone','name','fallback']:
        if mapping.get(field) and mapping[field] not in frame:raise ValueError('Missing customer column: '+mapping[field])
    if not any(mapping.values()):raise ValueError('Map at least one customer column.')
    if phone_mode=='phone' and not reference_mapping.get('phone'):raise ValueError('Map the reference phone column for phone-to-phone matching.')
    matcher=Matcher(reference,reference_mapping)
    values=[matcher.resolve(row,mapping,phone_mode,first_match) for _,row in frame.iterrows()]
    out=frame.copy()
    for i,name in enumerate(['Identity • Result','Identity • Match reason','Identity • Candidate IDs','Identity • Reference rows','Identity • Sources']):
        out[added_column(out,name)]=[v[i] for v in values]
    return out


def match_many(frame,references,mapping,phone_mode='formula',first_match=False):
    """references: ordered {frame, mapping, label} entries, each independently mapped."""
    if not references:raise ValueError('Choose at least one reference file.')
    combined=[];has_phone=False
    for entry in references:
        ref=entry['frame'];fields=entry['mapping'];label=entry.get('label','Reference')
        if not fields.get('id'):raise ValueError(label+': map an L# column.')
        if not (fields.get('email') or fields.get('phone') or fields.get('full') or (fields.get('given') and fields.get('surname'))):
            raise ValueError(label+': map email, phone, full name, or both first and last names.')
        data={}
        for field in ['id','email','phone','given','surname','full']:
            col=fields.get(field)
            if col and col not in ref:raise ValueError(label+': missing column '+col)
            data[field]=ref[col].tolist() if col else ['']*len(ref)
        has_phone=has_phone or bool(fields.get('phone'))
        data['origin']=[f'{label} • row {i+2}' for i in range(len(ref))]
        combined.append(pd.DataFrame(data))
    if phone_mode=='phone' and not has_phone:raise ValueError('Map a phone column in at least one reference file.')
    canonical=pd.concat(combined,ignore_index=True)
    return match_rows(frame,canonical,mapping,{field:field for field in canonical},phone_mode,first_match)


def capitalize_name(value,lower_remaining=True):
    """Capitalize each name part without reordering or repairing its text."""
    parts=re.split(r'([\s,\-\u2010-\u2015]+)',text(value))
    result=[]
    for part in parts:
        updated=part.lower() if lower_remaining else part
        first=next((i for i,char in enumerate(updated) if char.isalpha()),None)
        if first is not None:updated=updated[:first]+updated[first].upper()+updated[first+1:]
        result.append(updated)
    return ''.join(result)


SUFFIXES={'jr':'Jr','jr.':'Jr.','sr':'Sr','sr.':'Sr.','ii':'II','iii':'III','iv':'IV','v':'V','vi':'VI','2nd':'2nd','3rd':'3rd'}
APOSTROPHES="'\u2019"
PARTICLES={'van','von','der','den','de','del','della','da','di','du','la','le','bin','binti','al','el','ter','ten','dos','das','y'}


def _smart_token(original):
    """One name token. Returns (text, uncertain)."""
    if not original or not any(c.isalpha() for c in original):return original,False
    low=original.lower()
    if low in SUFFIXES:return SUFFIXES[low],False
    if original==low and low in PARTICLES:return original,False  # van der Berg, de la Cruz, bin Salman: as written
    letters=[c for c in original if c.isalpha()]
    mixed=any(c.isupper() for c in letters) and any(c.islower() for c in letters)
    if mixed and original[0].isupper() if original[0].isalpha() else mixed:
        return original,False  # capitals that look intentional: DeShawn, MacArthur, LaToya, McDonald
    out=capitalize_name(original)
    uncertain=False
    for mark in APOSTROPHES:  # O'Neil, D'Angelo, L'Oreal; Na'ryiah keeps its lowercase
        if mark in out:
            head,_,tail=out.partition(mark)
            if len(head)==1 and head.lower() in 'odl' and tail:out=head+mark+tail[0].upper()+tail[1:]
            elif tail:uncertain=True
    if re.fullmatch(r'Mc[a-z]{2,}',out):out='Mc'+out[2].upper()+out[3:]
    elif re.fullmatch(r'Mac[a-z]{3,}',out):uncertain=True  # MacArthur or Mackey: left for review
    return out,uncertain


def smart_capitalize_name(value):
    """Capitalize a name using common rules; returns (name, needs_review)."""
    parts=re.split(r'([\s,\-\u2010-\u2015]+)',text(value))
    result=[];review=False
    for part in parts:
        if re.fullmatch(r'[\s,\-\u2010-\u2015]*',part):result.append(part);continue
        fixed,uncertain=_smart_token(part);result.append(fixed);review|=uncertain
    return ''.join(result),review


def capitalize_names(frame,columns,lower_remaining=True,smart=False):
    if not columns:raise ValueError('Select at least one name column.')
    missing=[c for c in columns if c not in frame]
    if missing:raise ValueError('Missing name columns: '+', '.join(missing))
    out=frame.copy()
    for col in columns:
        if smart:
            pairs=[smart_capitalize_name(v) for v in frame[col]];fixed=[p[0] for p in pairs]
            notes=[('Changed' if text(b)!=a else 'Unchanged')+(' \u2022 CHECK ENCODING: use Repair broken characters first' if suspicious(text(b)) else ' \u2022 CHECK NAME CASE: unusual name, confirm capitals' if r else '') for b,(a,r) in zip(frame[col],pairs)]
            out[added_column(out,col+' \u2022 Capitalized')]=fixed;out[added_column(out,col+' \u2022 Case review')]=notes;continue
        fixed=frame[col].map(lambda value:capitalize_name(value,lower_remaining))
        notes=[]
        for before,after in zip(frame[col],fixed):
            before=text(before);note='Changed' if before!=after else 'Unchanged'
            if suspicious(before):note+=' \u2022 CHECK ENCODING: use Repair names / text first'
            elif lower_remaining:
                tokens=re.split(r'[\s,\-\u2010-\u2015]+',before)
                special=any("'" in token or '\u2019' in token or (not token.isupper() and any(c.isupper() for c in token[1:])) for token in tokens)
                if special:note+=' \u2022 CHECK NAME CASE: apostrophe or internal capitals'
            notes.append(note)
        out[added_column(out,col+' \u2022 Capitalized')]=fixed
        out[added_column(out,col+' \u2022 Case review')]=notes
    return out


def clean_name_punctuation(frame,columns,remove_word_end=True):
    if not columns:raise ValueError('Select at least one name column.')
    out=frame.copy()
    for col in columns:
        fixed=[];notes=[]
        for value in frame[col]:
            original=text(value)
            updated=re.sub(r"(?<=[^\W\d_])['’‘]+(?=$|[\s,])",'',original) if remove_word_end else original
            note='Changed: removed word-ending apostrophe' if updated!=original else 'Unchanged'
            questionable=any(not (c.isalpha() or c.isspace() or unicodedata.category(c).startswith('M') or c in "'’‘ʼ\u02bb-‐‑–—,." ) for c in updated)
            if questionable or re.search(r"['’‘]{2,}|(?:^|\s)[-‐‑–—]|[-‐‑–—](?:$|\s)",updated):
                note+=' • CHECK NAME PUNCTUATION: retained uncertain characters'
            if suspicious(original):note+=' • CHECK ENCODING: repair text first'
            fixed.append(updated);notes.append(note)
        out[added_column(out,col+' • Punctuation cleaned')]=fixed
        out[added_column(out,col+' • Punctuation review')]=notes
    return out


def order_full_name(value,target='surname_first',surname_words=1):
    original=text(value)
    if not original.strip():return original,'Blank'
    if original.count(',')>1:return original,'CHECK NAME ORDER: multiple commas; use separate columns'
    has_comma=',' in original
    if target=='surname_first' and has_comma:
        last,given=original.split(',',1)
        return (original,'Already surname first') if last.strip() and given.strip() else (original,'CHECK NAME ORDER: missing name part')
    if target=='given_first' and not has_comma:return original,'No comma: kept unchanged (assumed given-first)'
    if has_comma:
        last,given=original.split(',',1)
        if not last.strip() or not given.strip():return original,'CHECK NAME ORDER: missing name part'
        return ' '.join((given.strip()+' '+last.strip()).split()),'Converted comma-separated name'
    words=original.split()
    if surname_words<1:raise ValueError('Surname word count must be at least one.')
    if len(words)<=surname_words:return original,'CHECK NAME ORDER: not enough given-name words'
    if words[-1].rstrip('.').upper() in ['JR','SR','II','III','IV','V']:
        return original,'CHECK NAME ORDER: suffix detected; use separate columns'
    last=' '.join(words[-surname_words:]);given=' '.join(words[:-surname_words])
    return last+', '+given,f'CHECK NAME ORDER: assumed last {surname_words} word(s) are surname'


def reorder_names(frame,target='surname_first',column=None,first=None,middle=None,last=None,surname_words=1):
    if target not in ['surname_first','given_first']:raise ValueError('Choose a valid name order.')
    out=frame.copy();values=[];notes=[]
    if column:
        for value in frame[column]:
            fixed,note=order_full_name(value,target,surname_words);values.append(fixed);notes.append(note)
        label=column
    else:
        if not first or not last:raise ValueError('Map both first-name and last-name columns.')
        mapped=[c for c in [first,middle,last] if c]
        if len(set(mapped))!=len(mapped):raise ValueError('Map different columns for first, middle and last names.')
        if any(c not in frame for c in mapped):raise ValueError('One or more mapped name columns are missing.')
        for _,row in frame.iterrows():
            given=' '.join(text(row[first]).split());family=' '.join(text(row[last]).split())
            mid=' '.join(text(row[middle]).split()) if middle else ''
            first_middle=' '.join(v for v in [given,mid] if v)
            if not first_middle and not family:fixed='';note='Blank'
            elif not given or not family:
                fixed=' '.join(v for v in [first_middle,family] if v);note='CHECK NAME ORDER: missing first or last name'
            else:
                fixed=family+', '+first_middle if target=='surname_first' else first_middle+' '+family;note='Built from mapped name columns'
            values.append(fixed);notes.append(note)
        label='Name'
    out[added_column(out,label+' • '+('Last, First Middle' if target=='surname_first' else 'First Middle Last'))]=values
    out[added_column(out,label+' • Order review')]=notes
    return out


def merge_tool_result(base,result,write_back=None,selected_rows=None):
    """Apply an optional result-to-source mapping and optional row scope."""
    updated=result.copy()
    for source,label in (write_back or {}).items():
        generated=next((c for c in updated if c not in base and (c==label or c.startswith(label+' ('))),None)
        if generated is not None:
            updated[source]=updated[generated];updated=updated.drop(columns=[generated])
    if selected_rows is None:return updated
    out=base.copy()
    for col in updated:
        if col not in out:out[col]=''
        out[col]=out[col].astype(object)
        out.loc[updated.index,col]=updated[col].astype(object)
    out.attrs['workbench_review_columns']=list(dict.fromkeys([*base.attrs.get('workbench_review_columns',[]),*updated.attrs.get('workbench_review_columns',[])]))
    if 'workbench_numeric_columns' in updated.attrs:
        out.attrs['workbench_numeric_columns']=[c for c in out if c in updated.attrs['workbench_numeric_columns'] or (c not in updated and c in base.attrs.get('workbench_numeric_columns',[]))]
    return out
