from pathlib import Path
import tempfile
import unittest
import pandas as pd
from workbench.core.history import TableSession
from workbench.core.files import data_only,write_copy

class CleanExportTests(unittest.TestCase):
    def example(self):
        frame=pd.DataFrame({'Name':['José'],'Name • Review':['Changed'],'Identity • Result':['L12345678']})
        frame.attrs['workbench_review_columns']=['Name • Review'];return frame
    def test_only_diagnostics_removed(self):
        frame=self.example();out=data_only(frame);self.assertEqual(list(out),['Name','Identity • Result']);self.assertIn('Name • Review',frame)
    def test_source_column_with_similar_name_stays(self):
        frame=pd.DataFrame({'Name • Review':['User data']});self.assertEqual(list(data_only(frame)),['Name • Review'])
    def test_rename_and_undo_keep_diagnostic_identity(self):
        session=TableSession();session.reset(self.example());session.rename({'Name • Review':'Notes'});self.assertNotIn('Notes',data_only(session.df));session.undo();self.assertNotIn('Name • Review',data_only(session.df));session.redo();self.assertNotIn('Notes',data_only(session.df))
    def test_csv_and_excel_exports_are_clean(self):
        with tempfile.TemporaryDirectory() as folder:
            for suffix in ['.csv','.xlsx']:
                path=Path(folder)/('result'+suffix);write_copy(self.example(),path,[])
                out=pd.read_csv(path) if suffix=='.csv' else pd.read_excel(path)
                self.assertEqual(list(out),['Name','Identity • Result'])
