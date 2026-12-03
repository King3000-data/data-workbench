"""Name bindings ignore Excel quoted string literals."""
import re
PARTS=re.compile(r'("(?:[^"]|"")*")')
FIELDS=re.compile(r'\[@\[([^\]]+)\]\]|\[([^\]]+)\]')
def names(expression):
    return [m[1] or m[2] for part in PARTS.split(expression) if not part.startswith('"') for m in FIELDS.finditer(part)]
def rebind(expression,mapping):
    def replace(m):
        name=m[1] or m[2];target=mapping.get(name,name)
        return '[@['+target+']]' if m[1] is not None else '['+target+']'
    return ''.join(part if part.startswith('"') else FIELDS.sub(replace,part) for part in PARTS.split(expression))
