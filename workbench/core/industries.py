"""Made-up but realistic sample data from several industries, for trying Data Workbench on more than school data.

Every person, company and number here is invented. What is real is the *shape*: the code systems (ICD-10 diagnoses,
MS-DRGs, CPT procedures, claim denial reason codes, NPI check digits, Amazon-style order numbers, LendingClub-style
loan grades, real carriers and airport hubs) and the rough rates, taken from published benchmarks:

* Hospital readmissions: Medicare 30-day rates around 25% for heart failure, 19% heart attack, 18% pneumonia, drifting down.
* Online returns: about 20% overall; apparel 30-40%, electronics 8-10%, beauty 4-10%, home 15-20%.
* Insurance claims: initial denials about 12% overall; traditional Medicare ~4%, commercial ~15-20%, Medicaid ~17%.
* Consumer loans: defaults climb with grade, from a few percent (A) to over a third (G).
* Employee turnover: about 2% of staff quit each month (20-25% a year), more with overtime and long commutes.
* Software subscriptions: monthly churn about 5% small plans, 2-3% mid, under 1% enterprise.

Each dataset is written the way real exports arrive: mixed date and money formats, inconsistent capitals, placeholders
such as N/A, a few values in the wrong column, and recent rows whose outcome isn't known yet (blank).
"""
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

VERSION = '2'
FIRST = ['James', 'Mary', 'Robert', 'Patricia', 'John', 'Jennifer', 'Michael', 'Linda', 'David', 'Elizabeth', 'William',
         'Barbara', 'Richard', 'Susan', 'Joseph', 'Jessica', 'Thomas', 'Sarah', 'Carlos', 'Maria', 'Wei', 'Aisha', 'Mohammed',
         'Priya', 'Luis', 'Ana', 'Kevin', 'Grace', 'Diego', 'Fatima', 'Andre', 'Keisha', 'Hiroshi', 'Olga', 'Tyrone', 'Nguyen']
LAST = ['Smith', 'Johnson', 'Williams', 'Brown', 'Jones', 'Garcia', 'Miller', 'Davis', 'Rodriguez', 'Martinez', 'Hernandez',
        'Lopez', 'Gonzalez', 'Wilson', 'Anderson', 'Thomas', 'Taylor', 'Moore', 'Jackson', 'Martin', 'Lee', 'Perez', 'Thompson',
        'White', 'Harris', 'Clark', 'Lewis', 'Robinson', 'Walker', 'Young', 'Patel', 'Nguyen', 'Kim', "O'Brien", 'McDonald']
STATES = [('TX', 'Texas'), ('CA', 'California'), ('FL', 'Florida'), ('NY', 'New York'), ('IL', 'Illinois'), ('PA', 'Pennsylvania'),
          ('OH', 'Ohio'), ('GA', 'Georgia'), ('NC', 'North Carolina'), ('NJ', 'New Jersey'), ('MA', 'Massachusetts'), ('WA', 'Washington'),
          ('AZ', 'Arizona'), ('LA', 'Louisiana')]
ZIP_START = {'TX': '77', 'CA': '90', 'FL': '33', 'NY': '10', 'IL': '60', 'PA': '19', 'OH': '43', 'GA': '30', 'NC': '27',
             'NJ': '07', 'MA': '02', 'WA': '98', 'AZ': '85', 'LA': '70'}
AREA = {'TX': ['409', '713', '512', '214'], 'CA': ['213', '415', '619'], 'FL': ['305', '407'], 'NY': ['212', '718'], 'IL': ['312'],
        'PA': ['215'], 'OH': ['614'], 'GA': ['404'], 'NC': ['919'], 'NJ': ['201'], 'MA': ['617'], 'WA': ['206'], 'AZ': ['602'], 'LA': ['504']}

INDUSTRIES = {
    'hospital': ('Hospital readmissions', 'Hospital discharges with diagnoses, payers and 30-day readmissions'),
    'retail': ('Online store returns', 'Orders from an online store, with categories, Prime and returns'),
    'claims': ('Insurance claims', 'Medical claims by payer and procedure, with denials and reasons'),
    'loans': ('Consumer loans', 'Personal loans by grade, income and purpose, with defaults'),
    'hr': ('Employee turnover', 'Quarterly staff snapshots with pay, overtime and who left'),
    'saas': ('Software subscriptions', 'Monthly accounts by plan with usage and churn'),
    'shipping': ('Package shipping', 'Parcels by carrier, service and route, with on-time delivery'),
}


# ----------------------------------------------------------------------------------------------- helpers
def _rng(name):
    return np.random.default_rng(abs(hash(name)) % (2 ** 32) if False else sum(map(ord, name)) * 7919)


def _pick(r, values, n, p=None):
    return np.array(values, dtype=object)[r.choice(len(values), n, p=p)]


def _logit(x):
    return 1 / (1 + np.exp(-x))


def _rate(base):
    return np.log(base / (1 - base))


def _names(r, n):
    f, l = _pick(r, FIRST, n), _pick(r, LAST, n)
    out = []
    for a, b, k in zip(f, l, r.random(n)):
        out.append(f'{b}, {a}' if k < 0.15 else f'{a} {b}'.upper() if k < 0.22 else f'{a} {b}'.lower() if k < 0.26
                   else f' {a}  {b} ' if k < 0.29 else f'{a} {b}')
    return np.array(out, dtype=object), f, l


def _date_text(r, d, us=0.75, iso=0.2):
    """A date written the way different systems export it (mostly 03/04/2025, some 2025-03-04, a few March 4, 2025)."""
    k = r.random()
    if k < us:
        return d.strftime('%m/%d/%Y') if r.random() < 0.85 else f'{d.month}/{d.day}/{d.year}'
    if k < us + iso:
        return d.strftime('%Y-%m-%d')
    return f"{d.strftime('%B')} {d.day}, {d.year}"


def _money_text(r, x):
    k = r.random()
    if k < 0.55:
        return f'${x:,.2f}'
    if k < 0.8:
        return f'{x:.2f}'
    if k < 0.92:
        return f'{x:,.2f}'
    return f'$ {x:,.0f}'


def _phone(r, state):
    a = r.choice(AREA[state])
    num = f'{a}{r.integers(200, 999)}{r.integers(1000, 9999)}'
    k = r.random()
    return (f'({num[:3]}) {num[3:6]}-{num[6:]}' if k < 0.5 else f'{num[:3]}-{num[3:6]}-{num[6:]}' if k < 0.75
            else f'{num[:3]}.{num[3:6]}.{num[6:]}' if k < 0.85 else num if k < 0.95 else f'+1 {num[:3]} {num[3:6]} {num[6:]}')


def _email(r, first, last, domain):
    e = f"{first[0]}{last}".lower().replace("'", '') + f'{r.integers(1, 999)}@{domain}'
    return e.upper() if r.random() < 0.06 else (' ' + e if r.random() < 0.03 else e)


def _zip(r, state):
    z = ZIP_START[state] + f'{r.integers(0, 999):03d}'
    return z.lstrip('0') if r.random() < 0.6 and z.startswith('0') else z  # Excel ate the leading zero


def _npi(base9):
    """A 10-digit NPI with a valid check digit (Luhn over the '80840' prefix, as CMS specifies)."""
    digits = [int(c) for c in '80840' + base9]
    total = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2 == 0:
            d *= 2
            d = d - 9 if d > 9 else d
        total += d
    return base9 + str((10 - total % 10) % 10)


def _mess(frame, r, placeholders=(), swap=None, dupes=6, blank_tokens=('N/A', 'NULL', '-', '')):
    """Real-export problems: placeholders, a few swapped columns, a few exact duplicate rows."""
    out = frame.copy()
    n = len(out)
    for col in placeholders:
        idx = r.choice(n, max(1, n // 60), replace=False)
        out.loc[out.index[idx], col] = _pick(r, list(blank_tokens), len(idx))
    if swap:
        a, b = swap
        idx = r.choice(n, max(2, n // 250), replace=False)
        out.loc[out.index[idx], [a, b]] = out.loc[out.index[idx], [b, a]].to_numpy()
    if dupes:
        out = pd.concat([out, out.iloc[r.choice(n, dupes, replace=False)]], ignore_index=True)
    return out


# ------------------------------------------------------------------------------------------------ hospital
DX = [  # ICD-10-CM, MS-DRG, condition, base 30-day readmission rate, share of discharges, typical length of stay
    ('I50.9', '291', 'Heart failure', 0.235, 0.16, 5.0), ('I21.4', '280', 'Heart attack (NSTEMI)', 0.165, 0.08, 4.2),
    ('J18.9', '193', 'Pneumonia', 0.165, 0.13, 4.6), ('J44.1', '190', 'COPD flare', 0.19, 0.10, 3.9),
    ('A41.9', '871', 'Sepsis', 0.17, 0.12, 6.4), ('N39.0', '690', 'Urinary tract infection', 0.12, 0.09, 3.4),
    ('E11.65', '637', 'Diabetes with high blood sugar', 0.15, 0.06, 3.6), ('K57.32', '392', 'Diverticulitis', 0.10, 0.05, 3.8),
    ('M17.11', '470', 'Knee replacement', 0.04, 0.11, 2.1), ('I63.9', '065', 'Stroke', 0.12, 0.10, 4.8),
]
DOCTORS = [('Anita Shah', 'Cardiology'), ('Marcus Bell', 'Hospital Medicine'), ('Rosa Delgado', 'Pulmonology'),
           ('Daniel Okafor', 'Hospital Medicine'), ('Emily Chen', 'Infectious Disease'), ('Victor Ramos', 'Orthopedics'),
           ('Hannah Weiss', 'Neurology'), ('Samuel Price', 'Internal Medicine'), ('Leah Novak', 'Endocrinology')]


def hospital(n=6000):
    r = _rng('hospital')
    start = date(2024, 1, 1)
    days = r.integers(0, 668, n)                             # Jan 2024 - Oct 2025
    discharge = [start + timedelta(int(d)) for d in days]
    # patients come back: about 4,300 people for 6,000 stays, the chronically ill most often
    people = int(n * 0.72)
    p_i = r.choice(people, n, p=(w := 1 / np.arange(1, people + 1) ** 0.35) / w.sum())
    p_age = np.clip(r.normal(68, 14, people), 19, 101).astype(int)
    p_dob = [date(2025 - a, int(r.integers(1, 13)), int(r.integers(1, 29))) for a in p_age]
    p_sex = _pick(r, ['F', 'M'], people, [0.53, 0.47])
    p_names, _, _ = _names(r, people)
    p_mrn = [f'{(i * 104729 + 7) % 10**7:07d}' for i in range(people)]
    p_dx = r.choice(len(DX), people, p=np.array([d[4] for d in DX]) / sum(d[4] for d in DX))
    dx_i = np.where(r.random(n) < 0.6, p_dx[p_i], r.choice(len(DX), n, p=np.array([d[4] for d in DX]) / sum(d[4] for d in DX)))
    age = p_age[p_i]
    payer = _pick(r, ['Medicare', 'Medicare Advantage', 'Medicaid', 'Commercial', 'Self-pay'], n, [0.38, 0.17, 0.17, 0.24, 0.04])
    payer = np.where(age >= 65, np.where(r.random(n) < 0.7, 'Medicare', 'Medicare Advantage'), np.where(payer == 'Medicare', 'Commercial', payer))
    unit = _pick(r, ['3 East', '4 West', '5 North', 'ICU Step-Down', 'Ortho 2'], n)
    unit = np.where(np.array([DX[i][0] for i in dx_i]) == 'M17.11', 'Ortho 2', unit)
    los = np.maximum(1, np.round(r.gamma(2.2, np.array([DX[i][5] for i in dx_i]) / 2.2))).astype(int)
    dispo = _pick(r, ['Home', 'Home with home health', 'Skilled nursing facility', 'Left against medical advice', 'Rehab facility'],
                  n, [0.52, 0.2, 0.17, 0.03, 0.08])
    month = np.array([(d.year - 2024) * 12 + d.month for d in discharge])
    x = (_rate(np.array([DX[i][3] for i in dx_i])) + 0.012 * (age - 68) + 0.06 * (los - 4)
         + 0.45 * (dispo == 'Skilled nursing facility') + 0.9 * (dispo == 'Left against medical advice')
         + 0.25 * (payer == 'Medicaid') - 0.012 * month                          # the hospital slowly improving overall…
         + np.where(unit == '4 West', 0.05 * np.maximum(0, month - 10), 0))       # …except 4 West, worse since a staffing change
    readmit = np.where(r.random(n) < _logit(x), 'Y', 'N')
    open_window = np.array([d > date(2025, 10, 3) for d in discharge])          # discharged in the last 30 days: not known yet
    readmit = np.where(open_window, '', readmit)
    charges = np.round(los * r.normal(4200, 900, n).clip(1800) + np.where(dx_i == 8, 28000, 0), 2)
    names = p_names[p_i]
    dob = [p_dob[i] for i in p_i]
    doc_i = r.integers(0, len(DOCTORS), n)
    npis = [_npi(f'1{(i * 7919 + 13) % 10**8:08d}') for i in range(len(DOCTORS))]
    frame = pd.DataFrame({
        'Encounter #': [f'ENC{2024000000 + i * 37:010d}' for i in range(n)],
        'MRN': [(f'MRN{p_mrn[i]}', f'mrn-{p_mrn[i]}', p_mrn[i])[int(k)] for i, k in zip(p_i, r.choice(3, n, p=[0.7, 0.15, 0.15]))],
        'Patient Name': names,
        'DOB': [str((d - date(1899, 12, 30)).days) if k < 0.02 else _date_text(r, d) for d, k in zip(dob, r.random(n))],
        'Sex': [s_ if k < 0.8 else {'F': 'Female', 'M': 'Male'}[s_] if k < 0.95 else s_.lower() for s_, k in zip(p_sex[p_i], r.random(n))],
        'Admit Date': [_date_text(r, d - timedelta(int(s))) for d, s in zip(discharge, los)],
        'Discharge Date': [_date_text(r, d, us=0.9, iso=0.1) for d in discharge],
        'Principal Dx': [(DX[i][0] if k < 0.7 else DX[i][0].replace('.', '') if k < 0.9 else DX[i][0].lower()) for i, k in zip(dx_i, r.random(n))],
        'Dx Description': [DX[i][2] for i in dx_i],
        'MS-DRG': [DX[i][1] for i in dx_i],
        'Unit': unit,
        'Attending NPI': [npis[i] for i in doc_i],
        'Payer': [p if k < 0.85 else p.upper() if k < 0.93 else p.lower() + ' ' for p, k in zip(payer, r.random(n))],
        'Age': age.astype(str),
        'LOS (days)': los.astype(str),
        'Total Charges': [_money_text(r, c) for c in charges],
        'Discharge Disposition': dispo,
        'Readmitted within 30 days': readmit,
    })
    frame = _mess(frame, r, placeholders=['Discharge Disposition', 'Payer'])
    doctors = pd.DataFrame({'NPI': npis, 'Attending Physician': [d[0] for d in DOCTORS], 'Specialty': [d[1] for d in DOCTORS]})
    return {'Hospital discharges.csv': frame, 'Physicians (NPI lookup).csv': doctors}


# -------------------------------------------------------------------------------------------------- retail
CATEGORIES = [  # category, return rate, share of orders, products with typical prices
    ('Apparel', 0.32, 0.30, [('Slim Fit Jeans', 49.99), ('Running Jacket', 89.0), ('Cotton Tee 3-Pack', 24.99), ('Wrap Dress', 64.5)]),
    ('Shoes', 0.24, 0.12, [('Trail Running Shoes', 119.95), ('Leather Loafers', 89.99), ('Kids Sneakers', 39.99)]),
    ('Electronics', 0.09, 0.16, [('Wireless Earbuds', 79.99), ('USB-C Charger 65W', 34.99), ('4K Streaming Stick', 49.99), ('Smart Watch', 199.0)]),
    ('Home & Kitchen', 0.15, 0.18, [('Air Fryer 6qt', 99.99), ('Bamboo Cutting Board', 19.99), ('Blackout Curtains', 32.5)]),
    ('Beauty', 0.06, 0.14, [('Vitamin C Serum', 22.0), ('Hair Dryer Ionic', 59.99), ('SPF 50 Sunscreen', 14.99)]),
    ('Toys', 0.10, 0.10, [('Building Blocks 500pc', 29.99), ('Remote Control Car', 44.99), ('Puzzle 1000pc', 16.99)]),
]


def retail(n=8000):
    r = _rng('retail')
    customers = 2200
    cf, cl = _pick(r, FIRST, customers), _pick(r, LAST, customers)
    cstate = [STATES[i] for i in r.choice(len(STATES), customers)]
    cemail = [f"{a[0]}{b}".lower().replace("'", '') + f'{i}@example.com' for i, (a, b) in enumerate(zip(cf, cl))]
    tier = _pick(r, ['Bronze', 'Silver', 'Gold', 'Platinum'], customers, [0.5, 0.3, 0.15, 0.05])
    serial_returner = r.random(customers) < 0.06
    who = r.choice(customers, n)
    start = date(2024, 7, 1)
    when = [start + timedelta(int(d)) for d in r.integers(0, 488, n)]            # Jul 2024 - Oct 2025
    cat_i = r.choice(len(CATEGORIES), n, p=[c[2] for c in CATEGORIES])
    prod = [CATEGORIES[i][3][r.integers(0, len(CATEGORIES[i][3]))] for i in cat_i]
    qty = np.where(r.random(n) < 0.85, 1, r.integers(2, 4, n))
    disc = _pick(r, ['', '', '', 'WELCOME10', 'SAVE20', 'FREESHIP'], n)
    prime = r.random(n) < 0.62
    x = (_rate(np.array([CATEGORIES[i][1] for i in cat_i])) + 0.35 * (qty > 1) + 0.3 * (disc == 'SAVE20')
         + 1.6 * serial_returner[who] - 0.2 * prime
         + np.where(np.array([c[0] for c in prod]) == 'Wrap Dress', 0.5, 0))         # a sizing problem with one product
    returned = np.where(r.random(n) < _logit(x), 'Yes', 'No')
    returned = np.where(np.array([d > date(2025, 10, 1) for d in when]), '', returned)  # return window still open
    reasons = ['Wrong size', 'Changed mind', 'Damaged in transit', 'Not as described', 'Arrived late', 'Defective']
    reason = np.where(returned == 'Yes', _pick(r, reasons, n, [0.38, 0.2, 0.1, 0.14, 0.06, 0.12]), '')
    st = [cstate[w] for w in who]
    frame = pd.DataFrame({
        'Order ID': [f'{r.integers(111, 115)}-{r.integers(10**6, 10**7)}-{r.integers(10**6, 10**7)}' for _ in range(n)],
        'Order Date': [_date_text(r, d, us=0.6, iso=0.35) for d in when],
        'Customer': [f'{cf[w]} {cl[w]}' if k > 0.1 else f'{cl[w].upper()}, {cf[w]}' for w, k in zip(who, r.random(n))],
        'Email': [cemail[w].upper() if k < 0.05 else cemail[w] for w, k in zip(who, r.random(n))],
        'Phone': [_phone(r, s[0]) for s in st],
        'Ship State': [s[0] if k < 0.7 else s[1] if k < 0.92 else s[1].upper() for s, k in zip(st, r.random(n))],
        'Ship ZIP': [_zip(r, s[0]) for s in st],
        'Category': [CATEGORIES[i][0] if k < 0.9 else CATEGORIES[i][0].lower() if k < 0.96 else CATEGORIES[i][0].upper() for i, k in zip(cat_i, r.random(n))],
        'Product': [p[0] for p in prod],
        'Qty': qty.astype(str),
        'Unit Price': [_money_text(r, p[1]) for p in prod],
        'Promo Code': disc,
        'Prime Member': [('Yes' if p else 'No') if k < 0.7 else ('Y' if p else 'N') if k < 0.9 else ('TRUE' if p else 'FALSE') for p, k in zip(prime, r.random(n))],
        'Returned': returned,
        'Return Reason': reason,
    })
    frame = _mess(frame, r, placeholders=['Promo Code'], swap=('Email', 'Phone'))
    lookup = pd.DataFrame({'Email': cemail, 'Customer Since': [_date_text(r, date(2019, 1, 1) + timedelta(int(d)), us=0, iso=1) for d in r.integers(0, 2200, customers)],
                           'Loyalty Tier': tier})
    return {'Online store orders.csv': frame, 'Customers.csv': lookup}


# -------------------------------------------------------------------------------------------------- claims
CPT = [('99213', 'Office visit, low complexity', 145), ('99214', 'Office visit, moderate', 215), ('99285', 'ER visit, high severity', 1450),
       ('71046', 'Chest X-ray, 2 views', 210), ('93000', 'ECG with interpretation', 95), ('80053', 'Metabolic panel', 75),
       ('70553', 'MRI brain with and without contrast', 3200), ('97110', 'Physical therapy exercises', 120), ('29881', 'Knee arthroscopy', 9800)]
PAYERS = [('Medicare', 0.035), ('Humana Medicare Advantage', 0.10), ('UnitedHealthcare', 0.12), ('Aetna', 0.11), ('Cigna', 0.12),
          ('Blue Cross Blue Shield', 0.10), ('Texas Medicaid', 0.13)]
CARC = [('CO-16', 'Missing or incomplete information'), ('CO-50', 'Not medically necessary'), ('CO-197', 'No prior authorization'),
        ('CO-29', 'Filed after the time limit'), ('CO-4', 'Procedure and modifier do not match'), ('CO-109', 'Billed to the wrong payer')]


def claims(n=9000):
    r = _rng('claims')
    start = date(2024, 4, 1)
    svc = [start + timedelta(int(d)) for d in r.integers(0, 580, n)]               # Apr 2024 - Oct 2025
    p_i = r.choice(len(PAYERS), n, p=[0.3, 0.14, 0.15, 0.11, 0.08, 0.12, 0.10])
    c_i = r.choice(len(CPT), n, p=[0.22, 0.18, 0.08, 0.1, 0.1, 0.14, 0.05, 0.1, 0.03])
    needs_auth = np.isin(np.array([CPT[i][0] for i in c_i]), ['70553', '29881', '97110'])
    has_auth = np.where(needs_auth, r.random(n) < 0.8, True)
    in_net = r.random(n) < 0.92
    q = np.array([(d.year - 2024) * 4 + (d.month - 1) // 3 for d in svc])
    x = (_rate(np.array([PAYERS[i][1] for i in p_i])) + 1.9 * (~has_auth) + 1.1 * (~in_net)
         + 0.5 * (np.array([CPT[i][2] for i in c_i]) > 1000)
         + np.where(np.array([PAYERS[i][0] for i in p_i]) == 'UnitedHealthcare', 0.12 * q, 0))   # one payer tightening each quarter
    denied = r.random(n) < _logit(x)
    pending = np.array([d > date(2025, 9, 15) for d in svc]) & (r.random(n) < 0.85)            # still being processed
    reason_i = np.where(~has_auth, 2, r.choice(len(CARC), n, p=[0.35, 0.25, 0.08, 0.12, 0.12, 0.08]))
    billed = np.array([CPT[i][2] for i in c_i]) * r.normal(1, 0.08, n).clip(0.8)
    frame = pd.DataFrame({
        'Claim No.': [f'CLM-{25000000 + i * 13}' for i in range(n)],
        'Date of Service': [_date_text(r, d, us=0.5, iso=0.5) for d in svc],
        'Payer': [PAYERS[i][0] if k < 0.88 else PAYERS[i][0].upper() for i, k in zip(p_i, r.random(n))],
        'CPT': [CPT[i][0] for i in c_i],
        'Procedure': [CPT[i][1] for i in c_i],
        'Dx Code': _pick(r, ['M54.50', 'E11.9', 'I10', 'J06.9', 'R07.9', 'M17.11', 'Z00.00', 'G43.909'], n),
        'Billed Amt': [_money_text(r, b) for b in billed],
        'Prior Auth on File': [('Y' if a else 'N') for a in has_auth],
        'In Network': [('Yes' if a else 'No') if k < 0.8 else ('yes' if a else 'no') for a, k in zip(in_net, r.random(n))],
        'Denied': np.where(pending, '', np.where(denied, 'Yes', 'No')),
        'Denial Reason (CARC)': np.where(denied & ~pending, [CARC[i][0] for i in reason_i], ''),
    })
    frame = _mess(frame, r, placeholders=['Prior Auth on File'])
    carc = pd.DataFrame({'CARC': [c[0] for c in CARC], 'What it means': [c[1] for c in CARC]})
    return {'Medical claims.csv': frame, 'Denial reason codes.csv': carc}


# ---------------------------------------------------------------------------------------------------- loans
GRADES = [('A', 0.03, 7.5), ('B', 0.065, 11.0), ('C', 0.11, 14.5), ('D', 0.16, 18.5), ('E', 0.21, 22.0), ('F', 0.26, 25.5), ('G', 0.30, 28.5)]
PURPOSES = ['debt_consolidation', 'credit_card', 'home_improvement', 'major_purchase', 'medical', 'small_business', 'car', 'moving']


def loans(n=7000):
    r = _rng('loans')
    g_i = r.choice(len(GRADES), n, p=[0.18, 0.29, 0.27, 0.15, 0.07, 0.03, 0.01])
    issue = [date(2021, 1, 1) + timedelta(int(d)) for d in r.integers(0, 1730, n)]   # 2021 - Sep 2025
    income = np.round(np.exp(r.normal(11.1, 0.5, n)), -2)
    amount = np.round(np.clip(r.gamma(2.5, 6000, n), 1000, 40000), -2)
    term = np.where(r.random(n) < 0.72, 36, 60)
    dti = np.clip(r.normal(18, 8, n), 0, 45)
    purpose = _pick(r, PURPOSES, n, [0.55, 0.2, 0.07, 0.05, 0.03, 0.03, 0.04, 0.03])
    home = _pick(r, ['MORTGAGE', 'RENT', 'OWN'], n, [0.47, 0.42, 0.11])
    x = (_rate(np.array([GRADES[i][1] for i in g_i])) + 0.4 * (term == 60) + 0.025 * (dti - 18)
         + 0.5 * (purpose == 'small_business') - 0.25 * (np.log(income) - 11.1) + 0.15 * (home == 'RENT'))
    default = r.random(n) < _logit(x)
    age_m = np.array([(2025 - d.year) * 12 + (10 - d.month) for d in issue])
    status = np.where(default & (age_m > 8), 'Charged Off', np.where(age_m >= term, 'Fully Paid', 'Current'))
    status = np.where((status == 'Current') & (age_m > 10) & (r.random(n) < 0.62), 'Fully Paid', status)   # many pay off early
    rate = np.array([GRADES[i][2] for i in g_i]) + r.normal(0, 1.2, n)
    st = [STATES[i] for i in r.choice(len(STATES), n)]
    frame = pd.DataFrame({
        'loan_id': [f'{68000000 + i * 211}' for i in range(n)],
        'Issue Month': [d.strftime('%b-%Y') if k < 0.8 else d.strftime('%Y-%m') for d, k in zip(issue, r.random(n))],
        'Grade': [GRADES[i][0] for i in g_i],
        'Sub Grade': [f'{GRADES[i][0]}{r.integers(1, 6)}' for i in g_i],
        'Loan Amount': [f'${a:,.0f}' if k < 0.5 else f'{a:.0f}' for a, k in zip(amount, r.random(n))],
        'Term': [f' {t} months' if k < 0.9 else f'{t} mo' for t, k in zip(term, r.random(n))],
        'Int. Rate': [f'{v:.2f}%' if k < 0.85 else f'{v:.2f} %' for v, k in zip(rate, r.random(n))],
        'Annual Income': [f'${v:,.0f}' if k < 0.6 else f'{v:.0f}' for v, k in zip(income, r.random(n))],
        'DTI': np.round(dti, 2).astype(str),
        'Home Ownership': [h if k < 0.85 else h.title() for h, k in zip(home, r.random(n))],
        'Purpose': purpose,
        'Emp Length': _pick(r, ['< 1 year', '1 year', '2 years', '3 years', '5 years', '10+ years', 'n/a'], n, [0.08, 0.07, 0.09, 0.08, 0.1, 0.33, 0.25]),
        'State': [s[0] for s in st],
        'Loan Status': status,
        'Defaulted': np.where(status == 'Current', '', np.where(status == 'Charged Off', 'Yes', 'No')),
    })
    return {'Consumer loans.csv': _mess(frame, r, placeholders=['Emp Length'])}


# -------------------------------------------------------------------------------------------------------- hr
DEPTS = [('Sales', 0.052, 62000), ('Customer Support', 0.058, 44000), ('Engineering', 0.028, 118000), ('Operations', 0.038, 58000),
         ('Finance', 0.024, 82000), ('Marketing', 0.035, 74000), ('Warehouse', 0.068, 39000)]


def hr(staff=1400):
    r = _rng('hr')
    quarters = [f'{y} Q{q}' for y in (2024, 2025) for q in (1, 2, 3, 4)][:7]       # 2024 Q1 - 2025 Q3
    d_i = r.choice(len(DEPTS), staff, p=[0.18, 0.16, 0.18, 0.15, 0.08, 0.08, 0.17])
    level = _pick(r, ['Associate', 'Senior', 'Lead', 'Manager', 'Director'], staff, [0.45, 0.28, 0.13, 0.1, 0.04])
    salary = np.array([DEPTS[i][2] for i in d_i]) * np.array([{'Associate': 1, 'Senior': 1.25, 'Lead': 1.45, 'Manager': 1.65, 'Director': 2.2}[l] for l in level]) * r.normal(1, 0.1, staff)
    commute = np.round(np.clip(r.gamma(2, 7, staff), 1, 70))
    overtime = r.random(staff) < 0.28
    hired = [date(2015, 1, 1) + timedelta(int(d)) for d in r.integers(0, 3300, staff)]
    names, f, l = _names(r, staff)
    rows, gone = [], np.zeros(staff, bool)
    for qi, q in enumerate(quarters):
        rating = _pick(r, ['1 - Below', '2 - Meets', '3 - Exceeds', '4 - Outstanding'], staff, [0.08, 0.55, 0.3, 0.07])
        x = (_rate(np.array([DEPTS[i][1] for i in d_i])) + 0.7 * overtime + 0.02 * (commute - 14) - 0.6 * (level == 'Director')
             + 0.9 * (rating == '1 - Below') - 0.3 * (rating == '4 - Outstanding')
             + np.where(np.array([DEPTS[i][0] for i in d_i]) == 'Customer Support', 0.15 * qi, 0))   # support attrition climbing
        left = (r.random(staff) < _logit(x)) & ~gone
        for i in np.where(~gone)[0]:
            rows.append({'Employee ID': f'E{10457 + i:05d}', 'Name': names[i], 'Work Email': _email(r, f[i], l[i], 'northwind.example'),
                         'Snapshot Quarter': q if r.random() > 0.05 else q.replace(' ', '-'), 'Department': DEPTS[d_i[i]][0],
                         'Job Level': level[i], 'Hire Date': _date_text(r, hired[i], us=0.5, iso=0.5),
                         'Base Salary': _money_text(r, round(salary[i], -2)), 'Overtime': 'Yes' if overtime[i] else 'No',
                         'Commute (miles)': str(int(commute[i])), 'Performance Rating': rating[i],
                         'Left Company': '' if qi == len(quarters) - 1 else ('Yes' if left[i] else 'No')})
        gone |= left
    return {'Employee snapshots.csv': _mess(pd.DataFrame(rows), r, placeholders=['Performance Rating'])}


# ------------------------------------------------------------------------------------------------------ saas
PLANS = [('Starter', 0.036, 49, 3), ('Growth', 0.018, 299, 15), ('Enterprise', 0.005, 2400, 120)]


def saas(accounts=900):
    r = _rng('saas')
    months = [f'{y}-{m:02d}' for y in (2024, 2025) for m in range(1, 13)][:21]     # Jan 2024 - Sep 2025
    p_i = r.choice(3, accounts, p=[0.6, 0.3, 0.1])
    region = _pick(r, ['North America', 'EMEA', 'APAC', 'LATAM'], accounts, [0.5, 0.28, 0.14, 0.08])
    start = r.integers(0, 18, accounts)
    health = r.normal(0, 1, accounts)
    words = ['Acme', 'Blue', 'Summit', 'Pioneer', 'Bright', 'Harbor', 'Atlas', 'Cedar', 'Nova', 'Vertex', 'Maple', 'Orbit']
    kinds = ['Labs', 'Logistics', 'Dental', 'Realty', 'Foods', 'Analytics', 'Consulting', 'Health', 'Media', 'Builders']
    company = [f'{words[i % 12]} {kinds[(i * 7) % 10]}' + (' Inc.' if i % 3 == 0 else ' LLC' if i % 3 == 1 else '') for i in range(accounts)]
    rows, gone = [], np.zeros(accounts, bool)
    for mi, m in enumerate(months):
        active = (start <= mi) & ~gone
        seats = np.maximum(1, np.round(np.array([PLANS[i][3] for i in p_i]) * np.exp(0.3 * health) * r.normal(1, 0.08, accounts)))
        logins = np.maximum(0, np.round(seats * 9 * np.exp(0.5 * health) * r.normal(1, 0.25, accounts)))
        tickets = r.poisson(np.where(health < -1, 3, 0.8))
        x = (_rate(np.array([PLANS[i][1] for i in p_i])) - 0.7 * health + 0.15 * tickets
             + np.where((region == 'EMEA') & (mi >= 12), 0.6, 0))                        # a price rise in Europe this year
        churn = (r.random(accounts) < _logit(x)) & active
        for i in np.where(active)[0]:
            mrr = PLANS[p_i[i]][2] * (seats[i] if p_i[i] < 2 else 1) * (1 if p_i[i] < 2 else seats[i] / 120)
            rows.append({'Account ID': f'ACC-{4100 + i}', 'Company': company[i], 'Month': m, 'Plan': PLANS[p_i[i]][0],
                         'Region': region[i], 'Seats': str(int(seats[i])), 'MRR': f'${mrr:,.2f}' if r.random() < 0.7 else f'{mrr:.2f}',
                         'Logins (30d)': str(int(logins[i])), 'Support Tickets': str(int(tickets[i])),
                         'NPS': str(int(np.clip(round(30 + 25 * health[i] + r.normal(0, 15)), -100, 100))) if r.random() < 0.6 else '',
                         'Churned': '' if mi == len(months) - 1 else ('Yes' if churn[i] else 'No')})
        gone |= churn
    return {'Subscription accounts by month.csv': _mess(pd.DataFrame(rows), r, placeholders=['NPS'], dupes=4)}


# -------------------------------------------------------------------------------------------------- shipping
HUBS = [('MEM', 'Memphis'), ('SDF', 'Louisville'), ('IND', 'Indianapolis'), ('DFW', 'Dallas'), ('ONT', 'Ontario CA'), ('EWR', 'Newark')]
CARRIERS = [('UPS', 0.92), ('FedEx', 0.91), ('USPS', 0.87), ('DHL eCommerce', 0.84), ('OnTrac', 0.86)]


def shipping(n=10000):
    r = _rng('shipping')
    shipped = [date(2025, 1, 1) + timedelta(int(d)) for d in r.integers(0, 300, n)]   # Jan - Oct 2025
    c_i = r.choice(len(CARRIERS), n, p=[0.3, 0.25, 0.3, 0.08, 0.07])
    service = _pick(r, ['Ground', '2nd Day', 'Next Day', 'Economy'], n, [0.55, 0.18, 0.1, 0.17])
    hub = _pick(r, [h[0] for h in HUBS], n)
    weight = np.round(np.clip(r.gamma(1.6, 4, n), 0.2, 70), 1)
    dest = [STATES[i] for i in r.choice(len(STATES), n)]
    holiday = np.array([d.month == 10 and d.day > 20 for d in shipped])
    x = (_rate(np.array([CARRIERS[i][1] for i in c_i])) - 0.4 * (service == 'Next Day') + 0.3 * (service == 'Economy')
         - 0.03 * (weight - 6) - 0.6 * holiday
         - np.where((hub == 'DFW') & np.array([d.month >= 7 for d in shipped]), 0.7, 0))      # a hub with a new bottleneck
    on_time = r.random(n) < _logit(x)
    in_transit = np.array([d > date(2025, 10, 24) for d in shipped])
    frame = pd.DataFrame({
        'Tracking Number': [('1Z' + ''.join(r.choice(list('0123456789ABCDEFGHJKLMNPRSTUVWXYZ'), 16)) if CARRIERS[i][0] == 'UPS'
                             else str(r.integers(10**11, 10**12)) if CARRIERS[i][0] == 'FedEx'
                             else '9400' + str(r.integers(10**17, 10**18))) for i in c_i],
        'Ship Date': [_date_text(r, d, us=0.4, iso=0.6) for d in shipped],
        'Carrier': [CARRIERS[i][0] if k < 0.9 else CARRIERS[i][0].upper() for i, k in zip(c_i, r.random(n))],
        'Service': service,
        'Origin Hub': hub,
        'Dest State': [d[0] if k < 0.8 else d[1] for d, k in zip(dest, r.random(n))],
        'Dest ZIP': [_zip(r, d[0]) for d in dest],
        'Weight (lb)': weight.astype(str),
        'Shipping Cost': [_money_text(r, 6 + w * 0.9 * {'Ground': 1, '2nd Day': 2.2, 'Next Day': 3.5, 'Economy': 0.8}[s]) for w, s in zip(weight, service)],
        'Delivered On Time': np.where(in_transit, '', np.where(on_time, 'Y', 'N')),
    })
    hubs = pd.DataFrame({'Origin Hub': [h[0] for h in HUBS], 'Hub City': [h[1] for h in HUBS]})
    return {'Shipments.csv': _mess(frame, r, placeholders=['Service']), 'Hubs.csv': hubs}


BUILDERS = {'hospital': hospital, 'retail': retail, 'claims': claims, 'loans': loans, 'hr': hr, 'saas': saas, 'shipping': shipping}


def write(kind, folder):
    """Write one industry's files (once per VERSION) and return their paths, main table first."""
    if kind not in BUILDERS:
        raise ValueError(f'Unknown sample: {kind}')
    folder = Path(folder) / INDUSTRIES[kind][0]
    marker = folder / '.version'
    tables = None
    if not (marker.is_file() and marker.read_text().strip() == VERSION):
        folder.mkdir(parents=True, exist_ok=True)
        tables = BUILDERS[kind]()
        for name, frame in tables.items():
            frame.to_csv(folder / name, index=False)
        marker.write_text(VERSION)
    names = list(tables) if tables else None
    files = [folder / n for n in names] if names else sorted(p for p in folder.glob('*.csv'))
    if not names:  # keep the main table first
        main = {'hospital': 'Hospital discharges.csv', 'retail': 'Online store orders.csv', 'claims': 'Medical claims.csv',
                'loans': 'Consumer loans.csv', 'hr': 'Employee snapshots.csv', 'saas': 'Subscription accounts by month.csv',
                'shipping': 'Shipments.csv'}[kind]
        files.sort(key=lambda p: p.name != main)
    return [str(p) for p in files]
