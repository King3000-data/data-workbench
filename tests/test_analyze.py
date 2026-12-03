import json
import os
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path

import pandas as pd

TMP = tempfile.mkdtemp(prefix='dw_analyze_test_')
os.environ['APPDATA'] = TMP

from workbench.core import analyze  # noqa: E402
from workbench.studio import server  # noqa: E402


def sample():
    return pd.DataFrame({
        'Term': ['Spring 2025', 'Fall 2024', 'Fall 2024', 'Spring 2025', 'Fall 2025', 'Fall 2025'],
        'Level': ['UG', 'UG', 'GR', 'GR', 'UG', 'GR'],
        'GPA': ['3.0', '2.0', '3.5', 'W', '3.2', '3.8'],
    }).astype(str)


class AnalyzeCoreTests(unittest.TestCase):
    def test_terms_sort_in_time_order(self):
        labels, kind = analyze.order(['Fall 2025', 'Spring 2025', 'Fall 2024', 'Summer 2025'])
        self.assertEqual(kind, 'time')
        self.assertEqual(labels, ['Fall 2024', 'Spring 2025', 'Summer 2025', 'Fall 2025'])
        self.assertEqual(analyze.order(['202530', '202410', '202510'])[0], ['202410', '202510', '202530'])

    def test_average_by_term_skips_non_numbers(self):
        out = analyze.summarize(sample(), {'measure': 'mean', 'value': 'GPA', 'group': 'Term'})
        self.assertEqual(out['groups'], ['Fall 2024', 'Spring 2025', 'Fall 2025'])
        self.assertEqual(out['kind'], 'time')
        self.assertEqual(out['series'][0]['values'], [2.75, 3.0, 3.5])
        self.assertEqual(out['skipped_non_numbers'], 1)

    def test_split_and_change(self):
        out = analyze.summarize(sample(), {'measure': 'count', 'group': 'Term', 'split': 'Level'})
        self.assertEqual(sorted(s['name'] for s in out['series']), ['GR', 'UG'])
        changes = analyze.change(out)
        self.assertEqual(len(changes), 2)

    def test_distribution_and_table(self):
        d = analyze.distribution(sample(), 'GPA', 'Level')
        self.assertEqual(d['all']['stats']['n'], 5)
        self.assertEqual(d['non_numbers'], 1)
        self.assertEqual(len(d['edges']) - 1, len(d['all']['counts']))
        self.assertEqual({g['name'] for g in d['groups']}, {'UG', 'GR'})
        frame = analyze.to_frame(analyze.summarize(sample(), {'measure': 'mean', 'value': 'GPA', 'group': 'Level'}))
        self.assertEqual(list(frame.columns)[0], 'Level')


class AnalyzeHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.info = {}
        cls.studio = server.Studio(recipes_path=Path(TMP) / 'recipes.json')
        cls.doc = cls.studio.add(sample(), 'grades')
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
        return json.loads(urllib.request.urlopen(req).read())

    def test_options_follow_whole_table_and_analysis_follows_filters(self):
        doc = self.doc.id
        opts = self.call('analyze_options', {'doc': doc})
        self.assertTrue(any(g['name'] == 'Term' and g['time'] for g in opts['groups']))
        self.call('view', {'doc': doc, 'filters': {'Level': {'mode': 'values', 'values': ['UG']}}})
        try:
            self.assertIn('Level', [g['name'] for g in self.call('analyze_options', {'doc': doc})['groups']])
            out = self.call('analyze', {'doc': doc, 'spec': {'measure': 'count', 'group': 'Term'}})
            self.assertEqual(out['rows'], 3)
            self.assertTrue(out['filtered'])
        finally:
            self.call('view', {'doc': doc, 'filters': {}})

    def test_pin_charts_and_open_as_table(self):
        doc = self.doc.id
        saved = self.call('charts_save', {'doc': doc, 'charts': [{'measure': 'count', 'group': 'Term'}, 'junk']})
        self.assertEqual(saved['charts'], [{'measure': 'count', 'group': 'Term'}])
        self.assertEqual(self.call('doc', {'doc': doc})['charts'], saved['charts'])
        opened = self.call('analyze_table', {'doc': doc, 'spec': {'measure': 'mean', 'value': 'GPA', 'group': 'Term'}})
        self.assertEqual(len(opened['opened']), 1)
        self.call('charts_save', {'doc': doc, 'charts': []})


if __name__ == '__main__':
    unittest.main()
