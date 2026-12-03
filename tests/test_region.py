"""The country setting decides the truly ambiguous numbers (1,234 / 1.234) and dates (03/04/2025)."""
import unittest

import pandas as pd

from workbench.core import analyze, rules, smartclean


def fixes(frame):
    return {(f['column'] if isinstance(f, dict) else f[0]): f for f in smartclean.plan(frame)}


class RegionTests(unittest.TestCase):
    def tearDown(self):
        rules.use({})

    def test_us_is_default(self):
        rules.use({})
        self.assertEqual(rules.country(), 'US')
        self.assertFalse(rules.decimal_comma())
        self.assertFalse(rules.day_first())

    def test_unknown_country_rejected(self):
        with self.assertRaises(ValueError):
            rules.validate({'region': {'country': 'XX'}})

    def test_ambiguous_amounts_follow_country(self):
        rules.use({})
        self.assertEqual(smartclean.parse_money('1,234')[0], 1234.0)
        self.assertEqual(smartclean.parse_money('1.234')[0], 1.234)
        rules.use({'region': {'country': 'DE'}})
        self.assertEqual(smartclean.parse_money('1.234')[0], 1234.0)
        self.assertEqual(smartclean.parse_money('1,234')[0], 1.234)
        self.assertEqual(smartclean.parse_money('12,345')[0], 12.345)

    def test_unambiguous_amounts_ignore_country(self):
        for c in ('US', 'DE'):
            rules.use({'region': {'country': c}})
            self.assertEqual(smartclean.parse_money('$1,234.50')[0], 1234.5)
            self.assertEqual(smartclean.parse_money('€1.234,50')[0], 1234.5)
            self.assertEqual(smartclean.parse_money('1,234,567')[0], 1234567.0)
            self.assertEqual(smartclean.parse_money('12,5')[0], 12.5)

    def test_numbers_for_charts_follow_country(self):
        s = pd.Series(['3,45', '1.234,5', '3.45', ''])
        rules.use({'region': {'country': 'FR'}})
        self.assertEqual(analyze.numbers(s).tolist()[:3], [3.45, 1234.5, 3.45])
        rules.use({})
        self.assertEqual(analyze.numbers(pd.Series(['1,200', '3.45'])).tolist(), [1200.0, 3.45])

    def test_european_numbers_fixed_and_replay_safe(self):
        rules.use({'region': {'country': 'DE'}})
        params = {'decimal': ','}
        out = smartclean.fix_values('number', pd.Series(['1.234,5', '2,25', '17']), params)
        self.assertEqual(out.tolist(), ['1234.5', '2.25', '17'])
        rules.use({})  # the step remembers its decimal mark, so replaying under US gives the same answer
        self.assertEqual(smartclean.fix_values('number', pd.Series(['1.234,5', '2,25', '17']), params).tolist(),
                         ['1234.5', '2.25', '17'])

    def test_us_numbers_unchanged(self):
        rules.use({})
        out = smartclean.fix_values('number', pd.Series(['1,234', '2.5', '17']), {'decimal': '.'})
        self.assertEqual(out.tolist(), ['1234', '2.5', '17'])

    def test_dates_without_evidence_follow_country(self):
        col = pd.Series(['03/04/2025', '05/06/2025', '2025-07-08', '01/02/2025'])
        info = {'kind': 'date'}
        rules.use({})
        us = [f for f in smartclean.column_fixes('Visit', info, col) if f[0] == 'date'][0]
        self.assertFalse(us[1]['dayfirst'])
        rules.use({'region': {'country': 'GB'}})
        gb = [f for f in smartclean.column_fixes('Visit', info, col) if f[0] == 'date'][0]
        self.assertTrue(gb[1]['dayfirst'])
        self.assertEqual(smartclean.fix_values('date', col, gb[1]).tolist()[0], '03/04/2025')
        self.assertEqual(smartclean.fix_values('date', col, gb[1]).tolist()[2], '08/07/2025')

    def test_column_evidence_beats_country(self):
        col = pd.Series(['03/25/2025', '05/06/2025', '01/02/2025', '2025-07-08'])
        rules.use({'region': {'country': 'GB'}})
        f = [f for f in smartclean.column_fixes('Visit', {'kind': 'date'}, col) if f[0] == 'date'][0]
        self.assertFalse(f[1]['dayfirst'])


if __name__ == '__main__':
    unittest.main()
