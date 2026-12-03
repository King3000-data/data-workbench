"""Linking records by ID (history inputs, one row per person) and the one-click Clean up everything."""
import os
import tempfile
import unittest
from pathlib import Path

import pandas as pd

TMP = tempfile.mkdtemp(prefix='dw_link_test_')
os.environ['APPDATA'] = TMP

from workbench.core import predict, rollup, cleanup, sample, sources  # noqa: E402
from workbench.studio import server  # noqa: E402


def small():
    return pd.DataFrame({
        'Student ID': ['L00000001', ' l00000001', '00000001', 'L00000002', 'L00000002', 'L-0000-0003'],
        'Term': ['Fall 2024', 'Spring 2025', 'Fall 2025', 'Fall 2024', 'Spring 2025', 'Fall 2025'],
        'Name': ['Smith, Jane', 'JANE SMITH', 'jane smith', 'Joe King', 'joe  king', 'Lee Kim'],
        'GPA': ['3.0', '2.0', '2.5', '3.5', '3.9', '3.1'],
        'Hold': ['No', 'Yes', 'Yes', 'No', 'No', 'No'],
    })


class LinkTests(unittest.TestCase):
    def test_history_links_differently_written_ids(self):
        df = small()
        spec = predict.history_spec(df, 'Student ID', 'Term', ['GPA', 'Hold'])
        self.assertEqual(spec['numeric'], ['GPA'])
        self.assertEqual(spec['flags'], {'Hold': 'Yes'})
        out = predict.with_history(df, spec)
        self.assertEqual(out['Terms so far'].tolist(), ['1', '2', '3', '1', '2', '1'])
        self.assertEqual(out['GPA change since last term'].tolist(), ['', '-1', '0.5', '', '0.4', ''])
        self.assertEqual(out['Average GPA so far'].tolist()[:3], ['3', '2.5', '2.5'])
        self.assertEqual(out['Terms with hold'].tolist(), ['0', '1', '2', '0', '0', '0'])
        start = predict.with_history(df, dict(spec, mode='start'))
        self.assertEqual(start['Previous GPA'].tolist(), ['', '3.0', '2.0', '', '3.5', ''])
        self.assertEqual(start['Terms with hold before this term'].tolist(), ['0', '0', '1', '0', '0', '0'])

    def test_one_row_per_person(self):
        out = rollup.rollup(small(), 'Student ID', 'Term', 'terms')
        self.assertEqual(len(out), 3)
        jane = out[out['Terms linked'] == '3'].iloc[0]
        self.assertEqual((jane['First term'], jane['Latest term'], jane['GPA']), ('Fall 2024', 'Fall 2025', '2.5'))
        self.assertEqual(jane['Average GPA'], '2.5')
        self.assertEqual(jane['GPA change (latest vs previous)'], '+0.5')
        self.assertEqual(jane['Times Hold: Yes'], '2')

    def test_model_uses_linked_history(self):
        info = sample.write(Path(tempfile.mkdtemp(dir=TMP)))
        frame, _ = sources.combine(info['enrollment'])
        frame = frame.fillna('')
        _, r = predict.build(frame, 'Retained', 'No', ['Level', 'Major', 'Credits', 'GPA', 'Hold'], [], 20,
                             history={'id': 'Student ID', 'time': 'Term'})
        self.assertIn('GPA change since last term', r['linked']['added'])
        self.assertIn('GPA change since last term', [d['column'] for d in r['drivers']])
        _, r2 = predict.build(frame, 'Retained', 'No', ['GPA'], [], 20, history={'id': 'Student ID', 'time': 'Term'}, link=False)
        self.assertIsNone(r2['linked'])


class CleanEverythingTests(unittest.TestCase):
    def test_everything_plan_includes_name_order_before_capitals(self):
        df = pd.DataFrame({'Name': ['Smith, Jane', 'JOE KING', 'lee kim', 'Ana Diaz', 'Bo Lee'], 'Email': ['A@X.EDU', 'b@x.edu', 'c@x.edu', 'd@x.edu', 'e@x.edu']})
        items, steps = cleanup.everything(df)
        ops = [s['operation'] for s in steps]
        self.assertLess(ops.index('name_order'), ops.index('proper'))
        self.assertIn('clean_email', ops)

    def test_one_click_is_one_undo_and_removes_exact_duplicates(self):
        studio = server.Studio(recipes_path=Path(TMP) / 'r.json')
        df = small()
        df = pd.concat([df, df.iloc[[3]]], ignore_index=True)  # an exact duplicate row
        doc = studio.add(df, 'Students')
        out = studio.clean_everything(doc)
        self.assertEqual(out['rows_removed'], 1)
        self.assertGreater(out['cells'], 0)
        clean = doc.session.df
        self.assertEqual(len(clean), len(df) - 1)
        self.assertTrue(clean['Student ID'].str.startswith('L').all())
        self.assertNotIn('INVALID', ''.join(clean['Student ID']))  # unfixable IDs keep their original value
        self.assertIn('L-0000-0003', clean['Student ID'].tolist())
        self.assertNotIn(',', ''.join(clean['Name']))
        doc.session.undo()
        self.assertEqual(len(doc.session.df), len(df))  # one undo restores everything
        self.assertEqual(studio.clean_everything(studio.add(pd.DataFrame({'A': ['x', 'y']}), 'Tidy'))['cells'], 0)

    def test_server_endpoints(self):
        studio = server.Studio(recipes_path=Path(TMP) / 'r2.json')
        h = server.make_handler(studio, 'tok')
        doc = h.api_sample(None, {})['opened'][0]
        r = h.api_clean_everything(None, {'doc': doc, 'all': True})
        self.assertEqual(len(r['results']), 2)
        self.assertGreater(r['cells'], 1000)
        self.assertGreater(r['ids_kept'], 0)
        x = h.api_rollup(None, {'doc': doc})
        self.assertEqual(x['rows'], 900)   # never merges different students, before or after cleaning
        self.assertEqual(studio.workspace.get(x['opened'][0]).label, 'Sample enrollment: one row per student')


if __name__ == '__main__':
    unittest.main()
