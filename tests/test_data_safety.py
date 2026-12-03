"""Clean everything must never quietly damage real data. Each test is a trap: a value that looks wrong but is right."""
import os
import tempfile
import unittest
import warnings
from pathlib import Path

import pandas as pd

TMP = tempfile.mkdtemp(prefix='dw_safety_')
os.environ['APPDATA'] = TMP

from workbench.core import pipeline  # noqa: E402
from workbench.studio import server  # noqa: E402

N = 40


def clean(df):
    warnings.filterwarnings('ignore')
    studio = server.Studio(recipes_path=Path(TMP) / f'{id(df)}.json')
    doc = studio.add(df, 'T')
    result = studio.clean_everything(doc)
    return doc.session.df.reset_index(drop=True), result, studio, doc


class DataSafetyTests(unittest.TestCase):
    def test_na_as_north_america_is_kept(self):
        out, *_ = clean(pd.DataFrame({'Region': ['NA', 'EMEA', 'APAC', 'LATAM'] * 10, 'Sales': [str(i) for i in range(N)]}))
        self.assertEqual((out['Region'] == 'NA').sum(), 10)

    def test_real_placeholders_still_go(self):
        out, *_ = clean(pd.DataFrame({'Payer': ['Medicare', 'Medicaid', 'N/A', 'Commercial'] * 10, 'k': [str(i) for i in range(N)]}))
        self.assertNotIn('N/A', set(out['Payer']))

    def test_day_first_dates_stay_day_first(self):
        df = pd.DataFrame({'Datum': ['25/03/2025', '03/04/2025', '14/02/2025', '2025-06-07'] * 10, 'v': [str(i) for i in range(N)]})
        out, *_ = clean(df)
        self.assertEqual(set(out['Datum']), {'25/03/2025', '03/04/2025', '14/02/2025', '07/06/2025'})  # 3 April stays 3 April

    def test_mixed_date_conventions_are_left_alone_and_reported(self):
        df = pd.DataFrame({'When': ['25/03/2025', '03/25/2025', '03/04/2025'] * 13 + ['x'], 'v': [str(i) for i in range(N)]})
        out, result, *_ = clean(df)
        self.assertEqual(out['When'].tolist(), df['When'].tolist())
        self.assertTrue(any('day-first' in r for r in result['reviews']))

    def test_identical_rows_without_an_id_are_kept(self):
        df = pd.DataFrame({'Date': ['2025-01-05'] * 3 + [f'2025-01-{i % 28 + 1:02d}' for i in range(N - 3)],
                           'Item': ['Coffee'] * 3 + [f'Item{i}' for i in range(N - 3)], 'Amount': ['4.50'] * 3 + [str(i) for i in range(N - 3)]})
        out, result, *_ = clean(df)
        self.assertEqual(len(out), N)
        self.assertEqual(result['identical_kept'], 2)
        self.assertIn('Coffee', set(out['Item']))                     # words in a code-like column aren't capitalised

    def test_identical_rows_with_an_id_are_removed(self):
        df = pd.DataFrame({'Order ID': [f'A-{i}' for i in range(N)], 'Amount': [str(i) for i in range(N)]})
        df = pd.concat([df, df.iloc[[0, 1]]], ignore_index=True)
        out, result, *_ = clean(df)
        self.assertEqual(result['rows_removed'], 2)

    def test_name_particles_keep_their_small_letters(self):
        out, *_ = clean(pd.DataFrame({'Name': ['van der Berg, Anna', 'de la Cruz, Maria', 'JOHN SMITH', 'ludwig van beethoven'] * 10,
                                      'k': [str(i) for i in range(N)]}))
        self.assertTrue({'Anna van der Berg', 'Maria de la Cruz', 'John Smith', 'Ludwig van Beethoven'} <= set(out['Name']))

    def test_phones_that_cant_be_formatted_are_kept_and_replay_matches(self):
        df = pd.DataFrame({'Phone': ['409-555-1234', '+44 20 7946 0958', '555-1234', '(409) 555-1234 ext 12'] * 12,
                           'k': [str(i) for i in range(48)]})
        out, result, studio, doc = clean(df)
        self.assertIn('+44 20 7946 0958', set(out['Phone']))
        self.assertIn('555-1234', set(out['Phone']))
        self.assertNotIn('INVALID PHONE', set(out['Phone']))
        steps = [e['step'] for e in studio.meta[doc.id]['log'] if e.get('step')]
        again = pipeline.run(df, steps, studio.references(doc.id)).reset_index(drop=True)
        self.assertEqual(again['Phone'].tolist(), out['Phone'].tolist())   # Refresh / projects give the same result

    def test_state_abbreviations_stay_capitals(self):
        out, *_ = clean(pd.DataFrame({'St': ['TX', 'ON', 'BC', 'CA', 'OR', 'IN', 'tx', 'Texas'] * 6, 'k': [str(i) for i in range(48)]}))
        self.assertIn('TX', set(out['St']))
        self.assertNotIn('tx', set(out['St']))

    def test_gender_beyond_two_values_is_kept(self):
        out, *_ = clean(pd.DataFrame({'Gender': ['F', 'M', 'X', 'Nonbinary', 'Female', 'Male', 'U', 'f'] * 6, 'k': [str(i) for i in range(48)]}))
        self.assertEqual(set(out['Gender']), {'F', 'M', 'X', 'Nonbinary', 'U'})

    def test_canadian_postal_codes_and_european_thousands_untouched(self):
        df = pd.DataFrame({'Zip': ['77001', 'M5V 3L9', 'K1A 0B1', '10001'] * 10, 'Menge': ['1.234', '2.500', '12', '1.000.000'] * 10,
                           'k': [str(i) for i in range(N)]})
        out, *_ = clean(df)
        self.assertIn('M5V 3L9', set(out['Zip']))
        self.assertEqual(out['Menge'].tolist(), df['Menge'].tolist())


if __name__ == '__main__':
    unittest.main()


class FileReadingTests(unittest.TestCase):
    def test_hard_csv_files(self):
        from workbench.core.files import read_table
        d = Path(tempfile.mkdtemp())
        (d / 'win.csv').write_bytes('Name,City\nJosé,Montréal\n'.encode('cp1252'))
        (d / 'semi.csv').write_text('Name;Amount\nAnn;1,50\n', encoding='utf-8')
        (d / 'ragged.csv').write_text('A,B\n1,2,3\n4\n', encoding='utf-8')
        (d / 'empty.csv').write_text('')
        self.assertEqual(read_table(d / 'win.csv').iloc[0].tolist(), ['José', 'Montréal'])
        self.assertEqual(read_table(d / 'semi.csv').iloc[0].tolist(), ['Ann', '1,50'])
        ragged = read_table(d / 'ragged.csv')
        self.assertEqual(ragged.iloc[0].tolist(), ['1', '2', '3'])          # nothing shifted or lost
        with self.assertRaisesRegex(ValueError, 'empty'):
            read_table(d / 'empty.csv')
