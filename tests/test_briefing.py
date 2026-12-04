"""Insights briefing: finds roles, trends and populations to watch on any table, and explains them."""
import re
import os
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

TMP = tempfile.mkdtemp(prefix='dw_briefing_test_')
os.environ['APPDATA'] = TMP

from workbench.core import briefing, sample, sources  # noqa: E402
from workbench.studio import server  # noqa: E402


def enrollment():
    info = sample.write(Path(tempfile.mkdtemp(dir=TMP)))
    frame, _ = sources.combine(info['enrollment'])
    return frame.fillna('')


def sales(seed=1):
    rng = np.random.default_rng(seed)
    n = 3000
    df = pd.DataFrame({'Month': rng.choice([f'2025-0{i}' for i in range(1, 7)], n), 'Region': rng.choice(['North', 'South', 'East', 'West'], n),
                       'Channel': rng.choice(['Web', 'Store', 'Phone'], n), 'Order ID': [f'A{i:06d}' for i in range(n)],
                       'Sales': rng.gamma(2, 50, n).round(2).astype(str), 'Returned': rng.choice(['Yes', 'No'], n, p=[.1, .9])})
    late = (df.Region == 'West') & (df.Month > '2025-03')
    df.loc[late, 'Returned'] = rng.choice(['Yes', 'No'], late.sum(), p=[.32, .68])
    return df


class BriefingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frame = enrollment()
        cls.result = briefing.build(cls.frame)

    def test_detects_roles(self):
        s = self.result['setup']
        self.assertEqual(s['time'], 'Term')
        self.assertEqual(s['outcomes'], [{'column': 'Retained', 'value': 'No'}])
        self.assertIn('GPA', s['measures'])
        self.assertIn('Hold', s['groups'])
        for col in ('Student ID', 'Name', 'Email', 'Phone', 'Source file'):
            self.assertNotIn(col, s['groups'] + s['measures'])
        self.assertEqual(s['noun'], 'students')

    def test_finds_the_planted_populations(self):
        pops = {p['label']: p for p in self.result['populations'] if p['metric_id'] == 'rate:Retained'}
        self.assertIn('With hold', pops)                          # much higher risk
        self.assertEqual(pops['With hold']['status'], 'high')
        self.assertIn('Computer Science (Major)', pops)      # getting worse term after term
        self.assertEqual(pops['Computer Science (Major)']['way'], 'worse')
        self.assertEqual(self.result['populations'][0]['label'], 'With hold')
        top = ' '.join(f['title'] for f in self.result['top'])
        self.assertRegex(top, r'With hold: 5\d% not retained')   # the exact share moves with the sample's random draws
        self.assertIn('Getting worse. Computer Science (Major)', top)

    def test_every_finding_explains_itself(self):
        for f in self.result['top'] + self.result['findings']:
            self.assertTrue(f['title'] and (f['text'] or f['meaning']))
            self.assertIn('meaning', f)
        for p in self.result['populations']:
            self.assertTrue(p['headline'])
            self.assertNotIn(' = ', p['headline'])  # plain words, never 'Column = value'
            self.assertEqual(len(p['series']), len(p['labels']))
        self.assertTrue(self.result['todo'])
        self.assertTrue(any(g['term'] == 'Best guess' for g in self.result['glossary']))

    def test_flags_rows_to_score(self):
        score = next(f for f in self.result['findings'] if f['kind'] == 'score')
        self.assertEqual(score['target'], 'Retained')
        self.assertIn('Fall 2025', score['title'])

    def test_projections_are_sane(self):
        for t in self.result['trends']:
            p = (t['trend'] or {}).get('projection')
            if p and t['metric']['kind'] == 'rate':
                self.assertTrue(0 <= p['lo'] <= p['value'] <= p['hi'] <= 1)

    def test_works_on_other_kinds_of_tables(self):
        r = briefing.build(sales())
        s = r['setup']
        self.assertEqual(s['time'], 'Month')
        self.assertEqual(s['outcomes'], [{'column': 'Returned', 'value': 'Yes'}])  # the less common value is the one to watch
        self.assertNotIn('Order ID', s['groups'])
        self.assertEqual(s['noun'], 'orders')  # from the Order ID column
        self.assertEqual(r['populations'][0]['label'], 'West (Region)')
        self.assertTrue(any(re.search(r'steady|\(\w+ 20\d\d', f['title']) for f in r['findings'] if f['kind'] == 'trend'))

    def test_no_time_or_outcome_still_works(self):
        df = pd.DataFrame({'Name': ['a', 'b', 'c'] * 20, 'Score': [str(i) for i in range(60)]})
        r = briefing.build(df)
        self.assertIsNone(r['setup']['time'])
        self.assertEqual(r['populations'], [])

    def test_quiet_on_random_data(self):
        rng = np.random.default_rng(5)
        n = 4000
        df = pd.DataFrame({'Term': rng.choice(['Fall 2023', 'Spring 2024', 'Fall 2024', 'Spring 2025'], n),
                           'Group': rng.choice(list('ABCDEF'), n), 'Passed': rng.choice(['Yes', 'No'], n, p=[.7, .3])})
        r = briefing.build(df)
        self.assertLessEqual(len([p for p in r['populations'] if p['status'] == 'high']), 0)

    def test_settings_override_and_export(self):
        r = briefing.build(self.frame, {'time': 'Term', 'outcomes': [{'column': 'Hold', 'value': 'Yes'}], 'measures': ['GPA'], 'groups': ['Major']})
        self.assertEqual(r['setup']['outcomes'][0]['column'], 'Hold')
        self.assertEqual(r['setup']['groups'], ['Major'])
        path = Path(TMP) / 'briefing.xlsx'
        briefing.to_workbook(self.result, path)
        with pd.ExcelFile(path) as book:
            sheets = book.sheet_names
        self.assertEqual(sheets, ['Briefing', 'Groups to watch', 'Trends', 'Setup'])
        pops = pd.read_excel(path, sheet_name='Groups to watch')
        self.assertIn('With hold', pops['Group'].tolist())

    def test_server_endpoints_and_projects(self):
        studio = server.Studio(recipes_path=Path(TMP) / 'r.json')
        handler = server.make_handler(studio, 'tok')
        opened = handler.api_sample(None, {})['opened'][0]
        r = handler.api_briefing(None, {'doc': opened})
        self.assertFalse(r['custom'])
        r = handler.api_briefing(None, {'doc': opened, 'setup': {'time': 'Term', 'outcomes': [{'column': 'Retained', 'value': 'No'}], 'measures': [], 'groups': ['Major']}})
        self.assertTrue(r['custom'])
        self.assertEqual(r['setup']['groups'], ['Major'])
        out = handler.api_briefing_export(None, {'doc': opened, 'path': str(Path(TMP) / 'b2')})
        self.assertTrue(out['path'].endswith('.xlsx') and Path(out['path']).exists())
        saved = studio.save_project(Path(TMP) / 'p.dwproj')
        fresh = server.Studio(recipes_path=Path(TMP) / 'r2.json')
        fresh.open_project(saved['path'])
        doc = next(d for d in fresh.workspace.documents if d.label == 'Sample enrollment')
        self.assertEqual(fresh.meta[doc.id]['briefing']['groups'], ['Major'])
        self.assertFalse(handler.api_briefing(None, {'doc': opened, 'reset': True})['custom'])

    def test_sample_files_refresh_when_the_version_changes(self):
        folder = Path(tempfile.mkdtemp(dir=TMP))
        info = sample.write(folder)
        (folder / 'sample-version.txt').write_text('old')
        Path(info['files'][0]).write_text('stale')
        sample.write(folder)
        self.assertNotEqual(Path(info['files'][0]).read_text(encoding='utf-8-sig')[:5], 'stale')


if __name__ == '__main__':
    unittest.main()
