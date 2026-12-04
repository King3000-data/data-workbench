"""The public demo (python -m workbench.demo): sample data only, private workspaces, nothing reaches the server's files."""
import json
import os
import re
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

TMP = tempfile.mkdtemp(prefix='dw_demo_test_')
os.environ['DW_DEMO_DIR'] = TMP

from workbench import demo  # noqa: E402
from workbench.core import rules  # noqa: E402
from workbench.studio import server  # noqa: E402


class DemoServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        demo.prepare_samples()
        cls.sessions = demo.Sessions(TMP, limit=4)
        cls.httpd = ThreadingHTTPServer(('127.0.0.1', 0), demo.make_router(cls.sessions))
        cls.httpd.daemon_threads = True
        cls.base = f'http://127.0.0.1:{cls.httpd.server_address[1]}'
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    # ------------------------------------------------------------ helpers
    def request(self, path, data=None, headers=None):
        req = urllib.request.Request(self.base + path, data=data, headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=60) as res:
                return res.status, dict(res.headers), res.read()
        except urllib.error.HTTPError as err:
            return err.code, dict(err.headers), err.read()

    def visit(self, cookie=None):
        status, headers, body = self.request('/', headers={'Cookie': cookie} if cookie else {})
        self.assertEqual(status, 200)
        token = re.search(r"DW_TOKEN='([^']+)'", body.decode()).group(1)
        return token, headers.get('Set-Cookie', ''), body.decode()

    def api(self, token, name, payload=None):
        status, _, body = self.request('/api/' + name, json.dumps(payload or {}).encode(),
                                       {'X-DW-Token': token, 'Content-Type': 'application/json'})
        return status, json.loads(body)

    # -------------------------------------------------------------- tests
    def test_a_visit_gets_its_own_session_and_keeps_it_on_reload(self):
        token, cookie, html = self.visit()
        self.assertIn('class="demo"', html)
        self.assertIn(f'dw_demo={token}', cookie)
        self.assertIn('HttpOnly', cookie)
        again, new_cookie, _ = self.visit(f'dw_demo={token}')
        self.assertEqual(again, token)
        self.assertEqual(new_cookie, '')
        other, _, _ = self.visit()
        self.assertNotEqual(other, token)

    def test_bootstrap_says_demo_and_shows_no_server_paths(self):
        token, _, _ = self.visit()
        status, boot = self.api(token, 'bootstrap')
        self.assertEqual(status, 200)
        self.assertTrue(boot['demo'])
        for key in ('home', 'plugin_folder', 'settings_file', 'sample_folder'):
            self.assertEqual(boot[key], '')

    def test_everything_that_reaches_files_or_programs_is_off(self):
        token, _, _ = self.visit()
        for name, payload in [('open', {'path': '/etc/passwd'}), ('files', {'folder': '/'}), ('save', {'doc': 'x', 'path': '/tmp/x.xlsx'}),
                              ('save_workbook', {'docs': [], 'path': '/tmp/x.xlsx'}), ('project_save', {'path': '/tmp/p'}),
                              ('project_open', {'path': '/tmp/p.dwproj'}), ('combine_folder', {'folder': '/'}), ('reveal', {'path': '/'}),
                              ('new_table', {'text': 'a,b\n1,2'}), ('report_pdf', {'html': '<p>', 'path': '/tmp/x.pdf'}),
                              ('open_folder', {}), ('plugins_reload', {}), ('shutdown', {}), ('busy', {})]:
            status, out = self.api(token, name, payload)
            self.assertEqual(status, 403, name)
            self.assertIn('public demo', out['error'])
        status, _, body = self.request('/api/upload?name=x.csv', b'a,b\n1,2', {'X-DW-Token': token})
        self.assertEqual(status, 403)
        self.assertIn('public demo', json.loads(body)['error'])

    def test_requests_without_a_live_session_are_refused(self):
        status, out = self.api('not-a-session', 'docs')
        self.assertEqual(status, 403)
        self.assertTrue(out['expired'])
        status, _, _ = self.request('/api/download?doc=x&format=csv&token=nope')
        self.assertEqual(status, 403)

    def test_samples_work_end_to_end_and_reports_download(self):
        token, _, _ = self.visit()
        status, out = self.api(token, 'sample', {'kind': 'hospital'})
        self.assertEqual(status, 200, out)
        doc = out['opened'][0]
        self.assertEqual(self.api(token, 'clean_everything', {'doc': doc})[0], 200)
        status, _, data = self.request(f'/api/download?doc={doc}&format=xlsx&token={token}')
        self.assertEqual(status, 200)
        self.assertEqual(data[:2], b'PK')
        # the window's path is ignored except for its name: nothing is written outside the session
        status, out = self.api(token, 'briefing_export', {'doc': doc, 'path': '../../../etc/evil briefing.xlsx'})
        self.assertEqual(status, 200, out)
        self.assertEqual(out['path'], 'evil briefing.xlsx')
        self.assertFalse(os.path.exists('/etc/evil briefing.xlsx'))
        status, headers, data = self.request(out['download'] + '&token=' + token)
        self.assertEqual(status, 200)
        self.assertEqual(data[:2], b'PK')
        self.assertIn('attachment', headers['Content-Disposition'])
        status, defaults = self.api(token, 'report_defaults', {'doc': doc})
        self.assertTrue(defaults['demo'])
        self.assertFalse(defaults['browser'])

    def test_visitors_cannot_see_each_others_tables(self):
        a, _, _ = self.visit()
        b, _, _ = self.visit()
        doc = self.api(a, 'sample', {'kind': 'retail'})[1]['opened'][0]
        self.assertEqual(self.api(b, 'docs')[1]['docs'], [])
        status, _, _ = self.request(f'/api/download?doc={doc}&format=csv&token={b}')
        self.assertNotEqual(status, 200)
        self.assertEqual(self.api(b, 'doc', {'doc': doc})[0], 404)

    def test_settings_change_only_this_visitors_window_preferences(self):
        token, _, _ = self.visit()
        before = json.dumps(rules.current(), sort_keys=True)
        boot = self.api(token, 'bootstrap')[1]
        wanted = boot['settings']
        wanted['studio']['favorites'] = ['trim']
        wanted['phone']['digits'] = 3
        status, out = self.api(token, 'settings', {'settings': wanted})
        self.assertEqual(status, 200)
        self.assertEqual(out['settings']['studio']['favorites'], ['trim'])
        self.assertNotEqual(out['settings']['phone']['digits'], 3)
        self.assertEqual(json.dumps(rules.current(), sort_keys=True), before)
        other, _, _ = self.visit()
        self.assertNotEqual(self.api(other, 'bootstrap')[1]['settings']['studio']['favorites'], ['trim'])

    def test_static_files_and_health_check(self):
        self.assertEqual(self.request('/healthz')[0], 200)
        status, headers, _ = self.request('/static/app.js')
        self.assertEqual(status, 200)
        self.assertIn('frame-ancestors', headers['Content-Security-Policy'])
        self.assertEqual(self.request('/static/../server.py')[0], 404)


class SessionLimitTests(unittest.TestCase):
    def test_the_longest_idle_visitor_makes_room(self):
        sessions = demo.Sessions(TMP, limit=2)
        first, second = sessions.create(), sessions.create()
        first.seen -= 100
        third = sessions.create()
        self.assertIsNone(sessions.get(first.token))
        self.assertIsNotNone(sessions.get(second.token))
        self.assertIsNotNone(sessions.get(third.token))
        self.assertFalse(first.folder.exists())

    def test_idle_sessions_are_swept(self):
        sessions = demo.Sessions(TMP, limit=5, idle=60)
        s = sessions.create()
        s.seen -= 120
        sessions.sweep()
        self.assertEqual(len(sessions), 0)

    def test_a_visitor_can_keep_only_so_many_tables_open(self):
        studio = demo.Sessions(TMP, limit=1).create().studio
        import pandas as pd
        for i in range(demo.MAX_TABLES):
            studio.add(pd.DataFrame({'A': [i]}), f'T{i}')
        with self.assertRaises(server.ApiError):
            studio.add(pd.DataFrame({'A': [0]}), 'One too many')


if __name__ == '__main__':
    unittest.main()
