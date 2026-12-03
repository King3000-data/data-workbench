"""Next-term numbers (e.g. GPA) per person: history pairs, honest checks, ranges, reasons."""
import os
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

TMP = tempfile.mkdtemp(prefix='dw_next_test_')
os.environ['APPDATA'] = TMP

from workbench.core import nextvalue, sample, sources, predict  # noqa: E402
from workbench.studio import server  # noqa: E402


def enrollment():
    info = sample.write(Path(tempfile.mkdtemp(dir=TMP)))
    frame, _ = sources.combine(info['enrollment'])
    return frame.fillna('')


class NextValueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frame = enrollment()
        cls.opts = nextvalue.options(cls.frame)
        cls.model, cls.report = nextvalue.build(cls.frame, cls.opts['id'], cls.opts['time'], cls.opts['target'],
                                                [f['name'] for f in cls.opts['features']], 2.0)

    def test_options(self):
        o = self.opts
        self.assertEqual((o['id'], o['time'], o['target'], o['threshold']), ('Student ID', 'Term', 'GPA', 2.0))
        names = [f['name'] for f in o['features']]
        self.assertIn('Credits', names)
        self.assertNotIn('Retained', names)  # describes what happens next: would peek at the answer
        self.assertNotIn('Name', names)

    def test_ids_match_whatever_the_formatting(self):
        keys = nextvalue._key(pd.Series(['L10000111', 'l10000111', ' 10000111 ', 'L-1000-0111']))
        self.assertEqual(keys.nunique(), 1)

    def test_beats_assuming_no_change_on_people_it_never_saw(self):
        r = self.report
        self.assertLess(r['mae'], r['mae_naive'])
        self.assertGreater(r['better'], 0.05)
        self.assertIn(r['grade'], ('Good', 'Strong'))
        self.assertEqual(r['drivers'][0]['column'], 'GPA now')
        self.assertLess(r['range'][0], 0)
        self.assertGreater(r['range'][1], 0)

    def test_scores_only_people_in_the_latest_term(self):
        out, summary = nextvalue.score(self.model, self.frame, threshold=2.0)
        latest = self.frame[self.frame['Term'] == 'Fall 2025']
        self.assertEqual(len(out), len(latest))
        self.assertTrue((out['Latest Term'] == 'Fall 2025').all())
        chance = pd.to_numeric(out['Chance below 2.0 (%)'])
        self.assertTrue(chance.is_monotonic_decreasing)
        pred = pd.to_numeric(out['Predicted GPA'])
        self.assertTrue(pred.between(0, 4).all())
        self.assertIn('Major', out)  # groups kept for Insights
        self.assertTrue(set(out['Projected below 2.0']) <= {'Yes', 'No'})
        self.assertEqual(summary['missing_columns'], [])

    def test_learns_a_planted_effect(self):
        rng = np.random.default_rng(3)
        rows = []
        for i in range(400):
            g, tutoring = 2.0 + rng.random() * 2, rng.random() < .5
            for k, term in enumerate(['Fall 2023', 'Spring 2024', 'Fall 2024', 'Spring 2025']):
                rows.append({'ID': f'L{i:08d}', 'Term': term, 'GPA': f'{min(4, g):.2f}', 'Tutoring': 'Yes' if tutoring else 'No'})
                g = g + (0.25 if tutoring else -0.1) + rng.normal(0, .1)
        df = pd.DataFrame(rows)
        _, r = nextvalue.build(df, 'ID', 'Term', 'GPA', ['Tutoring'])
        tut = next(d for d in r['drivers'] if d['column'] == 'Tutoring')
        self.assertTrue('Tutoring: higher next GPA' in tut['text'] or 'No tutoring: lower next GPA' in tut['text'], tut['text'])
        self.assertGreater(r['better'], 0.3)

    def test_needs_history(self):
        df = pd.DataFrame({'ID': [f'L{i}' for i in range(100)], 'Term': ['Fall 2024'] * 100, 'GPA': ['3.0'] * 100})
        with self.assertRaises(predict.PredictError):
            nextvalue.build(df, 'ID', 'Term', 'GPA')

    def test_server_flow(self):
        studio = server.Studio(recipes_path=Path(TMP) / 'r.json')
        handler = server.make_handler(studio, 'tok')
        doc = handler.api_sample(None, {})['opened'][0]
        o = handler.api_next_options(None, {'doc': doc})
        self.assertEqual(o['target'], 'GPA')
        r = handler.api_next_build(None, {'doc': doc, 'spec': {'id': o['id'], 'time': o['time'], 'target': o['target'], 'threshold': 2, 'use': ['Credits', 'Hold']}})
        self.assertEqual(r['report']['columns_used'], ['Credits', 'Hold'])
        out = handler.api_next_list(None, {'doc': doc})
        new = studio.workspace.get(out['opened'][0])
        self.assertEqual(new.label, 'Predicted next GPA')
        self.assertIn('Predicted GPA', new.session.df.attrs['workbench_numeric_columns'])
        again = handler.api_next_options(None, {'doc': doc})
        self.assertEqual([f['name'] for f in again['features'] if f['use']], ['Credits', 'Hold'])
        self.assertIsNotNone(again['report'])


if __name__ == '__main__':
    unittest.main()
