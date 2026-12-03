import tempfile
from pathlib import Path
import unittest
import pandas as pd
from openpyxl import load_workbook
from workbench.core.files import write_copy

class StorageTests(unittest.TestCase):
    def test_roundtrip_excel_text_and_unicode(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'result.xlsx';data=pd.DataFrame({'ID':['L00000001','00001234'],'Name':["Na'Ryiah",'=1+1']})
            write_copy(data,path,[]);wb=load_workbook(path);ws=wb.active
            self.assertEqual(ws['A3'].value,'00001234');self.assertEqual(ws['B3'].value,'=1+1');self.assertEqual(ws['B3'].data_type,'s');self.assertEqual(ws.freeze_panes,'A2');wb.close()
    def test_protect_source(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'source.csv';path.write_text('Keep')
            with self.assertRaises(ValueError):write_copy(pd.DataFrame({'x':['new']}),path,[path])
            self.assertEqual(path.read_text(),'Keep')
    def test_csv_and_no_partial_on_error(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'result.csv';data=pd.DataFrame({'x':['é','00000001']});write_copy(data,path,[])
            pd.testing.assert_frame_equal(pd.read_csv(path,dtype=str),data)
            with self.assertRaises(ValueError):write_copy(data,Path(folder)/'wrong.txt',[])
            self.assertEqual(len(list(Path(folder).iterdir())),1)
