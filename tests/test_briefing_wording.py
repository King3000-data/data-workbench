import threading
import unittest

import numpy as np
import pandas as pd

from workbench.core import briefing as b


def monthly(n_months=24, seed=1, rate=lambda i: 0.2, extra=None):
    rng = np.random.default_rng(seed)
    rows = []
    for i in range(n_months):
        month = f"{2024 + i // 12}-{i % 12 + 1:02d}"
        for _ in range(300):
            row = {'Visit Month': month, 'Readmitted': 'Y' if rng.random() < rate(i) else 'N',
                   'Sex': rng.choice(['M', 'Male', 'F', 'Female', 'm']), 'Unit': rng.choice(['North', 'South', 'East']),
                   'Unit Price': f"{rng.normal(14.2, 1):.2f}", 'Int. Rate': f"{rng.normal(13.5, 0.5):.1f}",
                   'Age': f"{rng.normal(60, 5):.0f}", 'Prior Auth': rng.choice(['Y', 'N', 'N/A', 'NULL', '-'])}
            if extra:
                row.update(extra(i, rng))
            rows.append(row)
    return pd.DataFrame(rows)


class WordingTests(unittest.TestCase):
    def test_m_and_male_are_one_group_written_in_full(self):
        v = pd.Series(['M', 'Male', 'F', 'Female', 'm', 'M'])
        self.assertEqual(set(b._one_spelling(v)), {'Male', 'Female'})

    def test_placeholders_read_as_blank(self):
        frame = pd.DataFrame({'a': ['Y', 'N/A', 'NULL', '-', 'N']})
        self.assertEqual(list(b._vals(frame, 'a')), ['Y', '', '', '', 'N'])

    def test_yes_no_column_with_placeholders_is_still_yes_no(self):
        frame = pd.DataFrame({'Prior Auth': ['Y', 'N', 'N/A', 'NULL', '-']})
        b._note_binary(frame, ['Prior Auth'])
        self.assertEqual(b.group_part('Prior Auth', 'N'), 'No prior auth')

    def test_money_shows_cents_and_rates_show_percent(self):
        self.assertEqual(b.fmt({'kind': 'mean', 'unit': 'money'}, 14.2), '$14.20')
        self.assertEqual(b.fmt({'kind': 'mean', 'unit': 'money'}, 22198.4), '$22,198')
        self.assertEqual(b.fmt({'kind': 'mean', 'unit': 'percent'}, 13.66), '13.7%')
        self.assertEqual(b.fmt({'kind': 'mean', 'unit': 'share'}, 0.1366), '13.7%')
        units = b._units(monthly(2), ['Unit Price', 'Int. Rate', 'Age'])
        self.assertEqual(units, {'Unit Price': 'money', 'Int. Rate': 'percent'})

    def test_steady_averages_share_one_line(self):
        r = b.build(monthly())
        calm = [f for f in r['findings'] if f['kind'] == 'steady']
        self.assertEqual(len(calm), 1)
        self.assertTrue(calm[0]['title'].startswith('No real change in '))
        self.assertFalse([f for f in r['findings'] if f['kind'] == 'trend' and 'Average' in f['title'] and 'steady' in f['title']])

    def test_a_season_is_not_a_trend(self):
        # high in winter, low in summer, the same every year: never 'getting worse'
        season = lambda i: 0.3 if i % 12 in (0, 1, 2, 9, 10, 11) else 0.12
        r = b.build(monthly(24, rate=season))
        trend = next(f for f in r['findings'] if f['kind'] == 'trend' and f['metric'].startswith('rate:'))
        self.assertEqual(trend['severity'], 'info', trend['title'])

    def test_a_real_rise_is_reported_against_the_same_months_last_year(self):
        r = b.build(monthly(24, rate=lambda i: 0.12 if i < 12 else 0.24))
        trend = next(f for f in r['findings'] if f['kind'] == 'trend' and f['metric'].startswith('rate:'))
        self.assertEqual(trend['severity'], 'watch')
        self.assertIn('2024', trend['title'])
        self.assertIn('2025', trend['title'])

    def test_steady_never_sits_next_to_a_different_guess(self):
        r = b.build(monthly())
        for f in r['findings']:
            if 'steady at about' in f['title'] and 'Best guess' in f['text']:
                said = f['title'].rsplit('about ', 1)[1].split(' ')[0]
                guess = f['text'].split('about ', 1)[1].split(' ')[0]
                self.assertEqual(said, guess, f)

    def test_first_step_names_the_group_in_quotes(self):
        r = b.build(monthly(24))
        for step in r['todo']:
            self.assertNotRegex(step, r'Look at (no|with|not) ')

    def test_yes_no_answers_are_per_request(self):
        # two tables read at the same time: one where 'Grade' is yes/no, one where it is a letter
        yes_no = pd.DataFrame({'Grade': ['Y', 'N'] * 5})
        letters = pd.DataFrame({'Grade': ['A', 'B', 'N'] * 5})
        out = {}

        def read(name, frame, wait):
            b._note_binary(frame, ['Grade'])
            wait.wait(1)
            out[name] = b.group_part('Grade', 'N')

        e = threading.Event()
        ts = [threading.Thread(target=read, args=('yn', yes_no, e)), threading.Thread(target=read, args=('letters', letters, e))]
        for t in ts:
            t.start()
        e.set()
        for t in ts:
            t.join()
        self.assertEqual(out['yn'], 'No grade')
        self.assertNotIn('No', out['letters'].split()[0])


if __name__ == '__main__':
    unittest.main()
