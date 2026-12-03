"""Shared reports explain every column and point out numbers that look out of place."""
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from workbench.core import briefing, industries, reportpack, rules


class ReportPackTests(unittest.TestCase):
    def setUp(self):
        rules.use({})

    def frame(self):
        r = np.random.default_rng(3)
        n = 400
        df = pd.DataFrame({'Order ID': [f'ORD-{i}' for i in range(n)], 'Region': r.choice(['East', 'West'], n),
                           'Amount': [f'${v:,.2f}' for v in r.normal(50, 8, n)], 'Ordered': ['2025-01-0%d' % (1 + i % 9) for i in range(n)]})
        df.loc[17, 'Amount'] = '$9,999.00'  # a typo-sized order
        return df

    def test_dictionary_describes_every_column(self):
        d = reportpack.dictionary(self.frame())
        self.assertEqual(d['Column'].tolist(), ['Order ID', 'Region', 'Amount', 'Ordered'])
        amount = d.set_index('Column').loc['Amount']
        self.assertEqual(amount['Holds'], 'amounts')
        self.assertEqual(amount['Largest'], '9,999')
        self.assertIn('East', d.set_index('Column').loc['Region', 'Most common'])
        self.assertEqual(d.set_index('Column').loc['Ordered', 'Smallest'], '2025-01-01')

    def test_unusual_finds_the_planted_value_with_its_row(self):
        odd, summary = reportpack.unusual(self.frame())
        self.assertEqual(odd.iloc[0]['Row in file'], 19)  # header is row 1
        self.assertEqual(odd.iloc[0]['Column'], 'Amount')
        self.assertEqual(summary.iloc[0]['Unusual values'], 1)

    def test_long_tails_are_not_flagged_wholesale(self):
        r = np.random.default_rng(5)
        df = pd.DataFrame({'Logins': r.lognormal(3, 1.2, 3000).round().astype(int).astype(str)})
        odd, _ = reportpack.unusual(df)
        self.assertLess(len(odd), 0.02 * len(df))

    def test_codes_and_ids_are_never_called_unusual(self):
        df = pd.DataFrame({'Account Number': [str(1000 + i) for i in range(99)] + ['999999']})
        self.assertEqual(len(reportpack.unusual(df)[0]), 0)

    def test_briefing_workbook_has_the_new_sheets(self):
        df = list(industries.hospital(2000).values())[0].astype(str).replace('nan', '')
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'b.xlsx'
            briefing.to_workbook(briefing.build(df), path, df)
            names = pd.ExcelFile(path).sheet_names
            self.assertIn('Columns explained', names)
            self.assertIn('Unusual values', names)
            self.assertEqual(names[0], 'Briefing')
            path2 = Path(tmp) / 'plain.xlsx'
            briefing.to_workbook(briefing.build(df), path2)  # without the data: the classic five sheets
            self.assertNotIn('Columns explained', pd.ExcelFile(path2).sheet_names)


if __name__ == '__main__':
    unittest.main()
