"""The briefing finds time, outcomes and groups from the values, whatever the columns are called."""
import os
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

os.environ['APPDATA'] = tempfile.mkdtemp(prefix='dw_brief_any_')

from workbench.core import analyze, briefing, sample, sources  # noqa: E402


def hospital(n=3000, daily=False):
    r = np.random.default_rng(1)
    dept = r.choice(['Cardiology', 'Oncology', 'Ortho', 'ER'], n)
    age = r.integers(18, 95, n)
    readmit = np.where(r.random(n) < (0.1 + 0.12 * (dept == 'Cardiology') + 0.002 * (age - 18)), 'Yes', 'No')
    when = (pd.Timestamp('2024-01-01') + pd.to_timedelta(r.integers(0, 540, n), unit='D')).strftime('%m/%d/%Y') if daily \
        else r.choice(['2024 Q1', '2024 Q2', '2024 Q3', '2024 Q4', '2025 Q1', '2025 Q2'], n)
    return pd.DataFrame({'Encounter': [f'E{i:06d}' for i in range(n)], ('Visit Date' if daily else 'Quarter'): when, 'Dept': dept,
                         'Payer': r.choice(['Medicare', 'Medicaid', 'Private'], n), 'Age': age.astype(str),
                         'LOS Days': np.round(r.gamma(2, 2, n), 1).astype(str), 'Readmit 30d': readmit})


class AnyNamesTests(unittest.TestCase):
    def test_quarters_and_months_are_time(self):
        self.assertEqual(analyze.order(['2025 Q1', 'Q4 2024', '2024-Q3'])[0], ['2024-Q3', 'Q4 2024', '2025 Q1'])
        self.assertEqual(analyze.order(['Feb 2025', '2025-01', 'Dec 2024'])[1], 'time')

    def test_school_data_with_unfamiliar_names(self):
        info = sample.write(Path(tempfile.mkdtemp()) / 'S')
        frame, _ = sources.combine(info['enrollment'])
        frame = frame.rename(columns={'Term': 'Reporting Period', 'Retained': 'Came Back', 'GPA': 'Score', 'Hold': 'Flagged', 'Major': 'Program'})
        s = briefing.detect(frame)
        self.assertEqual(s['time'], 'Reporting Period')
        self.assertEqual(s['outcomes'][0], {'column': 'Came Back', 'value': 'No'})
        r = briefing.build(frame)
        self.assertEqual(r['populations'][0]['label'], 'Flagged')

    def test_hospital_quarters(self):
        s = briefing.detect(hospital())
        self.assertEqual((s['time'], s['noun']), ('Quarter', 'encounters'))
        self.assertEqual(s['outcomes'][0], {'column': 'Readmit 30d', 'value': 'Yes'})
        r = briefing.build(hospital())
        self.assertIn('Cardiology (Dept)', [p['label'] for p in r['populations']])

    def test_daily_dates_are_followed_by_month(self):
        s = briefing.detect(hospital(daily=True))
        self.assertEqual(s['time'], 'Visit Date (month)')
        r = briefing.build(hospital(daily=True))
        self.assertGreaterEqual(len(r['trends'][0]['labels']), 12)
        self.assertTrue(all(len(l) == 7 for l in r['trends'][0]['labels']))  # 2024-01 …


if __name__ == '__main__':
    unittest.main()
