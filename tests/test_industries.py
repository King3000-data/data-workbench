"""Data Workbench on seven industries' data: cleaning, the briefing and Predict find what's really there.

Each made-up dataset has a pattern planted in it (heart failure readmits more, one product has a sizing problem,
one payer tightens denials...). These tests check the app finds it from the data alone, with no setup."""
import os
import tempfile
import unittest
from pathlib import Path

TMP = tempfile.mkdtemp(prefix='dw_industries_')
os.environ['APPDATA'] = TMP

from workbench.core import briefing, industries, predict  # noqa: E402
from workbench.studio import server  # noqa: E402

EXPECT = {  # industry: (outcome column, value watched, time column, noun, a group the briefing must flag, a cleaned value)
    'hospital': ('Readmitted within 30 days', 'Y', 'Discharge Date (month)', 'encounters', 'Dx Description = Heart failure', ('Sex', {'F', 'M'})),
    'retail': ('Returned', 'Yes', 'Order Date (month)', 'orders', 'Product = Wrap Dress', ('Prime Member', {'Yes', 'No'})),
    'claims': ('Denied', 'Yes', 'Date of Service (month)', 'claims', 'Prior Auth on File = N', ('In Network', {'Yes', 'No'})),
    'loans': ('Defaulted', 'Yes', 'Issue Month', 'loans', 'Grade = D', ('Home Ownership', {'MORTGAGE', 'RENT', 'OWN'})),
    'hr': ('Left Company', 'Yes', 'Snapshot Quarter', 'employees', 'Department = Customer Support', ('Overtime', {'Yes', 'No'})),
    'saas': ('Churned', 'Yes', 'Month', 'accounts', 'Region = EMEA', ('Plan', {'Starter', 'Growth', 'Enterprise'})),
    'shipping': ('Delivered On Time', 'N', 'Ship Date (month)', 'shipments', 'Origin Hub = DFW', ('Carrier', {'UPS', 'FedEx', 'USPS', 'DHL eCommerce', 'OnTrac'})),
}
CACHE = {}


def cleaned(kind):
    if kind not in CACHE:
        studio = server.Studio(recipes_path=Path(TMP) / f'{kind}.json')
        docs = [studio.workspace.get(studio.open_path(f)['opened'][0]) for f in industries.write(kind, Path(TMP) / 'samples')]
        result = studio.clean_everything(docs[0])
        CACHE[kind] = (docs[0].session.df, result)
    return CACHE[kind]


class IndustryTests(unittest.TestCase):
    def test_each_industry_is_understood(self):
        for kind, (outcome, value, time, noun, group, (col, clean_values)) in EXPECT.items():
            with self.subTest(kind):
                df, result = cleaned(kind)
                self.assertEqual(result['rows_removed'], 4 if kind == 'saas' else 6)        # the planted exact duplicates
                self.assertLessEqual(set(df[col]) - {''}, clean_values)
                s = briefing.detect(df)
                self.assertEqual(s['outcomes'][0], {'column': outcome, 'value': value})
                self.assertEqual((s['time'], s['noun']), (time, noun))
                r = briefing.build(df)
                col_, val_ = group.split(' = ')
                self.assertIn({col_: val_}, [p['filters'] for p in r['populations']])

    def test_labels_are_never_averaged(self):
        for kind in ('hospital', 'retail', 'loans', 'shipping'):
            with self.subTest(kind):
                s = briefing.detect(cleaned(kind)[0])
                self.assertFalse([m for m in s['measures'] if any(w in m.lower() for w in ('npi', 'zip', 'drg', 'id', 'number'))])

    def test_cross_file_fill_and_moves_in_retail(self):
        df, result = cleaned('retail')
        self.assertGreater(result['moved'], 20)                       # emails and phones typed in each other's column
        self.assertIn('Loyalty Tier', df.columns)                      # added from Customers.csv, matched on email
        self.assertGreater(df['Loyalty Tier'].ne('').mean(), 0.95)

    def test_small_lookup_tables_fill_in(self):
        for kind, added in (('hospital', 'Attending Physician'), ('shipping', 'Hub City'), ('claims', 'What it means')):
            with self.subTest(kind):
                df, result = cleaned(kind)
                self.assertIn(added, df.columns)                       # doctor by NPI, city by hub code, meaning by denial code

    def test_predict_finds_the_real_drivers(self):
        df, _ = cleaned('claims')
        feats = [f['name'] for f in predict.features(df, 'Denied', 'Yes') if f['use']]
        self.assertNotIn('Claim No.', feats)
        model, report = predict.build(df, 'Denied', 'Yes', feats)
        top = ' '.join(d['column'] for d in report['drivers'][:3])
        self.assertIn('Prior Auth on File', top)
        self.assertGreater(report['auc'], 0.62)


if __name__ == '__main__':
    unittest.main()
