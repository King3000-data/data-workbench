"""SQL over open tables (DuckDB): read-only and sandboxed, sensible types, results open as refreshable tables."""
import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

TMP = tempfile.mkdtemp(prefix='dw_sql_test_')
os.environ['APPDATA'] = TMP

from workbench.core import sql, rules  # noqa: E402
from workbench.studio import server  # noqa: E402

HAVE = sql.available()
needs_duckdb = unittest.skipUnless(HAVE, 'DuckDB is not installed')


def roster():
    return pd.DataFrame({
        'Student ID': ['00123', '00456', '00789', '01011', ''],
        'Name': ['Ann Lee', 'Bo Diaz', 'Cy Park', 'Di Moss', 'Ed Fox'],
        'GPA': ['3.5', '2.0', '', '4', '2.75'],
        'Term': ['Fall 2024', 'Fall 2024', 'Spring 2025', 'Spring 2025', 'Fall 2024'],
        'Credits': ['1,200', '3', '4', '5', ''],
        'Phone': ['4095551234', '4095551235', '', '', ''],
        'Zip': ['07001', '77001', '', '', ''],
    })


def advisors():
    return pd.DataFrame({'Student ID': ['00123', '00789', '09999'], 'Advisor': ['Dr. A', 'Dr. B', 'Dr. C']})


@needs_duckdb
class EngineTests(unittest.TestCase):
    def query(self, typed=True):
        return sql.Query([('Fall Roster', roster()), ('advisors', advisors())], this='Fall Roster', typed=typed)

    def test_names_for_tables(self):
        self.assertEqual(sql.names(['Fall Roster', 'fall-roster', '2024 data', 'select']),
                         {'Fall Roster': 'fall_roster', 'fall-roster': 'fall_roster_2', '2024 data': 't_2024_data', 'select': 't_select'})
        self.assertEqual(sql.quote('GPA'), 'GPA')
        self.assertEqual(sql.quote('Student ID'), '"Student ID"')
        self.assertEqual(sql.quote('order'), '"order"')

    def test_number_columns_keep_ids_phones_and_zeros_as_text(self):
        self.assertEqual(sql.number_columns(roster()), ['GPA'])  # Credits has a comma; ID, Phone, Zip are text
        with self.query() as q:
            cols = {c['name']: c['type'] for c in q.tables[0]['columns']}
        self.assertEqual(cols['GPA'], 'number')
        self.assertEqual(cols['Student ID'], 'text')

    def test_this_simple_name_and_quoted_label_reach_the_same_table(self):
        with self.query() as q:
            for name in ('this', 'fall_roster', '"Fall Roster"'):
                self.assertEqual(q.preview(f'SELECT COUNT(*) AS n FROM {name}')['rows'], [['5']])

    def test_aggregates_blanks_and_num(self):
        with self.query() as q:
            r = q.preview('SELECT Term, AVG(GPA) AS g, COUNT(GPA) AS n, SUM(num(Credits)) AS c FROM this GROUP BY Term ORDER BY Term')
        self.assertEqual(r['rows'], [['Fall 2024', '2.75', '3', '1203'], ['Spring 2025', '4', '1', '9']])
        self.assertEqual(r['numeric'], ['g', 'n', 'c'])

    def test_term_sort_matches_analyze_order(self):
        from workbench.core import analyze
        terms = ['Fall 2024', 'Spring 2024', 'Summer 2024', 'Winter 2025', 'fall 2023', 'SP 2025', 'Spring 2025', 'Fall 2025']
        frame = pd.DataFrame({'Term': terms})
        with sql.Query([('t', frame)], this='t') as q:
            got = [r[0] for r in q.preview('SELECT Term FROM this ORDER BY term_sort(Term), Term')['rows']]
        self.assertEqual(got[:4], ['fall 2023', 'Spring 2024', 'Summer 2024', 'Fall 2024'])
        self.assertEqual(got[-1], 'Fall 2025')
        self.assertEqual([analyze.term_key(t) for t in got], sorted(analyze.term_key(t) for t in got))  # same order as Analyze
        codes = pd.DataFrame({'Code': ['202530', '202410', '202510', '']})
        with sql.Query([('c', codes)], this='c') as q:
            self.assertEqual([r[0] for r in q.preview('SELECT Code FROM this ORDER BY term_sort(Code) NULLS LAST')['rows']], ['202410', '202510', '202530', ''])

    def test_untyped_mode_is_all_text(self):
        with self.query(typed=False) as q:
            self.assertEqual(q.preview("SELECT typeof(GPA) AS t FROM this LIMIT 1")['rows'], [['VARCHAR']])
            self.assertEqual(q.preview('SELECT ROUND(AVG(num(GPA)), 4) AS g FROM this')['rows'], [['3.0625']])

    def test_joins_keep_leading_zeros(self):
        with self.query() as q:
            r = q.preview('SELECT a."Student ID", b.Advisor FROM this a JOIN advisors b USING ("Student ID") ORDER BY 1')
            self.assertEqual(r['rows'], [['00123', 'Dr. A'], ['00789', 'Dr. B']])
            missing = q.preview('SELECT "Student ID" FROM advisors ANTI JOIN this USING ("Student ID")')
            self.assertEqual(missing['rows'], [['09999']])

    def test_other_query_forms_work(self):
        with self.query() as q:
            self.assertIn('Fall 2024', q.preview('PIVOT this ON Term USING COUNT(*) GROUP BY Name')['columns'])
            self.assertEqual(q.preview('SUMMARIZE this')['total'], 7)
            self.assertEqual(q.preview('WITH x AS (SELECT * FROM this WHERE GPA > 3) SELECT COUNT(*) FROM x;')['rows'], [['2']])
            self.assertEqual(q.preview('FROM advisors')['total'], 3)

    def test_only_reads_and_never_touches_files(self):
        target = Path(TMP) / 'leak.csv'
        secret = Path(TMP) / 'secret.csv'
        secret.write_text('a\n1\n')
        bad = ['DROP TABLE advisors', 'DELETE FROM advisors', 'CREATE TABLE z AS SELECT 1', f"COPY advisors TO '{target}'",
               'SELECT 1; SELECT 2', f"SELECT * FROM read_csv('{secret}')", f"SELECT * FROM '{secret}'",
               "INSTALL httpfs", f"ATTACH '{Path(TMP) / 'x.db'}'", 'SET enable_external_access = true',
               "SELECT * FROM read_csv('https://example.com/x.csv')", 'UPDATE advisors SET Advisor = 1', '']
        with self.query() as q:
            for statement in bad:
                with self.subTest(statement=statement), self.assertRaises(sql.SqlError):
                    q.preview(statement)
            self.assertEqual(q.preview('SELECT COUNT(*) FROM advisors')['rows'], [['3']])
        self.assertFalse(target.exists())

    def test_source_frames_are_not_changed(self):
        frame = roster()
        before = frame.copy()
        with sql.Query([('r', frame)], this='r') as q:
            q.frame('SELECT * FROM this')
        pd.testing.assert_frame_equal(frame, before)

    def test_friendly_errors(self):
        with self.query() as q:
            with self.assertRaises(sql.SqlError) as e:
                q.preview('SELECT * FROM nope')
            self.assertIn('click a table', str(e.exception))
            self.assertNotIn('pg_', str(e.exception))
            with self.assertRaises(sql.SqlError) as e:
                q.preview("SELECT * FROM this WHERE GPA = 'abc'")
            self.assertIn('Numbers as numbers', str(e.exception))

    def test_preview_limits_rows_but_counts_all(self):
        big = pd.DataFrame({'n': [str(i) for i in range(1000)]})
        with sql.Query([('big', big)], this='big') as q:
            r = q.preview('SELECT * FROM this')
        self.assertEqual((len(r['rows']), r['total']), (sql.PREVIEW_ROWS, 1000))

    def test_frame_is_studio_text_with_number_flags(self):
        with self.query() as q:
            out = q.frame("SELECT Name, GPA, GPA > 3 AS honors, DATE '2025-01-31' AS d, [1, 2] AS l, NULL AS z FROM this ORDER BY Name")
        self.assertTrue(all(out[c].map(type).eq(str).all() for c in out))
        self.assertEqual(out.iloc[0].tolist(), ['Ann Lee', '3.5', 'TRUE', '2025-01-31', '1, 2', ''])
        self.assertEqual(out.iloc[2]['GPA'], '')
        self.assertEqual(out.attrs['workbench_numeric_columns'], ['GPA'])

    def test_cell_formatting(self):
        self.assertEqual([sql.cell(v) for v in (None, float('nan'), 3.0, 2.1666666666666665, 12345678901.0, True, np.int64(7))],
                         ['', '', '3', '2.1666666667', '12345678901', 'TRUE', '7'])

    def test_slow_query_is_stopped(self):
        big = pd.DataFrame({'n': [str(i) for i in range(20000)]})
        with mock.patch.object(sql, 'TIMEOUT', 0.5), sql.Query([('big', big)], this='big') as q:
            start = time.time()
            with self.assertRaises(sql.SqlError) as e:
                q.preview('SELECT COUNT(*) FROM this a, this b, this c WHERE a.n || b.n = c.n')
            self.assertIn('stopped', str(e.exception))
            self.assertLess(time.time() - start, 10)

    def test_examples_use_real_names(self):
        with self.query() as q:
            ex = {e['title']: e['sql'] for e in sql.examples(q.tables, 'Fall Roster')}
        self.assertIn('AVG(GPA)', ex['Average by group'])
        self.assertIn('ORDER BY term_sort(Term)', ex['Average by group'])
        self.assertIn('GROUP BY Term', ex['Count by a column'])
        self.assertIn('advisors', ex['Join another table'])
        with sql.Query([('Fall Roster', roster()), ('advisors', advisors())], this='Fall Roster') as q:
            for e in sql.examples(q.tables, 'Fall Roster'):
                with self.subTest(example=e['title']):
                    q.preview(e['sql'])  # every example runs as written

    def test_big_table_speed(self):
        n = 300_000
        rng = np.random.default_rng(3)
        big = pd.DataFrame({'ID': [f'L{i:08d}' for i in range(n)], 'GPA': [f'{x:.2f}' for x in rng.random(n) * 4],
                            'Term': rng.choice(['Fall 2024', 'Spring 2025'], n)})
        start = time.time()
        with sql.Query([('big', big)], this='big') as q:
            r = q.preview('SELECT Term, AVG(GPA), COUNT(DISTINCT ID) FROM this GROUP BY 1 ORDER BY 1')
        self.assertEqual(sum(int(row[2]) for row in r['rows']), n)
        self.assertLess(time.time() - start, 20)


@needs_duckdb
class StudioSqlTests(unittest.TestCase):
    def setUp(self):
        rules.use({})
        self.dir = Path(tempfile.mkdtemp(dir=TMP))
        roster().to_csv(self.dir / 'roster.csv', index=False)
        advisors().to_csv(self.dir / 'advisors.csv', index=False)
        self.studio = server.Studio(recipes_path=self.dir / 'recipes.json')
        self.main = self.studio.workspace.get(self.studio.open_path(self.dir / 'roster.csv')['opened'][0])
        self.adv = self.studio.workspace.get(self.studio.open_path(self.dir / 'advisors.csv')['opened'][0])

    def test_result_opens_as_a_refreshable_table(self):
        spec = {'kind': 'sql', 'sql': 'SELECT a."Student ID", Advisor FROM this a JOIN advisors USING ("Student ID")', 'this': self.main.label, 'typed': True}
        doc = self.studio.add(self.studio.tidy(self.studio.sql_frame(spec)), 'Joined', source=spec)
        self.assertEqual(len(doc.session.df), 2)
        new = self.adv.session.df.copy()
        new.loc[len(new)] = ['00456', 'Dr. D']
        self.adv.session.commit(new, {})
        result = self.studio.refresh(doc)
        self.assertEqual(result['rows'], 3)
        self.assertEqual(self.studio.describe(doc)['source']['kind'], 'sql')

    def test_refresh_explains_a_missing_this_table(self):
        spec = {'kind': 'sql', 'sql': 'SELECT * FROM this', 'this': self.main.label, 'typed': True}
        doc = self.studio.add(self.studio.sql_frame(spec), 'Copy', source=spec)
        self.studio.workspace.close(self.main.id)
        with self.assertRaises(server.ApiError) as e:
            self.studio.refresh(doc)
        self.assertIn('not open', str(e.exception))

    def test_projects_rebuild_sql_tables_after_their_inputs(self):
        spec = {'kind': 'sql', 'sql': 'SELECT Term, COUNT(*) AS n FROM roster GROUP BY Term ORDER BY Term', 'this': None, 'typed': True}
        self.studio.add(self.studio.sql_frame(spec), 'By term', source=spec)
        # put the SQL table first so the project must defer it
        self.studio.workspace.documents.insert(0, self.studio.workspace.documents.pop())
        saved = self.studio.save_project(self.dir / 'p.dwproj')
        fresh = server.Studio(recipes_path=self.dir / 'r2.json')
        out = fresh.open_project(saved['path'])
        self.assertEqual(out['problems'], [])
        labels = [d.label for d in fresh.workspace.documents]
        self.assertEqual(labels[-1], 'By term')
        table = fresh.workspace.documents[-1].session.df
        self.assertEqual(table.values.tolist(), [['Fall 2024', '3'], ['Spring 2025', '2']])

    def test_missing_duckdb_gives_a_clear_message(self):
        with mock.patch.object(sql, 'available', return_value=False), self.assertRaises(server.ApiError) as e:
            self.studio.sql_query(self.main.id)
        self.assertIn('DuckDB', str(e.exception))


@needs_duckdb
class SqlHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.info = {}
        cls.studio = server.Studio(recipes_path=Path(TMP) / 'http_sql_recipes.json')
        cls.main = cls.studio.add(roster(), 'Fall Roster')
        cls.studio.add(advisors(), 'advisors')
        threading.Thread(target=server.serve, kwargs=dict(port=0, open_browser=False, studio=cls.studio, token='tok',
                                                          ready=lambda url, token, httpd: cls.info.update(url=url, httpd=httpd)), daemon=True).start()
        for _ in range(100):
            if 'url' in cls.info:
                break
            time.sleep(0.05)

    @classmethod
    def tearDownClass(cls):
        cls.info['httpd'].shutdown()

    def call(self, name, payload, token='tok'):
        req = urllib.request.Request(self.info['url'] + 'api/' + name, data=json.dumps(payload).encode(),
                                     headers={'X-DW-Token': token, 'Content-Type': 'application/json'})
        try:
            return json.loads(urllib.request.urlopen(req).read())
        except urllib.error.HTTPError as exc:
            return {'status': exc.code, **json.loads(exc.read())}

    def test_info_run_open_and_errors(self):
        info = self.call('sql_info', {'doc': self.main.id})
        self.assertTrue(info['available'])
        self.assertEqual([t['name'] for t in info['tables']][:2], ['fall_roster', 'advisors'])
        self.assertTrue(info['tables'][0]['this'])
        self.assertTrue(info['examples'])
        r = self.call('sql_run', {'doc': self.main.id, 'sql': 'SELECT COUNT(*) AS n FROM this'})
        self.assertEqual(r['rows'], [['5']])
        bad = self.call('sql_run', {'doc': self.main.id, 'sql': 'DROP TABLE advisors'})
        self.assertEqual(bad['status'], 400)
        self.assertTrue(bad['sql_error'])
        opened = self.call('sql_open', {'doc': self.main.id, 'sql': 'SELECT Name, GPA FROM this WHERE GPA >= 3', 'label': 'Honors'})
        doc = self.call('doc', {'doc': opened['opened'][0]})
        self.assertEqual((doc['label'], doc['rows']), ('Honors', 2))
        self.assertEqual([c['numeric'] for c in doc['columns']], [False, True])
        self.assertEqual(doc['source']['kind'], 'sql')
        self.assertEqual(self.call('sql_run', {'sql': 'SELECT 1'}, token='bad')['status'], 403)

    def test_page_lists_the_sql_view(self):
        html = urllib.request.urlopen(self.info['url']).read().decode()
        self.assertIn('data-mode="sql"', html)
        self.assertIn('/static/sql.js', html)
        self.assertGreater(len(urllib.request.urlopen(self.info['url'] + 'static/sql.js').read()), 1000)

    def test_a_long_query_does_not_block_other_requests(self):
        big = pd.DataFrame({'n': [str(i) for i in range(20000)]})
        self.studio.add(big, 'big')
        done = {}
        t = threading.Thread(target=lambda: done.update(r=self.call('sql_run', {'sql': 'SELECT COUNT(*) FROM big a, big b WHERE a.n || b.n = \'12\''})))
        with mock.patch.object(sql, 'TIMEOUT', 3):
            t.start()
            time.sleep(0.6)
            start = time.time()
            self.call('ping', {})
            self.assertLess(time.time() - start, 1.5)
            t.join(20)
        self.assertIn('r', done)


class WithoutDuckdbTests(unittest.TestCase):
    def test_info_reports_unavailable(self):
        studio = server.Studio(recipes_path=Path(TMP) / 'nodd.json')
        with mock.patch.object(sql, 'available', return_value=False):
            handler = server.make_handler(studio, 'tok')
            self.assertEqual(handler.api_sql_info(None, {}), {'available': False, 'tables': [], 'examples': []})


if __name__ == '__main__':
    unittest.main()
