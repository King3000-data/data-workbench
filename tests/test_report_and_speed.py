import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

TMP = tempfile.mkdtemp(prefix='dw_report_test_')
os.environ['APPDATA'] = TMP

from workbench.core import analyze, cleanup, files, operations, predict, report, text  # noqa: E402
from tests.test_predict import students  # noqa: E402


class ReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.df = students(800)
        s1 = analyze.summarize(cls.df, {'measure': 'mean', 'value': 'GPA', 'group': 'Term', 'split': 'Level'})
        s1['forecast'] = predict.forecast(s1, 2)
        s2 = analyze.summarize(cls.df, {'measure': 'count', 'group': 'Holds'})
        _, cls.pred = predict.build(cls.df, 'Retained', 'No', ['GPA', 'Credits', 'Holds'], ['Gender'])
        cls.charts = [(s1, 'line', None), (s2, 'bar', 'Holds')]

    def test_excel_report_has_sheets_native_charts_and_numbers(self):
        from openpyxl import load_workbook
        path = Path(TMP) / 'r.xlsx'
        report.excel(path, {'table': 'students', 'rows': 800, 'filters': ['Level: UG']}, self.charts, self.pred, self.df.head(50))
        wb = load_workbook(path)
        self.assertEqual(wb.sheetnames[0], 'Summary')
        self.assertIn('Prediction', wb.sheetnames)
        self.assertIn('Data', wb.sheetnames)
        self.assertEqual(sum(len(ws._charts) for ws in wb), 3)  # two charts + calibration
        gpa = wb[wb.sheetnames[1]]
        rows = list(gpa.iter_rows(values_only=True))
        self.assertIn('Spring 2026 (forecast)', [r[0] for r in rows])
        holds = [r for r in wb['Holds'].iter_rows(values_only=True) if r[0] in ('Yes', 'No')]
        self.assertEqual(sum(r[1] for r in holds), 800 - 0)
        self.assertEqual(len(holds[0]), 2)  # count charts don't repeat the count as "Rows"

    def test_refuses_bad_paths(self):
        with self.assertRaises(report.ReportError):
            report.excel(Path(TMP) / 'nope' / 'r.xlsx', {}, self.charts)
        with self.assertRaises(report.ReportError):
            report.excel(Path(TMP) / 'r.pdf', {}, self.charts)

    @unittest.skipUnless(report.find_browser(), 'needs Edge or Chrome')
    def test_pdf_from_html(self):
        out = report.pdf('<!DOCTYPE html><html><body><h1>Report</h1><svg width="100" height="50"><rect width="80" height="40" fill="#257de0"/></svg></body></html>', Path(TMP) / 'r.pdf')
        self.assertTrue(Path(out).read_bytes().startswith(b'%PDF'))

    def test_pdf_without_browser_says_what_to_do(self):
        with patch.object(report, 'find_browser', return_value=None):
            with self.assertRaisesRegex(report.ReportError, 'Print'):
                report.pdf('<html></html>', Path(TMP) / 'x.pdf')


class SpeedPathTests(unittest.TestCase):
    """The fast paths must give exactly the same result as the plain ones."""

    def test_texts_matches_map_text(self):
        s = pd.Series(['a', None, 3, 2.5, float('nan'), True, ' b '], dtype=object)
        self.assertEqual(text.texts(s).tolist(), s.map(text.text).tolist())
        self.assertEqual(text.texts(pd.Series([1.0, None])).tolist(), ['1.0', ''])

    def test_operations_same_with_and_without_value_reuse(self):
        names = ["  smith, JOHN ", "mary o'NEIL", "DESHAWN mcdonald", "", "ann-marie  st. john"] * 40
        df = pd.DataFrame({'Name': names, 'ID': ['l1234567', ' L01234567', 'x'] * 66 + ['', ''], 'Phone': ['(555) 123-4567', '12'] * 100})
        steps = [{'operation': 'proper', 'columns': ['Name'], 'params': {'name_rules': True}},
                 {'operation': 'punctuation', 'columns': ['Name'], 'params': {}},
                 {'operation': 'trim', 'columns': ['Name'], 'params': {}},
                 {'operation': 'normalize_id', 'columns': ['ID'], 'params': {}},
                 {'operation': 'phone', 'columns': ['Phone'], 'params': {}}]
        import numpy as np
        for step in steps:
            fast = operations.apply_step(df, step)
            with patch.object(operations.pd, 'unique', lambda a: np.arange(len(a))):
                slow = operations.apply_step(df, step)
            self.assertTrue(fast.equals(slow), step['operation'])

    def test_cleanup_counts_unchanged(self):
        df = pd.DataFrame({'Name': ['  smith, JOHN  ', 'Mary Jones', 'JosÃ© Garcia'] * 30, 'Email': [' A@X.EDU ', 'b@x.edu', 'C@x.edu'] * 30})
        plan = {(i['tool'], i['column']): i['count'] for i in cleanup.plan(df)}
        self.assertEqual(plan[('trim', 'Name')], 30)
        self.assertEqual(plan[('repair', 'Name')], 30)
        self.assertEqual(plan[('clean_email', 'Email')], 60)

    def test_excel_fast_and_plain_writers_agree(self):
        df = pd.DataFrame({'A': ['x', '', '007'], 'GPA': ['3.5', 'W', '4']})
        df.attrs['workbench_numeric_columns'] = ['GPA']
        files.write_copy(df, Path(TMP) / 'fast.xlsx', [])
        with patch.object(files, 'fast_xlsx', return_value=False):
            files.write_copy(df, Path(TMP) / 'plain.xlsx', [])
        a = pd.read_excel(Path(TMP) / 'fast.xlsx', dtype=str, keep_default_na=False)
        b = pd.read_excel(Path(TMP) / 'plain.xlsx', dtype=str, keep_default_na=False)
        self.assertTrue(a.equals(b))

    def test_number_format_check(self):
        df = pd.DataFrame({'A': ['1']})
        df.to_excel(Path(TMP) / 'plain_fmt.xlsx', index=False)
        self.assertFalse(files.has_number_formats(Path(TMP) / 'plain_fmt.xlsx'))
        from openpyxl import Workbook
        wb = Workbook()
        wb.active['A1'] = 'Rate'
        wb.active['A2'] = 0.5
        wb.active['A2'].number_format = '0%'
        wb.save(Path(TMP) / 'pct.xlsx')
        self.assertTrue(files.has_number_formats(Path(TMP) / 'pct.xlsx'))
        formats = files.read_table(Path(TMP) / 'pct.xlsx', None).attrs['workbench_formats']['columns']
        self.assertEqual(formats['Rate']['category'], 'Percentage')

if __name__ == '__main__':
    unittest.main()
