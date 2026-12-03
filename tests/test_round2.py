"""Second review round: Clean everything, Analyze and reports."""
import unittest

import pandas as pd

from workbench.core import analyze, cleanup, insights, operations, rules


class CleanRoundTwo(unittest.TestCase):
    def test_whole_row_copies_with_blanks_are_removed(self):
        frame = pd.DataFrame({'Order': ['1', '2', '1'], 'Promo': ['', 'X', ''], 'Note': ['a', 'b', 'a']})
        step = {'operation': 'deduplicate', 'columns': list(frame.columns), 'params': {'keep': 'first', 'whole_row': True}}
        out = operations.apply_step(frame, step)
        self.assertEqual(len(out), 2)

    def test_key_dedupe_still_ignores_blank_keys(self):
        frame = pd.DataFrame({'Order': ['1', '', ''], 'Note': ['a', 'b', 'c']})
        out = operations.apply_step(frame, {'operation': 'deduplicate', 'columns': ['Order'], 'params': {'keep': 'first'}})
        self.assertEqual(len(out), 3)

    def test_yes_no_column_is_not_a_name(self):
        values = pd.Series(['Yes', 'No', 'yes', 'NO', 'Yes'] * 40)
        self.assertIsNone(cleanup.detect('Prime Member', values))

    def test_names_are_still_names(self):
        values = pd.Series([f'Person {chr(65 + i % 26)}{chr(65 + i // 26)}' for i in range(200)])
        self.assertEqual(cleanup.detect('Customer Name', values.str.title()), 'name')

    def test_id_answers_are_the_same_remembered_or_not(self):
        for v in ['L12345678', 'l 1234 5678', 'hello', '', 'LOO123456', '12345678']:
            self.assertEqual(rules.normalize_id(v), rules.normalize_id.uncached(v), v)


class WordingRoundTwo(unittest.TestCase):
    def test_one_of_something_reads_as_one(self):
        frame = pd.DataFrame({'Email': ['a@b.com'] * 9 + ['not an email']})
        reasons = [s['reason'] for s in insights.column(frame, 'Email')['suggestions']]
        self.assertIn("1 entry isn't a valid email address", reasons)


class AnalyzeRoundTwo(unittest.TestCase):
    def test_units_come_with_the_numbers(self):
        frame = pd.DataFrame({'Category': ['A', 'B'] * 50, 'Unit Price': ['$12.50', '$40.00'] * 50,
                              'Returned': ['Yes', 'No', 'No', 'No'] * 25})
        price = analyze.summarize(frame, {'measure': 'mean', 'value': 'Unit Price', 'group': 'Category'})
        self.assertEqual(price['unit'], 'money')
        rate = analyze.summarize(frame, {'measure': 'rate', 'value': 'Returned', 'equals': 'Yes', 'group': 'Category'})
        self.assertEqual(rate['unit'], 'percent')
        count = analyze.summarize(frame, {'measure': 'count', 'group': 'Category'})
        self.assertEqual(count['unit'], '')

    def test_distribution_counts_fast_and_right(self):
        frame = pd.DataFrame({'x': [str(i) for i in range(100)]})
        d = analyze.distribution(frame, 'x')
        self.assertEqual(sum(d['all']['counts']), 100)
        self.assertEqual(len(d['all']['counts']), 20)


if __name__ == '__main__':
    unittest.main()
