"""Predict on people-by-term data: by-student checks, a next-term test, start-of-term inputs, weak drivers."""
import os
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

TMP = tempfile.mkdtemp(prefix='dw_honest_test_')
os.environ['APPDATA'] = TMP

from workbench.core import predict, sample, sources  # noqa: E402
from workbench.studio import server  # noqa: E402

USE = ['Level', 'Major', 'Credits', 'GPA', 'Hold']
H = {'id': 'Student ID', 'time': 'Term'}


def enrollment():
    info = sample.write(Path(tempfile.mkdtemp(dir=TMP)))
    frame, _ = sources.combine(info['enrollment'])
    return frame.fillna('')


class HonestPredictTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frame = enrollment()
        cls.model, cls.report = predict.build(cls.frame, 'Retained', 'No', USE, ['Level'], 20, history=H)

    def test_by_student_folds_never_split_a_person(self):
        keys = np.array(['a', 'a', 'b', 'c', 'c', 'c', 'd'] * 10)
        f = predict.folds_by_group(keys, np.zeros(len(keys)))
        for k in set(keys):
            self.assertEqual(len(set(f[keys == k])), 1)

    def test_realistic_test_predicts_the_latest_finished_term(self):
        rt = self.report['realistic']
        self.assertEqual(rt['term'], 'Spring 2025')          # Fall 2025 has no outcome yet
        self.assertEqual(rt['learned_from'], 'Fall 2023 – Fall 2024')
        self.assertGreater(rt['auc'], 0.65)
        self.assertGreater(rt['lift'], 1.5)
        self.assertEqual(self.report['people'], 900)
        self.assertIn('actual_rate', rt)
        self.assertIn('predicted_rate', rt)

    def test_start_of_term_uses_only_last_terms_values(self):
        m, r = predict.build(self.frame, 'Retained', 'No', USE, [], 20, history=H, timing='start')
        self.assertEqual(r['timing'], 'start')
        self.assertEqual(sorted(r['lagged']), ['Credits', 'GPA', 'Hold'])   # Level and Major don't change term to term
        used = r['columns_used']
        self.assertNotIn('GPA', used)
        self.assertIn('Previous GPA', used)
        unknown = self.frame[self.frame['Retained'] == '']
        scored = predict.score(m, unknown, full=self.frame)
        self.assertEqual(len(scored), len(unknown))
        self.assertLess(r['realistic']['auc'], self.report['realistic']['auc'])  # earlier means less accurate

    def test_with_history_takes_the_previous_term(self):
        df = pd.DataFrame({'ID': ['L1', 'L1', 'L2', 'l1'], 'Term': ['Fall 2024', 'Spring 2025', 'Spring 2025', 'Fall 2025'], 'GPA': ['2.0', '3.0', '3.5', '3.9']})
        out = predict.with_history(df, {'id': 'ID', 'time': 'Term', 'lagged': ['GPA']})
        self.assertEqual(out['Previous GPA'].tolist(), ['', '2.0', '', '3.0'])
        self.assertEqual(out['Terms so far'].tolist(), ['1', '2', '1', '3'])

    def test_weak_drivers_are_marked(self):
        rng = np.random.default_rng(2)
        n = 1500
        df = pd.DataFrame({'Score': rng.normal(0, 1, n).round(3).astype(str), 'Noise': rng.choice(['A', 'B', 'C'], n)})
        y = rng.random(n) < 1 / (1 + np.exp(-(-1.2 + 1.5 * df['Score'].astype(float))))
        df['Left'] = np.where(y, 'Yes', 'No')
        _, r = predict.build(df, 'Left', 'Yes', ['Score', 'Noise'])
        drivers = {d['column']: d for d in r['drivers']}
        self.assertFalse(drivers['Score']['weak'])
        self.assertTrue(drivers['Noise']['weak'])
        self.assertIsNone(r['realistic'])   # no term column: falls back to the all-rows check

    def test_server_passes_history_and_timing(self):
        studio = server.Studio(recipes_path=Path(TMP) / 'r.json')
        h = server.make_handler(studio, 'tok')
        doc = h.api_sample(None, {})['opened'][0]
        class F: pass
        f = F(); f._visible_frame = lambda d: studio.visible_frame(d)
        f._model = lambda d: h._model(f, d)
        f._scored = lambda d, rq: h._scored(f, d, rq)
        o = h.api_predict_options(f, {'doc': doc})
        self.assertEqual(o['history'], H)
        r = h.api_predict_build(f, {'doc': doc, 'spec': {'target': 'Retained', 'outcome': 'No', 'use': USE, 'fairness': [], 'flag_top': 20, 'history': o['history'], 'timing': 'start'}})
        self.assertEqual(r['report']['timing'], 'start')
        self.assertEqual(studio.meta[doc]['model']['use'], USE)   # saved choices stay the columns the person picked
        listed = h.api_predict_list(f, {'doc': doc, 'scope': 'unknown'})
        self.assertGreater(listed['rows'], 0)


if __name__ == '__main__':
    unittest.main()
