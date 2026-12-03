import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

TMP = tempfile.mkdtemp(prefix='dw_predict_test_')
os.environ['APPDATA'] = TMP

from workbench.core import analyze, predict  # noqa: E402
from workbench.studio import server  # noqa: E402


def students(n=1200, seed=1):
    """Synthetic students: low GPA, few credits and holds make 'Retained = No' likelier."""
    rng = np.random.default_rng(seed)
    terms = ['Fall 2022', 'Spring 2023', 'Fall 2023', 'Spring 2024', 'Fall 2024', 'Spring 2025']
    df = pd.DataFrame({'Student ID': [f'L{i:08d}' for i in range(n)], 'Term': rng.choice(terms, n),
                       'Level': rng.choice(['UG', 'GR'], n, p=[.75, .25]), 'Gender': rng.choice(['F', 'M'], n),
                       'Credits': rng.integers(3, 18, n), 'Holds': rng.choice(['Yes', 'No'], n, p=[.15, .85])})
    gpa = (2.9 + rng.normal(0, .6, n)).clip(0, 4).round(2)
    df['GPA'] = gpa
    z = -1.0 - 1.6 * (gpa - 2.9) - 0.12 * (df.Credits - 10) + 1.1 * (df.Holds == 'Yes')
    df['Retained'] = np.where(rng.random(n) < 1 / (1 + np.exp(-z)), 'No', 'Yes')
    df.loc[:49, 'Retained'] = ''  # outcome not known yet
    df['Withdrawn on'] = np.where(df.Retained == 'No', '2025-01-10', '')
    return df.astype(str)


class PredictCoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.df = students()

    def test_targets_and_default_outcome(self):
        t = predict.targets(self.df)
        self.assertEqual(t[0]['name'], 'Retained')
        self.assertEqual(predict.default_outcome(t[0]), 'No')

    def test_columns_left_out_with_reasons(self):
        f = {x['name']: x for x in predict.features(self.df, 'Retained', 'No')}
        self.assertFalse(f['Student ID']['use'])
        self.assertIn('ID', f['Student ID']['reason'])
        self.assertFalse(f['Term']['use'])
        self.assertFalse(f['Gender']['use'])
        self.assertTrue(f['Gender']['sensitive'])
        self.assertTrue(f['Withdrawn on'].get('leak'))
        self.assertTrue(f['GPA']['use'] and f['Credits']['use'] and f['Holds']['use'])

    def test_model_finds_the_planted_drivers_and_is_honestly_measured(self):
        model, r = predict.build(self.df, 'Retained', 'No', ['GPA', 'Credits', 'Holds', 'Level'], ['Gender'])
        self.assertEqual(r['rows'], len(self.df) - 50)
        self.assertEqual(r['unknown_rows'], 50)
        self.assertGreater(r['auc'], 0.68)
        self.assertLess(r['auc'], 0.9)
        top3 = [d['column'] for d in r['drivers'][:3]]
        self.assertEqual(set(top3), {'GPA', 'Credits', 'Holds'})
        gpa = next(d for d in r['drivers'] if d['column'] == 'GPA')
        self.assertEqual(gpa['direction'], 'lowers')
        self.assertEqual(len(r['calibration']), 10)
        self.assertGreater(r['top'][0]['lift'], 1.3)
        self.assertEqual({g['group'] for g in r['fairness'][0]['groups']}, {'F', 'M'})

    def test_scores_rows_with_reasons(self):
        model, _ = predict.build(self.df, 'Retained', 'No', ['GPA', 'Credits', 'Holds'])
        new = pd.DataFrame({'GPA': ['1.2', '3.9'], 'Credits': ['4', '16'], 'Holds': ['Yes', 'No']})
        s = predict.score(model, new)
        self.assertGreater(s['chance'].iloc[0], s['chance'].iloc[1])
        self.assertEqual(s['level'].iloc[0], 'High')
        self.assertIn('GPA', s['reasons'].iloc[0])
        # a table missing an input still scores; the column counts as blank
        s2 = predict.score(model, pd.DataFrame({'GPA': ['2.0']}))
        self.assertEqual(model['design'].missing_columns, ['Credits', 'Holds'])
        self.assertEqual(len(s2), 1)

    def test_refuses_too_little_data(self):
        with self.assertRaises(predict.PredictError):
            predict.build(self.df.head(30), 'Retained', 'No', ['GPA'])

    def test_term_labels_continue(self):
        self.assertEqual(predict.next_labels(['Fall 2024', 'Spring 2025'], 2), ['Fall 2025', 'Spring 2026'])
        self.assertEqual(predict.next_labels(['Spring 2025', 'Summer 2025', 'Fall 2025'], 1), ['Spring 2026'])
        self.assertEqual(predict.next_labels(['202420', '202430', '202510'], 2), ['202520', '202530'])
        self.assertEqual(predict.next_labels(['2022', '2023', '2024'], 1), ['2025'])

    def test_forecast_follows_same_season_trend(self):
        frame = pd.DataFrame({'Term': ['Fall 2022'] * 100 + ['Spring 2023'] * 80 + ['Fall 2023'] * 110 + ['Spring 2024'] * 85 + ['Fall 2024'] * 120 + ['Spring 2025'] * 90})
        out = predict.forecast(analyze.summarize(frame, {'measure': 'count', 'group': 'Term'}), 2)
        self.assertEqual(out['labels'], ['Fall 2025', 'Spring 2026'])
        fall, spring = out['series'][0]['values']
        self.assertGreater(fall, 120)
        self.assertLess(spring, fall)
        self.assertTrue(out['seasonal'])
        self.assertLessEqual(out['series'][0]['lo'][0], fall)
        with self.assertRaises(predict.PredictError):
            predict.forecast(analyze.summarize(frame.head(150), {'measure': 'count', 'group': 'Term'}))


class PredictHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.info = {}
        cls.studio = server.Studio(recipes_path=Path(TMP) / 'recipes.json')
        cls.doc = cls.studio.add(students(), 'students')
        threading.Thread(target=server.serve, kwargs=dict(port=0, open_browser=False, studio=cls.studio, token='tok',
                                                          ready=lambda url, token, httpd: cls.info.update(url=url, httpd=httpd)), daemon=True).start()
        for _ in range(100):
            if 'url' in cls.info:
                break
            time.sleep(0.05)

    @classmethod
    def tearDownClass(cls):
        cls.info['httpd'].shutdown()

    def call(self, name, payload):
        req = urllib.request.Request(self.info['url'] + 'api/' + name, data=json.dumps(payload).encode(),
                                     headers={'X-DW-Token': 'tok', 'Content-Type': 'application/json'})
        try:
            return json.loads(urllib.request.urlopen(req).read())
        except urllib.error.HTTPError as exc:
            return {'status': exc.code, **json.loads(exc.read())}

    def test_build_score_list_and_undo(self):
        doc = self.doc.id
        self.assertEqual(self.call('predict_score', {'doc': doc})['status'], 400)
        o = self.call('predict_options', {'doc': doc})
        self.assertEqual((o['target'], o['outcome']), ('Retained', 'No'))
        self.assertIn('Gender', o['fairness'])
        use = [f['name'] for f in o['features'] if f['use']]
        r = self.call('predict_build', {'doc': doc, 'spec': {'target': 'Retained', 'outcome': 'No', 'use': use, 'fairness': o['fairness']}})
        self.assertGreater(r['report']['auc'], 0.65)
        self.assertEqual(self.call('doc', {'doc': doc})['model']['target'], 'Retained')
        s = self.call('predict_score', {'doc': doc, 'scope': 'unknown'})
        self.assertEqual(s['rows'], 50)
        df = self.studio.doc(doc).session.df
        self.assertEqual(int(df['Predicted chance (%)'].ne('').sum()), 50)
        self.assertTrue(set(df.loc[:49, 'Prediction level']) <= {'High', 'Medium', 'Low'})
        lst = self.call('predict_list', {'doc': doc, 'scope': 'all'})
        listed = self.studio.doc(lst['opened'][0]).session.df
        chances = listed['Predicted chance (%)'].astype(float)
        self.assertTrue(chances.is_monotonic_decreasing)
        self.call('undo', {'doc': doc})
        self.assertNotIn('Predicted chance (%)', self.studio.doc(doc).session.df)
        self.assertIn('model', self.studio.project()['tables'][0])

    def test_forecast_endpoint(self):
        out = self.call('forecast', {'doc': self.doc.id, 'spec': {'measure': 'mean', 'value': 'GPA', 'group': 'Term'}, 'horizon': 2})
        self.assertEqual(out['forecast']['labels'], ['Fall 2025', 'Spring 2026'])
        bad = self.call('forecast', {'doc': self.doc.id, 'spec': {'measure': 'count', 'group': 'Level'}})
        self.assertEqual(bad['status'], 400)


if __name__ == '__main__':
    unittest.main()
