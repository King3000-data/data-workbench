"""Display-only spreadsheet coordinates; row 1 is headers and row 2 is first data."""
def column_letter(index):
    if index<0:raise ValueError('Column index must be nonnegative.')
    result='';index+=1
    while index:index,part=divmod(index-1,26);result=chr(65+part)+result
    return result
