"""Home screen data (engines, what's new) and the one-click sample data."""
import os
import tempfile
import unittest
from pathlib import Path

import pandas as pd

TMP = tempfile.mkdtemp(prefix='dw_home_test_')
os.environ['APPDATA'] = TMP

from workbench.core import sample, sources, predict, analyze  # noqa: E402
from workbench.studio import server  # noqa: E402


class SampleDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.terms, cls.advisors = sample.build()

    def test_is_repeatable_and_realistic(self):
        again, _ = sample.build()
        for term in sample.TERMS:
            pd.testing.assert_frame_equal(self.terms[term], again[term])
        rows = pd.concat(self.terms.values())
        self.assertGreater(len(rows), 2000)
        known = rows[rows.Retained.ne('')]
        self.assertTrue(0.1 < known.Retained.eq('No').mean() < 0.35)
        self.assertTrue(self.terms[sample.TERMS[-1]].Retained.eq('').all())  # the term to score
        self.assertTrue(pd.to_numeric(rows.GPA).between(0, 4).all())

    def test_is_messy_enough_to_clean(self):
        rows = pd.concat(self.terms.values())
        self.assertTrue(rows['Student ID'].str.match(r'^\d{8}$').any())          # missing L
        self.assertTrue(rows['Name'].str.contains(',').any())                     # Last, First
        self.assertTrue(rows['Name'].str.isupper().any())
        self.assertTrue(rows['Email'].str.contains(r'^\s|\s$').any())
        self.assertGreater(rows['Phone'].str.replace(r'\d', '#', regex=True).nunique(), 3)

    def test_retention_follows_gpa_so_predict_finds_it(self):
        rows = pd.concat(self.terms.values())
        known = rows[rows.Retained.ne('')]
        gpa = pd.to_numeric(known.GPA)
        self.assertLess(gpa[known.Retained.eq('No')].mean(), gpa[known.Retained.eq('Yes')].mean() - 0.2)

    def test_files_combine_and_join(self):
        folder = Path(tempfile.mkdtemp(dir=TMP))
        info = sample.write(folder)
        self.assertEqual(len(info['files']), len(sample.TERMS))
        table, report = sources.combine(info['enrollment'])
        self.assertEqual(len(table), sum(len(t) for t in self.terms.values()))
        self.assertIn('Student ID', table)       # "StudentID" in one file lines up with "Student ID"
        self.assertNotIn('StudentID', table)
        adv = pd.read_excel(info['advisors'], dtype=str)
        clean_ids = set(table['Student ID'].str.strip().str.upper().str.replace(r'^(?=\d)', 'L', regex=True))
        self.assertGreater(len(clean_ids & set(adv['Student ID'])), 0.9 * len(clean_ids))
        before = Path(info['files'][0]).stat().st_mtime_ns
        sample.write(folder)  # second call leaves existing files alone
        self.assertEqual(Path(info['files'][0]).stat().st_mtime_ns, before)


class HomeTests(unittest.TestCase):
    def test_engines_and_whats_new(self):
        eng = server.engines()
        self.assertIn('pandas', eng)
        self.assertIn('duckdb', eng)
        news = server.whats_new()
        self.assertTrue(news['version'])
        self.assertTrue(news['items'])
        self.assertTrue(all('text' in i for i in news['items']))

    def test_sample_endpoint_opens_combined_and_advisors(self):
        studio = server.Studio(recipes_path=Path(TMP) / 'r.json')
        handler = server.make_handler(studio, 'tok')
        out = handler.api_sample(None, {})
        labels = [d.label for d in studio.workspace.documents]
        self.assertEqual(labels, ['Sample enrollment', 'Advisors'])
        self.assertEqual(studio.describe(studio.workspace.documents[0])['source']['kind'], 'folder')
        self.assertEqual(out['files'], len(sample.TERMS))
        self.assertTrue(Path(out['folder']).is_dir())
        boot = handler.api_bootstrap(None, {})
        self.assertIn('engines', boot)
        self.assertIn('whats_new', boot)

    def test_predict_leaves_out_the_source_file_column(self):
        terms, _ = sample.build()
        frame = pd.concat(terms.values(), ignore_index=True)
        frame['Source file'] = frame['Term'].str.replace(' ', '_') + '.csv'
        feats = predict.features(frame, 'Retained', 'No')
        source = next(f for f in feats if f['name'] == 'Source file')
        self.assertTrue(next(f for f in feats if f['name'] == 'GPA')['use'])
        self.assertFalse(source['use'])
        self.assertIn('file', source['reason'])


if __name__ == '__main__':
    unittest.main()
