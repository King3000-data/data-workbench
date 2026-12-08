"""The single tool catalog: what each tool is called, where it lives and what it asks for.

The studio builds every settings form from these schemas, so a tool is defined once
and the interface follows. Older operation names stay runnable for saved workflows but
are not listed (see LEGACY).

Parameter types: text, textarea, number, bool, choice, column, columns, list, pairs,
mapping (role -> columns), names (one output name per selected column).
`show` hides a parameter unless another parameter has one of the given values.
"""
from copy import deepcopy
import json
from pathlib import Path
from . import rules

GROUPS = [
    ('clean', 'Clean text', 'Fix spacing, case, encoding and punctuation'),
    ('extract', 'Extract & split', 'Pull values out of messy text, split or merge columns'),
    ('ids', 'IDs & contacts', 'Standardize IDs, phones and emails'),
    ('match', 'Match & lookup', 'Bring data in from other tables and compare them'),
    ('quality', 'Duplicates & checks', 'Find duplicates and flag invalid values'),
    ('numbers', 'Numbers & dates', 'Convert, format and calculate'),
    ('reshape', 'Reshape & summarize', 'Sort, group, pivot and unpivot'),
]

# Older operations kept only so saved workflows from 3.x-6.x still run.
LEGACY = {
    'identity': 'lookup_records', 'match': 'join', 'flag_match': 'join', 'merge': 'combine',
    'extract': 'extract_values', 'fill': 'combine', 'compare': 'compare_all', 'profile': None,
}

CONDITIONS = ['Always', 'Is blank', 'Is not blank', 'Equals', 'Does not equal', 'Contains',
              'Does not contain', 'Matches pattern', 'Greater than', 'Less than']


def P(key, label, type='text', default=None, **extra):
    item = {'key': key, 'label': label, 'type': type}
    if default is not None:
        item['default'] = default
    item.update(extra)
    return item


OUT = lambda default: P('output', 'New column name', 'text', default, required=True)
REPLACE = P('replace', 'Allow overwriting an existing column with this name', 'bool', False)
# for tools that write a result per row: fill an existing column instead of only making a new one, and say what to
# write when nothing matches (run Find person & return against one workbook, then another: the second fills the gaps)
FILL = [P('write_where', 'If the column already exists', 'choice', 'Fill blank and No match cells',
          choices=['Fill blank and No match cells', 'Fill blank cells only', 'Replace every cell'],
          help='"No match" also covers #N/A and Not found. A new column is simply written.'),
        P('no_match_text', 'When nothing matches, write', 'choice', 'No match', choices=['No match', 'Leave blank', 'Custom text']),
        P('no_match_custom', 'Text to write', 'text', 'Not found', show={'no_match_text': ['Custom text']})]
ALSO_NO_MATCH = P('also_no_match', 'Also fill cells that say No match (or #N/A, Not found)', 'bool', False)


def _tools():
    idl = rules.id_label()
    return [
    # ------------------------------------------------------------- Clean text
    dict(id='trim', label='Trim spaces', group='clean', icon='␣',
         description='Remove leading, trailing and repeated spaces.',
         columns={'min': 1}, params=[]),
    dict(id='repair', label='Repair broken characters', group='clean', icon='Ã',
         description='Fix text that was decoded with the wrong encoding (for example JosÃ© → José).',
         columns={'min': 1}, params=[
             P('misdecoded_as', 'Text was wrongly read as', 'choice', '', choices=['', 'cp1252', 'latin-1', 'cp1250', 'cp1251', 'cp437', 'mac_roman'], help='Leave blank for automatic repair.'),
             P('intended', 'Intended encoding', 'choice', 'utf-8', choices=['utf-8', 'cp1252', 'latin-1'], show={'misdecoded_as': ['cp1252', 'latin-1', 'cp1250', 'cp1251', 'cp437', 'mac_roman']}),
             P('replacements', 'Extra find → replace pairs', 'pairs', [], help='Applied after automatic repair.')]),
    dict(id='proper', label='Capitalize names', group='clean', icon='Aa',
         description='Capitalize names properly: JANE O\u2019NEIL → Jane O\u2019Neil, mcdonald jr → McDonald Jr. Unusual names are flagged for review.',
         columns={'min': 1}, params=[
             P('name_rules', 'Use name rules (O\u2019Neil, McDonald, Jr., III; keeps capitals like DeShawn)', 'bool', True),
             P('lower_remaining', 'Lowercase the remaining letters', 'bool', True, show={'name_rules': [False]})]),
    dict(id='lower', label='lowercase', group='clean', icon='a', description='Convert text to lowercase.', columns={'min': 1}, params=[]),
    dict(id='upper', label='UPPERCASE', group='clean', icon='A', description='Convert text to uppercase.', columns={'min': 1}, params=[]),
    dict(id='punctuation', label='Clean name punctuation', group='clean', icon="'",
         description="Remove stray word-ending apostrophes; internal apostrophes, accents and hyphens stay.",
         columns={'min': 1}, params=[P('remove_word_end', 'Remove word-ending apostrophes', 'bool', True)]),
    dict(id='replace', label='Find & replace', group='clean', icon='⇄',
         description='Replace literal text in the selected columns.',
         columns={'min': 1}, params=[
             P('find', 'Find', 'text', '', required=True), P('replacement', 'Replace with', 'text', ''),
             P('case_sensitive', 'Match case', 'bool', True)]),
    dict(id='name_order', label='Change name order', group='clean', icon='⇆',
         description='Switch between "Last, First Middle" and "First Middle Last".',
         columns={'min': 0, 'max': 1, 'label': 'Full name column'}, params=[
             P('order', 'Write names as', 'choice', 'Last, First Middle', choices=['Last, First Middle', 'First Middle Last']),
             P('name_source', 'Names come from', 'choice', 'Full name column', choices=['Full name column', 'Separate name columns']),
             P('surname_words', 'Words in the last name', 'number', 1, min=1, max=4, show={'name_source': ['Full name column']}),
             P('first', 'First name column', 'column', '', show={'name_source': ['Separate name columns']}),
             P('middle', 'Middle name column (optional)', 'column', '', show={'name_source': ['Separate name columns']}),
             P('last', 'Last name column', 'column', '', show={'name_source': ['Separate name columns']}),
             OUT('Formatted name'), P('replace', 'Allow overwriting (including the source column)', 'bool', False)]),
    # ------------------------------------------------------- Extract & split
    dict(id='extract_values', label='Extract values', group='extract', icon='⌕',
         description=f'Pull emails, phones, {idl}s, URLs or custom captures out of free text into a new column.',
         columns={'min': 1}, params=[
             P('mode', 'Extract', 'choice', 'Emails', choices=['Emails', 'Phone numbers', 'LNumbers', 'URLs', 'After delimiter', 'Before delimiter', 'Between delimiters', 'Regular expression'], labels={'LNumbers': idl + 's'}),
             P('take', 'Keep', 'choice', 'All unique', choices=['All unique', 'First', 'Last'], show={'mode': ['Emails', 'Phone numbers', 'LNumbers', 'URLs', 'Regular expression']}),
             P('separator', 'Separator between multiple values', 'text', '; ', show={'take': ['All unique']}),
             P('delimiter', 'Delimiter', 'text', ' - ', show={'mode': ['After delimiter', 'Before delimiter', 'Between delimiters']}),
             P('end_delimiter', 'Closing delimiter', 'text', ';', show={'mode': ['Between delimiters']}),
             P('occurrence', 'Use the', 'choice', 'Last', choices=['First', 'Last'], suffix='occurrence', show={'mode': ['After delimiter', 'Before delimiter', 'Between delimiters']}),
             P('pattern', 'Capture pattern (regex with one group)', 'text', r'Code:\s*([^;\n]+)', show={'mode': ['Regular expression']}),
             P('repair_spacing', 'Repair spaces around @ and dots', 'bool', False, show={'mode': ['Emails']}),
             P('deobfuscate', 'Turn [at] / [dot] into @ / .', 'bool', False, show={'mode': ['Emails']}),
             P('lowercase', 'Lowercase emails', 'bool', True, show={'mode': ['Emails']}),
             P('required_text', 'Only rows containing', 'text', '', advanced=True),
             P('excluded_text', 'Skip rows containing (use | between words)', 'text', '', advanced=True),
             P('ignore_case', 'Ignore case', 'bool', True, advanced=True),
             OUT('Extracted value'), *FILL]),
    dict(id='extract_names', label='Extract names', group='extract', icon='👤',
         description='Extract a person\'s name after, before or between delimiters, only when your conditions are met.',
         columns={'min': 1, 'max': 1}, params=[
             P('mode', 'Find the name', 'choice', 'After delimiter', choices=['After delimiter', 'Before delimiter', 'Between delimiters', 'Regular expression']),
             P('delimiter', 'Delimiter (spaces count)', 'text', ' - ', show={'mode': ['After delimiter', 'Before delimiter', 'Between delimiters']}),
             P('end_delimiter', 'Closing delimiter', 'text', ';', show={'mode': ['Between delimiters']}),
             P('occurrence', 'Use the', 'choice', 'Last', choices=['First', 'Last'], suffix='occurrence'),
             P('pattern', 'Capture pattern', 'text', r'Name:\s*([^;\n]+)', show={'mode': ['Regular expression']}),
             P('two_parts', 'Require at least first and last name', 'bool', True),
             P('reject_digits', 'Reject results containing digits', 'bool', True),
             P('when_blank', 'Only when this column is blank', 'column', '', advanced=True),
             P('otherwise', 'Otherwise write', 'choice', 'No match', choices=['No match', 'Keep condition column value'], advanced=True),
             P('required_text', 'Only rows containing', 'text', '', advanced=True),
             P('excluded_text', 'Skip rows containing (use | between words)', 'text', '', advanced=True),
             P('ignore_case', 'Ignore case', 'bool', True, advanced=True),
             OUT('Extracted name'), *FILL]),
    dict(id='split', label='Split column', group='extract', icon='⫼',
         description='Split one column into several new columns at a separator.',
         columns={'min': 1, 'max': 1}, params=[
             P('separator', 'Split at', 'text', ';', required=True),
             P('outputs', 'New column names', 'list', ['Part 1', 'Part 2'], required=True, help='One name per part; the last part keeps any remaining text.'),
             REPLACE]),
    dict(id='combine', label='Combine / fill columns', group='extract', icon='⊕',
         description='Join columns, take the first/last non-blank value, or fill blanks in a target from other columns.',
         columns={'min': 0, 'label': 'Source columns (in priority order)'}, params=[
             P('method', 'How', 'choice', 'Join values', choices=['Join values', 'First nonblank', 'Last nonblank', 'Specific column', 'Fixed value']),
             P('separator', 'Join with', 'text', '; ', show={'method': ['Join values']}),
             P('unique', 'Keep each value once', 'bool', True, show={'method': ['Join values']}),
             P('pick_column', 'Copy from', 'column', '', show={'method': ['Specific column']}, from_selection=True),
             P('value', 'Fixed value', 'text', '', show={'method': ['Fixed value']}),
             P('output', 'Target column (new or existing)', 'column_or_new', 'Combined', required=True),
             P('write_mode', 'When the target has a value', 'choice', 'Fill blanks and No match', choices=['Fill blanks and No match', 'Fill blanks only', 'Replace with nonblank result', 'Replace even with blank result']),
             P('value_kind', 'Treat values as', 'choice', 'Cell values', choices=['Cell values', 'LNumbers'], labels={'LNumbers': idl + 's (keep valid IDs only)'}, advanced=True),
             P('trim_sources', 'Trim source values', 'bool', True, advanced=True),
             P('blank_values', 'Also treat these as blank', 'list', [], advanced=True, help='For example: N/A, none, -'),
             P('condition', 'Only rows where', 'condition', {'operator': 'Always'}, advanced=True)]),
    dict(id='fill_down', label='Fill down', group='extract', icon='↓',
         description='Fill blank cells with the value above.', columns={'min': 1}, params=[ALSO_NO_MATCH]),
    dict(id='fill_up', label='Fill up', group='extract', icon='↑',
         description='Fill blank cells with the value below.', columns={'min': 1}, params=[ALSO_NO_MATCH]),
    # --------------------------------------------------------- IDs & contacts
    dict(id='normalize_id', label=f'Normalize {idl}s', group='ids', icon='#',
         description=f'Standardize standalone {idl}s to {rules.format_id("0" * rules.current()["id"]["digits"])} form; invalid values are flagged.',
         columns={'min': 1}, params=[]),
    dict(id='phone', label='Normalize phones', group='ids', icon='☎',
         description=f'Format phone numbers as {rules.current()["phone"]["format"] or "digits"} with any extension.',
         columns={'min': 1}, params=[]),
    dict(id='clean_email', label='Clean emails', group='ids', icon='@',
         description='Trim and lowercase email addresses.', columns={'min': 1}, params=[]),
    dict(id='route_values', label='Move misplaced values', group='ids', icon='↦',
         description=f'Copy recognized emails, phones or {idl}s found in the wrong columns into the right ones.',
         columns={'min': 1}, params=[
             P('routing_mode', 'Write to', 'choice', 'Separate output columns', choices=['Separate output columns', 'Fill blank destinations']),
             P('route_destinations', 'Destinations', 'mapping_names', {'Email': 'Extracted Email', 'Phone': 'Extracted Phone', 'LNumber': 'Extracted ' + idl},
               roles={'Email': 'Emails go to', 'Phone': 'Phones go to', 'LNumber': idl + 's go to', 'Possible name': 'Possible names go to'}),
             P('no_match_blank', 'Leave unmatched cells blank', 'bool', True, advanced=True)]),
    dict(id='realign_rows', label='Fix shifted rows', group='ids', icon='⇆',
         description='Find rows whose cells slid one or two columns over part-way across (from a bad export or paste) and move them back. Only blank cells are dropped.',
         columns={'min': 0, 'max': 0}, params=[]),
    # --------------------------------------------------------- Match & lookup
    dict(id='lookup_records', label='Find person & return', group='match', icon='🔎',
         description=f'Identify people across tables by {idl}, email, phone or name (order and case ignored) and return a value. A typed {idl} is checked against the name, and every row says how it was matched.',
         columns={'min': 0, 'max': 0}, params=[
             P('record_mapping', 'In this table, identify people by', 'mapping', {}, roles={'id': idl, 'email': 'Email', 'phone': 'Phone', 'name': 'Full name', 'first': 'First name', 'middle': 'Middle name', 'last': 'Last name', 'service': 'Service text ("… - Name")'}),
             P('first_last', 'Allow first + last name matches', 'bool', True, advanced=True),
             P('service_fallback', 'Use the name after " - " in Service text when names are blank', 'bool', True, advanced=True),
             P('scan_all', f'Also scan every column for emails / {idl}s', 'bool', False, advanced=True),
             P('cancelled_delete', 'Write DELETE for cancelled services', 'bool', False, advanced=True),
             P('conflict_rule', f'When the typed {idl} and the email or name point to different people', 'choice', 'Flag for review',
               choices=['Flag for review', 'Use the typed ID', 'Use the best name match'],
               labels={'Use the typed ID': f'Use the typed {idl}'}, advanced=True),
             P('keep_unlisted_ids', f'Keep a typed {idl} that is not in the other table (flagged)', 'bool', True, advanced=True),
             OUT('Matched ' + idl), *FILL],
         refs={'kind': 'record', 'multi': True, 'values': 'one'}),
    dict(id='join', label='Lookup / return fields', group='match', icon='⋈',
         description='Match rows on exact keys and return one or more columns from another table (like XLOOKUP).',
         columns={'min': 0, 'max': 0}, params=[
             P('return_mode', 'Return', 'choice', 'Values', choices=['Values', 'Combined values', 'Match flag'], labels={'Values': 'Each column separately', 'Combined values': 'All matches in one column', 'Match flag': 'Just Match / No match'}),
             P('prefix', 'Prefix for returned columns', 'text', 'Reference ', show={'return_mode': ['Values']}),
             P('output', 'New column name', 'text', 'Matched value', show={'return_mode': ['Combined values', 'Match flag']}),
             *FILL],
         refs={'kind': 'keys', 'multi': 'when:return_mode!=Values', 'values': 'many_or_none'}),
    dict(id='update', label='Fill from another table', group='match', icon='⤵',
         description='Fill (or replace) columns in this table with values from matching rows in another table.',
         columns={'min': 0, 'max': 0}, params=[
             P('mode', 'Write', 'choice', 'Fill blanks and No match', choices=['Fill blanks and No match', 'Fill blanks', 'Replace with nonblank source'])],
         refs={'kind': 'keys', 'multi': True, 'values': 'destinations'}),
    dict(id='append', label='Append rows', group='match', icon='⊞', table=True,
         description='Stack another table\'s rows under this one. Columns are matched by name.',
         columns={'min': 0, 'max': 0}, params=[], refs={'kind': 'append', 'multi': True}),
    dict(id='compare_columns', label='Compare two columns', group='match', icon='≟',
         description='Compare column A with column B on the same row, or look for A anywhere in B.',
         columns={'min': 2, 'max': 2, 'label': 'Column A, then column B'}, params=[
             P('mode', 'Compare', 'choice', 'Same row', choices=['Same row', 'Anywhere in column B']),
             P('result', 'Write', 'choice', 'Status', choices=['Status', 'Matching values', 'Differences']),
             P('unit', 'Compare', 'choice', 'Whole cell', choices=['Whole cell', 'LNumbers in each cell'], labels={'LNumbers in each cell': idl + 's in each cell'}),
             P('case_sensitive', 'Match case', 'bool', False), P('trim', 'Ignore surrounding spaces', 'bool', True),
             OUT('Comparison'), REPLACE]),
    dict(id='compare_all', label='Compare tables', group='match', icon='Δ', table=True,
         description='Compare this (current) table with an earlier version: Added, Removed, Changed, Unchanged.',
         columns={'min': 0, 'label': 'Columns to compare (optional)'}, params=[
             P('include_removed', 'Add rows that were removed', 'bool', True), OUT('Change status'), REPLACE],
         refs={'kind': 'keys', 'multi': False, 'values': 'compare'}),
    # ---------------------------------------------------- Duplicates & checks
    dict(id='duplicates', label='Count duplicates', group='quality', icon='⧉',
         description='Count how many other rows share the same key (optionally across other tables).',
         columns={'min': 1, 'label': 'Key columns'}, params=[
             P('include_main', 'Count within this table', 'bool', True),
             P('total', 'Write the total count instead of "other" rows', 'bool', False),
             OUT('Duplicate count'), REPLACE],
         refs={'kind': 'keys', 'multi': True, 'values': 'none', 'optional': True}),
    dict(id='deduplicate', label='Remove duplicates', group='quality', icon='✂',
         description='Keep one row per key. Rows with a blank key are always kept.',
         columns={'min': 1, 'label': 'Key columns'}, params=[
             P('keep', 'Keep the', 'choice', 'first', choices=['first', 'last'], labels={'first': 'First occurrence', 'last': 'Last occurrence'})]),
    dict(id='required', label='Check required', group='quality', icon='!', check=True,
         description='Flag blank cells in the quality report.', columns={'min': 1}, params=[]),
    dict(id='email', label='Check emails', group='quality', icon='✉', check=True,
         description='Flag badly formed email addresses in the quality report.', columns={'min': 1}, params=[]),
    dict(id='pattern', label='Check pattern', group='quality', icon='.*', check=True,
         description='Flag cells that do not fully match a regular expression.',
         columns={'min': 1}, params=[P('pattern', 'Pattern', 'text', '', required=True, help='Example: L[0-9]{8}')]),
    dict(id='allowed', label='Check allowed values', group='quality', icon='☑', check=True,
         description='Flag cells that are not in your list of allowed values.',
         columns={'min': 1}, params=[P('allowed', 'Allowed values', 'list', [], required=True, suggest='distinct')]),
    # -------------------------------------------------------- Numbers & dates
    dict(id='numeric', label='Convert to numbers', group='numbers', icon='123',
         description='Turn numeric text into numbers; invalid values are flagged.',
         columns={'min': 1}, params=[P('thousands', 'Recognize thousands separators (1,234)', 'bool', False)]),
    dict(id='date', label='Parse dates', group='numbers', icon='📅',
         description='Convert recognized dates to ISO values. Unparseable values stay visible by default.',
         columns={'min': 1}, params=[
             P('format', 'Input format', 'choice', 'Automatic', choices=['Automatic', 'MM/DD/YYYY', 'DD/MM/YYYY', 'YYYY-MM-DD', '%m/%d/%Y %H:%M', '%d-%b-%Y', '%B %d, %Y'], labels={'%m/%d/%Y %H:%M': 'MM/DD/YYYY HH:MM', '%d-%b-%Y': 'DD-Mon-YYYY', '%B %d, %Y': 'Month D, YYYY'}),
             P('dayfirst', 'Day comes first (31/12/2025)', 'bool', rules.day_first(), show={'format': ['Automatic']}),
             P('on_invalid', 'Unparseable values', 'choice', 'Keep original', choices=['Keep original', 'Blank invalid values']),
             P('remove_time', 'Remove times', 'bool', False)]),
    dict(id='format', label='Format cells', group='numbers', icon='¶',
         description='Change how dates, numbers and currency display; optionally remove times from the values.',
         columns={'min': 1}, params=[
             P('format_category', 'Category', 'choice', 'Date', choices=['General', 'Number', 'Currency', 'Accounting', 'Date', 'Time', 'Percentage', 'Fraction', 'Scientific', 'Text', 'Custom']),
             P('code', 'Format code', 'text', 'mm/dd/yyyy', suggest='format_codes'),
             P('dayfirst', 'Day comes first when reading dates', 'bool', rules.day_first(), show={'format_category': ['Date', 'Time']}),
             P('remove_time', 'Remove times from values', 'bool', False, show={'format_category': ['Date']})]),
    dict(id='formula', label='Formula column', group='numbers', icon='ƒx',
         description='Calculate a new column with Excel-style formulas. Refer to columns as [Column name].',
         columns={'min': 0, 'max': 0}, params=[
             P('formula', 'Formula', 'formula', '', required=True, help='Example: IF([Score]>=70,"Pass","Fail")'),
             OUT('Calculated'), REPLACE,
             P('mode', 'Calculate', 'choice', 'Each row', choices=['Each row', 'Spill array'], labels={'Spill array': 'Once, spilling a result table (like Excel dynamic arrays)'}, advanced=True),
             P('engine', 'Formula engine', 'choice', 'Local', choices=['Local', 'Auto', 'Desktop Excel'],
               labels={'Local': 'Built in (fast, offline)', 'Auto': 'Built in, falling back to Excel for unsupported functions', 'Desktop Excel': 'Installed Microsoft Excel (Windows)'}, advanced=True)]),
    # ---------------------------------------------------- Reshape & summarize
    dict(id='sort', label='Sort rows', group='reshape', icon='⇅', table=True,
         description='Sort by the selected columns, in order.', columns={'min': 1}, params=[
             P('descending', 'Descending', 'bool', False), P('numeric', 'Sort as numbers', 'bool', False)]),
    dict(id='group', label='Group & summarize', group='reshape', icon='Σ', table=True,
         description='One row per group with a count, sum, average, minimum or maximum.',
         columns={'min': 1, 'label': 'Group by'}, params=[
             P('aggregation', 'Summary', 'choice', 'count', choices=['count', 'sum', 'mean', 'min', 'max'], labels={'count': 'Count rows', 'sum': 'Sum', 'mean': 'Average', 'min': 'Minimum', 'max': 'Maximum'}),
             P('value', 'Of column', 'column', '', show={'aggregation': ['sum', 'mean', 'min', 'max']}),
             OUT('Count')]),
    dict(id='pivot', label='Pivot', group='reshape', icon='⊿', table=True,
         description='Turn the values of one column into headings and summarize another.',
         columns={'min': 1, 'label': 'Row keys'}, params=[
             P('pivot', 'Headings from', 'column', '', required=True), P('value', 'Values from', 'column', '', required=True),
             P('aggregation', 'Summary', 'choice', 'sum', choices=['count', 'sum', 'mean', 'min', 'max'])]),
    dict(id='unpivot', label='Unpivot', group='reshape', icon='⊾', table=True,
         description='Turn the selected columns into Field / Value rows.', columns={'min': 1, 'label': 'Columns to unpivot'}, params=[
             P('variable', 'Field column name', 'text', 'Field'), P('value_name', 'Value column name', 'text', 'Value')]),
    ]


def _examples():
    path = Path(__file__).with_name('tool_examples.json')
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


_BUILTIN, _BUILT_FOR = None, object()


def _built():
    """The catalog for the current rules (labels like 'Student number' come from Settings): rebuilt only when they change."""
    global _BUILTIN, _BUILT_FOR
    from . import rules
    if rules._cache is None:
        rules.load()
    if _BUILTIN is None or _BUILT_FOR is not rules._cache:
        _BUILTIN, _BUILT_FOR = _build_builtin(), rules._cache
    return _BUILTIN


def builtin_tools():
    """The built-in tool catalog. Built once (it never changes while running); callers get their own copy."""
    return deepcopy(_built())


def _build_builtin():
    examples = _examples()
    tools = _tools()
    for tool in tools:
        tool.setdefault('table', False)
        tool.setdefault('check', False)
        tool['builtin'] = True
        ex = examples.get(tool['id'])
        if ex:
            tool['example'] = {'before': [ex[0], *ex[1]], 'after': [ex[2], *ex[3]], 'note': ex[4]}
    return tools


def catalog(plugin_tools=()):
    """Everything the interface needs: groups and visible tools (built-in + plugins)."""
    tools = builtin_tools() + [deepcopy(t) for t in plugin_tools]
    groups = [{'id': g, 'label': label, 'description': d} for g, label, d in GROUPS]
    if plugin_tools:
        groups.append({'id': 'plugins', 'label': 'My plugins', 'description': 'Tools you added to the plugins folder'})
    return {'groups': groups, 'tools': tools, 'conditions': CONDITIONS}


def defaults(tool):
    """Default params for a tool schema."""
    return {p['key']: deepcopy(p['default']) for p in tool.get('params', []) if 'default' in p}


def find(tool_id, plugin_tools=()):
    for tool in _built():
        if tool['id'] == tool_id:
            return deepcopy(tool)
    for tool in plugin_tools:
        if tool['id'] == tool_id:
            return tool
    return None


def visible_params(tool, params):
    """Parameters that apply given current values (hidden ones are dropped before running)."""
    out = {}
    for p in tool.get('params', []):
        cond = p.get('show')
        if cond and not all(params.get(k, find_default(tool, k)) in v for k, v in cond.items()):
            continue
        if p['key'] in params:
            out[p['key']] = params[p['key']]
        elif 'default' in p:
            out[p['key']] = deepcopy(p['default'])
    for key, value in params.items():  # keep keys the schema does not list (saved workflows)
        if key not in out and not any(p['key'] == key for p in tool.get('params', [])):
            out[key] = value
    return out


def find_default(tool, key):
    return next((p.get('default') for p in tool.get('params', []) if p['key'] == key), None)


# Short names a person might type in the command bar.
KEYWORDS = {
    'trim': 'spaces whitespace strip', 'repair': 'encoding mojibake unicode garbled', 'proper': 'title case capitalize',
    'replace': 'substitute', 'extract_values': 'email phone url regex capture find', 'split': 'delimiter separate text to columns',
    'combine': 'merge concatenate join coalesce fill blanks', 'normalize_id': 'lnumber id student', 'phone': 'telephone',
    'lookup_records': 'identity match person vlookup', 'join': 'vlookup xlookup merge reference', 'update': 'fill reference',
    'append': 'stack union concat', 'compare_all': 'diff changes versions', 'duplicates': 'dupes count',
    'deduplicate': 'dedupe unique distinct remove duplicates', 'realign_rows': 'shifted misaligned offset columns moved over broken rows', 'numeric': 'number convert', 'date': 'datetime parse',
    'format': 'display currency percent', 'formula': 'calculate excel if', 'group': 'aggregate summarize count sum',
    'pivot': 'crosstab', 'unpivot': 'melt', 'sort': 'order',
}
