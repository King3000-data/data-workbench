"""Smart clean: reads any table (not just student data), fixes what the data suggests, moves values that sit in
the wrong column, and fills gaps from another open file."""
import os
import random
import tempfile
import unittest
from pathlib import Path

import pandas as pd

TMP = tempfile.mkdtemp(prefix='dw_smart_test_')
os.environ['APPDATA'] = TMP

from workbench.core import pipeline, smartclean  # noqa: E402
from workbench.studio import server  # noqa: E402

FIRST = ['Ana', 'Ben', 'Cara', 'Dev', 'Eli', 'Fay', 'Gus', 'Hana', 'Ivan', 'Jo']
LAST = ['Diaz', 'Kim', 'Lopez', 'Nguyen', 'Patel', 'Reed', 'Shah', 'Stone']


def made_up_orders(n=200, seed=7):
    """A fictional online shop's orders, written messily the way exports usually are."""
    rnd = random.Random(seed)
    people = []
    for i in range(40):
        f, l = rnd.choice(FIRST), rnd.choice(LAST)
        people.append({'name': f'{f} {l}', 'email': f'{f.lower()}.{l.lower()}{i}@example.com',
                       'phone': f'{rnd.randint(201, 989)}555{rnd.randint(1000, 9999)}', 'tier': rnd.choice(['Gold', 'Silver'])})
    rows = []
    for i in range(n):
        p = rnd.choice(people)
        status = rnd.choice(['Shipped', 'shipped', 'SHIPPED', 'Pending', 'Delivered', 'delivered '])
        rows.append({
            'Order ID': f'ord-{1000 + i}' if i % 3 else f'ORD {1000 + i}',
            'Customer': p['name'],
            'Email': p['email'].upper() if i % 5 == 0 else p['email'],
            'Phone': p['phone'] if i % 4 else f"({p['phone'][:3]}) {p['phone'][3:6]}-{p['phone'][6:]}",
            'Order Date': f'2026-0{rnd.randint(1, 9)}-1{rnd.randint(0, 9)}',
            'Amount': f'{rnd.randint(5, 400)}.{rnd.randint(0, 99):02d}' if i % 6 else f'${rnd.randint(5, 400)}',
            'Status': status,
            'Prime': rnd.choice(['Yes', 'Yes', 'No', 'yes', 'N']),
            'ZIP': rnd.choice(['2134', '02139', '94105', '10001-1234']),
        })
    df = pd.DataFrame(rows)
    # mistakes: emails typed into the Phone column, phones into the Email column, a few blanks
    df.loc[3, ['Email', 'Phone']] = ['', people[0]['email']]
    df.loc[8, ['Email', 'Phone']] = [df.loc[8, 'Phone'], df.loc[8, 'Email']]
    df.loc[12, 'Phone'] = ''
    return df, people


class SmartCleanTests(unittest.TestCase):
    def setUp(self):
        self.df, self.people = made_up_orders()

    def test_profile_reads_column_types_from_the_data(self):
        kinds = {c: v['kind'] for c, v in smartclean.profile(self.df).items()}
        for col, kind in {'Email': 'email', 'Phone': 'phone', 'Order Date': 'date', 'Amount': 'money',
                          'Status': 'category', 'Prime': 'bool', 'ZIP': 'zip'}.items():
            self.assertEqual(kinds[col], kind, col)

    def test_fixes_follow_the_columns_own_majority(self):
        prof, fixes = smartclean.plan(self.df)
        out = pipeline.run(self.df, [{'operation': 'smart_fix', 'params': {'fixes': fixes}, 'columns': []}], {})
        self.assertEqual(set(out['Status']), {'Shipped', 'Pending', 'Delivered'})  # case & spaces settle on the usual spelling
        self.assertTrue(out['Amount'].str.fullmatch(r'\d+\.\d\d').all())
        self.assertLessEqual(set(out['Prime']), {'Yes', 'No'})
        self.assertIn('02134', set(out['ZIP']))
        self.assertEqual(out['Order ID'].head(3).tolist(), ['ORD-1000', 'ORD-1001', 'ORD-1002'])  # one way of writing codes

    def test_values_in_the_wrong_column_are_moved(self):
        kinds = {c: v['kind'] for c, v in smartclean.profile(self.df).items()}
        out, moved, notes = smartclean.move_misplaced(self.df, kinds)
        self.assertGreaterEqual(moved, 2)
        self.assertEqual(out.loc[3, 'Email'], self.people[0]['email'])
        self.assertEqual(out.loc[3, 'Phone'], '')
        self.assertIn('@', out.loc[8, 'Email'])
        self.assertNotIn('@', out.loc[8, 'Phone'])

    def test_another_file_fills_gaps_in_this_tables_format(self):
        customers = pd.DataFrame([{'E-mail': p['email'], 'Phone': f"{p['phone'][:3]}-{p['phone'][3:6]}-{p['phone'][6:]}",
                                   'Tier': p['tier']} for p in self.people]).rename(columns={'E-mail': 'Email'})
        orders = self.df.copy()
        orders['Phone'] = orders['Phone'].map(lambda v: v if '@' in v or not v else
                                              f"({''.join(filter(str.isdigit, v))[:3]}) {''.join(filter(str.isdigit, v))[3:6]}-{''.join(filter(str.isdigit, v))[6:]}")
        spec = smartclean.fill_plan(orders, customers, 'Customers')
        self.assertEqual(spec['left_key'], 'Email')  # an email beats a name as the match key
        self.assertIn('Tier', spec['add'])
        out, counts = smartclean.fill_from(orders, customers, spec)
        self.assertGreaterEqual(counts['filled'], 1)
        self.assertRegex(out.loc[12, 'Phone'], r'^\(\d{3}\) \d{3}-\d{4}$')  # written like the rest of this column
        self.assertEqual(counts['conflicts'], 0)  # 408-555-1234 vs (408) 555-1234 is not a disagreement
        self.assertTrue(out['Tier'].ne('').mean() > 0.9)

    def test_clean_everything_uses_open_files_and_replays(self):
        studio = server.Studio(recipes_path=Path(TMP) / 'r.json')
        customers = pd.DataFrame([{'Email': p['email'], 'Tier': p['tier']} for p in self.people])
        doc = studio.add(self.df, 'Orders')
        other = studio.add(customers, 'Customers')
        studio.meta.setdefault(other.id, {'log': []})['source'] = {'kind': 'file'}
        out = studio.clean_everything(doc)
        self.assertGreater(out['cells'], 100)
        self.assertGreaterEqual(out['moved'], 2)
        self.assertEqual(out['fills'][0]['source'], 'Customers')
        clean = doc.session.df
        self.assertIn('Tier', clean.columns)
        self.assertEqual(set(clean['Status']), {'Shipped', 'Pending', 'Delivered'})
        steps = [e['step'] for e in studio.meta[doc.id]['log']]
        again = pipeline.run(self.df, steps, studio.references(doc.id))  # Refresh / projects replay the same result
        self.assertTrue(again.reset_index(drop=True)[clean.columns].equals(clean.reset_index(drop=True)[clean.columns]))


if __name__ == '__main__':
    unittest.main()
