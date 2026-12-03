"""Cleaning works on any kind of data, whatever the columns are called: healthcare, finance, retail, school."""
import os
import tempfile
import unittest
from pathlib import Path

import pandas as pd

TMP = tempfile.mkdtemp(prefix='dw_domains_')
os.environ['APPDATA'] = TMP

from workbench.core import smartclean  # noqa: E402
from workbench.studio import server  # noqa: E402


def clean(df):
    studio = server.Studio(recipes_path=Path(TMP) / f'r{id(df)}.json')
    doc = studio.add(df, 'T')
    studio.clean_everything(doc)
    return doc.session.df


FIRST = ['Ana', 'Ben', 'Cara', 'Dev', 'Eli', 'Fay', 'Gus', 'Hana', 'Ivan', 'Jo']
LAST = ['Diaz', 'Kim', 'Lopez', 'Nguyen', 'Patel', 'Reed', 'Shah']
N = 60


def cycle(values, i):
    return values[i % len(values)]


HEALTH = pd.DataFrame([{
    'Pt Identifier': cycle(['MRN{:06d}', 'mrn-{:06d}', 'MRN {:06d}', 'MRN{:06d}'], i).format(i + 1),
    'Prescriber': f'{1000000000 + 7919 * i:010d}' if i % 4 else f'{7919 * i + 42:010d}',   # some with leading zeros
    'Patient': cycle([f'{cycle(FIRST, i)} {cycle(LAST, i // 3)}', f'{cycle(LAST, i // 3).upper()}, {cycle(FIRST, i).upper()}',
                      f'{cycle(FIRST, i).lower()} {cycle(LAST, i // 3).lower()}'], i),
    'Birth': '25859' if i == 3 else cycle(['03/04/1980', '1975-12-01', '11/30/1990', '07/04/1965', '01/02/2001'], i),
    'Sex': cycle(['M', 'F', 'male', 'Female', 'm', 'F'], i),
    'Dx': cycle(['E11.9', 'e11.9', 'E119', 'I10', 'J45.909', 'J45909'], i),
    'Billed': cycle(['$1,234.50', '1234.5', '(200.00)', '$75', '-15.25', '#VALUE!'], i),
} for i in range(N)])

FINANCE = pd.DataFrame([{
    'Acct No': f'{(9876543 * i) % 10**10:010d}',
    'Ctry': cycle(['USA', 'United States', 'U.S.', 'US', 'Canada', 'CANADA'], i),
    'Txn Amt': cycle(['$1,234.50', '(300.00)', '-45.10', '12.00 USD', '45.10-', '€1.234,50'], i),
    'Rate': cycle(['4.5%', '4.50 %', '3%', '3.00%', '12%', '4.5%'], i),
    'Period': cycle(['Q1 2025', 'q1 2025', '2025 Q2', 'Q2-2025', 'Q3 25', 'Q4 2025'], i),
} for i in range(N)])


class DomainTests(unittest.TestCase):
    def test_healthcare_columns_are_read_from_their_values(self):
        kinds = {c: v['kind'] for c, v in smartclean.profile(HEALTH).items()}
        self.assertEqual(kinds, {'Pt Identifier': 'code', 'Prescriber': 'identifier', 'Patient': 'name', 'Birth': 'date',
                                 'Sex': 'category', 'Dx': 'medcode', 'Billed': 'money'})

    def test_healthcare_cleaning(self):
        out = clean(HEALTH)
        self.assertEqual(out['Pt Identifier'].str.fullmatch(r'MRN[- ]?\d{6}').mean(), 1.0)
        self.assertEqual(out['Pt Identifier'].str.replace(r'\D', '', regex=True).nunique(), N)
        self.assertEqual(out['Pt Identifier'].map(lambda x: x[3]).nunique(), 1)  # one way of writing them
        self.assertEqual(out['Prescriber'].tolist(), HEALTH['Prescriber'].tolist())  # ID numbers: never touched
        self.assertEqual(set(out['Sex']), {'M', 'F'})
        self.assertEqual(set(out['Dx']), {'E11.9', 'I10', 'J45.909'})
        self.assertEqual(out.loc[3, 'Birth'], '10/18/1970')                         # Excel day number 25859
        self.assertEqual(set(out['Billed']), {'1234.50', '-200.00', '75.00', '-15.25', ''})
        self.assertIn('Kim', ' '.join(out['Patient']))
        self.assertNotIn(',', ''.join(out['Patient']))

    def test_finance_cleaning(self):
        out = clean(FINANCE)
        self.assertEqual(out['Acct No'].tolist(), FINANCE['Acct No'].tolist())     # leading zeros kept
        self.assertEqual(out['Ctry'].nunique(), 2)                                   # one way to write the US, one for Canada
        self.assertIn('Canada', set(out['Ctry']))
        self.assertEqual(set(out['Txn Amt']), {'1234.50', '-300.00', '-45.10', '12.00', '€1.234,50'})  # euros never mixed in
        self.assertEqual(set(out['Rate']), {'4.5%', '3%', '12%'})
        self.assertEqual(set(out['Period']), {'Q1 2025', 'Q2 2025', 'Q3 2025', 'Q4 2025'})

    def test_money_reading(self):
        p = smartclean.parse_money
        self.assertEqual(p('€1.234,50'), (1234.5, 'EUR'))
        self.assertEqual(p('(1,200.00)'), (-1200.0, None))
        self.assertEqual(p('12.00 USD'), (12.0, 'USD'))
        self.assertEqual(p('45.10-'), (-45.1, None))
        self.assertIsNone(p('12 apples'))
        self.assertIsNone(p('Q1 2025'))


if __name__ == '__main__':
    unittest.main()
