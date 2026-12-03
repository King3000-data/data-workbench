"""Made-up student data for trying every part of Data Workbench (no real people).

``write(folder)`` creates:
  Enrollment/            one file per term, ready for "Combine a folder" (headings vary slightly on purpose)
  Advisors.xlsx          a second table to Connect, Lookup or JOIN in SQL
The data is deliberately messy (capitals, extra spaces, IDs without the L, phones in many formats,
"Last, First" names) so Clean up has work to do, and Retained depends on GPA, credits and holds so
Predict has something real to find. The latest term has no Retained value yet: that's what you score.
"""
from pathlib import Path
import numpy as np
import pandas as pd

TERMS = ['Fall 2023', 'Spring 2024', 'Fall 2024', 'Spring 2025', 'Fall 2025']
FIRST = ['Jane', 'Joe', 'Maria', 'DeShawn', 'Aisha', 'Liam', 'Sofia', 'Ethan', 'Priya', 'Mateo', 'Grace', 'Noah', 'Chloe',
         'Jamal', 'Emily', 'Diego', 'Hannah', 'Kevin', 'Olivia', 'Marcus', 'Leah', 'Andre', 'Mia', 'Tyler', 'Zoe', 'Caleb',
         'Ava', 'Isaiah', 'Lily', 'Brandon', 'Nora', 'Luis', 'Ella', 'Xavier', 'Ruby', 'Omar', 'Paige', 'Victor', 'Iris', 'Dante']
LAST = ['Smith', 'King', "O'Neil", 'McDonald', 'Nguyen', 'Garcia', 'Johnson', 'Brown', 'Patel', 'Williams', 'Davis',
        'Martinez', 'Lopez', 'Wilson', 'Anderson', 'Thomas', 'Moore', 'Jackson', 'White', 'Harris', 'Clark', 'Lewis',
        'Robinson', 'Walker', 'Young', 'Allen', 'Hernandez', 'MacArthur', 'Scott', 'Green', 'Baker', 'Adams', 'Nelson',
        'Hill', 'Ramirez', 'Campbell', 'Mitchell', 'Roberts', 'Carter', 'Phillips']
MAJORS = ['Nursing', 'Biology', 'Business', 'Computer Science', 'Psychology', 'Engineering', 'Education', 'Criminal Justice', 'Undeclared']
ADVISORS = ['Dr. Alvarez', 'Dr. Brooks', 'Dr. Chen', 'Dr. Dawson', 'Ms. Ellis', 'Mr. Foster']


def students(n=900, seed=7):
    rng = np.random.default_rng(seed)
    first = rng.choice(FIRST, n)
    last = rng.choice(LAST, n)
    level = rng.choice(['UG', 'GR'], n, p=[.82, .18])
    return pd.DataFrame({
        'id': [f'{10000000 + i * 37:08d}' for i in range(n)],
        'first': first, 'last': last, 'level': level,
        'major': rng.choice(MAJORS, n, p=[.16, .12, .15, .12, .11, .1, .09, .07, .08]),
        'ability': rng.normal(0, 1, n),
        'start': rng.integers(0, 3, n),  # which term they started
        'area': rng.choice(['409', '713', '281', '832', '337'], n),
        'line': rng.integers(1000, 9999, n),
        'advisor': rng.choice(ADVISORS, n),
    })


def _messy_id(i, rng):
    style = rng.random()
    return f'L{i}' if style < .7 else f'l{i}' if style < .8 else i if style < .9 else f' L{i} ' if style < .99 else f'L-{i[:4]}-{i[4:]}'


def _messy_name(f, l, rng):
    style = rng.random()
    if style < .55:
        return f'{f} {l}'
    if style < .7:
        return f'{f} {l}'.upper()
    if style < .82:
        return f'{l}, {f}'
    if style < .92:
        return f'  {f.lower()}  {l.lower()}'
    return f'{f}  {l} '


def _messy_phone(a, n, rng):
    d = f'{a}555{n:04d}'
    style = rng.random()
    return [d, f'({a}) 555-{n:04d}', f'{a}.555.{n:04d}', f'{a}-555-{n:04d}', f'+1 {a} 555 {n:04d}', ''][min(int(style * 6), 5)]


def term_rows(people, k, rng, last_gpa=None):
    """Everyone enrolled in term k (people start at different terms and some leave)."""
    last_gpa = {} if last_gpa is None else last_gpa
    rows = []
    for _, p in people.iterrows():
        if p.start > k:
            continue
        gpa = float(np.clip(2.85 + 0.5 * p.ability + rng.normal(0, .35) + .05 * (k - p.start), 0, 4))
        credits = int(np.clip(round(12 + 2.5 * p.ability + rng.normal(0, 2.5)), 3, 18)) if p.level == 'UG' else int(rng.choice([6, 9, 12]))
        hold = rng.random() < (.22 if p.ability < -.6 else .08)
        z = 1.7 + 1.5 * (gpa - 2.85) + .12 * (credits - 12) - 1.2 * hold + (.3 if p.level == 'GR' else 0)
        if p.id in last_gpa:  # a GPA drop since last term is a warning sign on its own (history matters)
            z -= 2.2 * max(0.0, last_gpa[p.id] - gpa - 0.1)
        if rng.random() < 0.18:  # some terms bring a real slump
            gpa = max(0.0, gpa - rng.uniform(0.4, 1.0))
            z -= 2.2 * 0.5
        last_gpa[p.id] = gpa
        if p.major == 'Computer Science':  # a population that gets worse term after term (for the briefing to find)
            z -= 0.6 * k
        retained = rng.random() < 1 / (1 + np.exp(-z))
        email = f'{p["first"][0]}{p["last"].replace(chr(39), "")}{p.id[-3:]}@example.edu'
        style = rng.random()
        email = email.upper() if style < .12 else f' {email.lower()} ' if style < .25 else email.lower()
        rows.append({'Student ID': _messy_id(p.id, rng), 'Name': _messy_name(p['first'], p['last'], rng), 'Email': email,
                     'Phone': _messy_phone(p.area, p.line, rng), 'Term': TERMS[k], 'Level': p.level, 'Major': p.major,
                     'Credits': str(credits), 'GPA': f'{gpa:.2f}', 'Hold': 'Yes' if hold else 'No',
                     'Retained': '' if k == len(TERMS) - 1 else ('Yes' if retained else 'No'), '_left': not retained, '_id': p.id})
    return rows


def build(seed=7):
    last_gpa = {}
    rng = np.random.default_rng(seed)
    people = students(seed=seed)
    gone = set()
    terms = {}
    for k in range(len(TERMS)):
        rows = term_rows(people[~people.id.isin(gone)], k, rng, last_gpa)
        gone.update(r['_id'] for r in rows if r['_left'])
        frame = pd.DataFrame(rows).drop(columns=['_left', '_id'])
        terms[TERMS[k]] = frame
    advisors = pd.DataFrame({'Student ID': ['L' + i for i in people.id], 'Advisor': people.advisor,
                             'Advisor Email': [a.split()[-1].lower() + '@example.edu' for a in people.advisor],
                             'First Gen': rng.choice(['Yes', 'No'], len(people), p=[.35, .65])})
    return terms, advisors


VERSION = '4'  # bump when the generated data changes, so older sample files are replaced


def write(folder):
    """Create the sample files once per VERSION (otherwise existing files are left as they are). Returns their paths."""
    folder = Path(folder)
    enroll = folder / 'Enrollment'
    enroll.mkdir(parents=True, exist_ok=True)
    adv_path = folder / 'Advisors.xlsx'
    marker = folder / 'sample-version.txt'
    try:
        current = marker.read_text(encoding='utf-8').strip()
    except OSError:
        current = ''
    if current != VERSION:  # only our own generated files are ever replaced
        for old in list(enroll.glob('*_enrollment.csv')) + [adv_path]:
            if old.exists():
                old.unlink()
    terms, advisors = build()
    paths = []
    for k, (term, frame) in enumerate(terms.items()):
        path = enroll / f'{term.replace(" ", "_")}_enrollment.csv'
        if k == 1:  # one term exported with slightly different headings, as real exports often are
            frame = frame.rename(columns={'Student ID': 'StudentID', 'Email': 'E-mail'})
        if not path.exists():
            frame.to_csv(path, index=False, encoding='utf-8-sig')
        paths.append(path)
    if not adv_path.exists():
        advisors.to_excel(adv_path, index=False, sheet_name='Advisors')
    marker.write_text(VERSION, encoding='utf-8')
    return {'folder': str(folder), 'enrollment': str(enroll), 'advisors': str(adv_path), 'files': [str(p) for p in paths]}
