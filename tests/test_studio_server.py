"""The browser studio's server: every listed tool runs from its interface schema, safely."""
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import pandas as pd

TMP = tempfile.mkdtemp(prefix='dw_server_test_')
os.environ['APPDATA'] = TMP  # keep settings, plugins and workflows out of the real profile

from workbench.core import rules, registry, plugins, pipeline  # noqa: E402
from workbench.studio import server  # noqa: E402


def people():
    return pd.DataFrame({
        'Name': ['  JANE SMITH', 'joe  king', 'Smith, Ana', 'Lee Kim'],
        'Email': ['A@X.EDU ', 'joe@x.edu', 'ana at x', 'kim@x.edu'],
        'Phone': ['4095551234', '(409) 555-1235', '12', '409.555.1236'],
        'ID': ['l12345678', 'L23456789', '34567890', 'L23456789'],
        'Credits': ['3', '1,200', '9', '12'],
        'Notes': ['Contact: jane@x.edu', 'Appt - Joe King', 'L34567890 booked', ''],
        'Term': ['Fall', 'Spring', 'Fall', 'Fall'],
    })


class StudioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rules.use({})
        cls.dir = Path(tempfile.mkdtemp(dir=TMP))
        people().to_csv(cls.dir / 'people.csv', index=False)
        pd.DataFrame({'ID': ['L12345678', 'L23456789'], 'Advisor': ['Dr. A', 'Dr. B'],
                      'Email': ['a@x.edu', 'joe@x.edu'], 'Name': ['Jane Smith', 'Joe King']}).to_excel(cls.dir / 'ref.xlsx', index=False)

    def setUp(self):
        rules.use({})
        self.studio = server.Studio(recipes_path=self.dir / f'recipes_{self._testMethodName}.json')
        self.main = self.studio.workspace.get(self.studio.open_path(self.dir / 'people.csv')['opened'][0])
        self.ref = self.studio.workspace.get(self.studio.open_path(self.dir / 'ref.xlsx')['opened'][0])

    def run_tool(self, op, columns=(), params=None, references=(), scope=None):
        tool = registry.find(op)
        p = registry.defaults(tool)
        p.update(params or {})
        step = {'operation': op, 'columns': list(columns), 'params': p, 'references': list(references)}
        preview = self.studio.preview(self.main, step, scope)
        self.assertIn('cells_changed', preview)
        return self.studio.apply(self.main, [step], scope), self.main.session.df

    # ------------------------------------------------------------- every tool
    def test_every_listed_tool_runs_from_its_schema(self):
        ref = {'alias': self.ref.label, 'left': ['ID'], 'right': ['ID'], 'values': ['Advisor']}
        cases = {
            'trim': (['Name'], {}), 'repair': None, 'proper': (['Name'], {}), 'lower': (['Email'], {}), 'upper': (['Term'], {}),
            'punctuation': (['Name'], {}), 'replace': (['Term'], {'find': 'Fall', 'replacement': 'Autumn'}),
            'name_order': (['Name'], {'output': 'Ordered'}),
            'extract_values': (['Notes'], {'mode': 'Emails', 'output': 'Found email'}),
            'extract_names': (['Notes'], {'output': 'Found name'}),
            'split': (['Name'], {'separator': ',', 'outputs': ['Last', 'First']}),
            'combine': (['Email', 'Notes'], {'output': 'Contact', 'method': 'First nonblank'}),
            'fill_down': (['Notes'], {}), 'fill_up': (['Notes'], {}),
            'normalize_id': (['ID'], {}), 'phone': (['Phone'], {}), 'clean_email': (['Email'], {}),
            'route_values': (['Notes'], {}),
            'lookup_records': ([], {'record_mapping': {'id': ['ID'], 'email': ['Email']}, 'output': 'Advisor found'},
                               [{'alias': self.ref.label, 'record_mapping': {'id': ['ID'], 'email': ['Email']}, 'values': ['Advisor']}]),
            'join': ([], {}, [ref]),
            'update': ([], {}, [{'alias': self.ref.label, 'left': ['ID'], 'right': ['ID'], 'values': ['Advisor'], 'destinations': {'Advisor': 'Advisor'}}]),
            'append': None,  # covered separately (needs matching columns)
            'compare_columns': (['Email', 'Notes'], {}),
            'compare_all': ([], {'compare_pairs': [['Email', 'Email']]}, [{'alias': self.ref.label, 'left': ['ID'], 'right': ['ID'], 'values': []}]),
            'duplicates': (['ID'], {}), 'deduplicate': (['ID'], {}), 'realign_rows': ([], {}),
            'required': (['Notes'], {}), 'email': (['Email'], {}), 'pattern': (['ID'], {'pattern': 'L[0-9]{8}'}),
            'allowed': (['Term'], {'allowed': ['Fall']}),
            'numeric': (['Credits'], {'thousands': True}), 'date': None, 'format': None,
            'formula': ([], {'formula': 'LEN([Name])', 'output': 'Length'}),
            'sort': (['Name'], {}), 'group': (['Term'], {'output': 'Count'}),
            'pivot': (['Term'], {'pivot': 'Term', 'value': 'Credits'}), 'unpivot': (['Email', 'Phone'], {}),
        }
        listed = {t['id'] for t in registry.builtin_tools()}
        self.assertEqual(set(cases), listed)
        for op, case in cases.items():
            if case is None:
                continue
            with self.subTest(op=op):
                self.setUp()
                cols, params = case[0], case[1]
                refs = case[2] if len(case) > 2 else []
                if op == 'pivot':
                    self.run_tool('numeric', ['Credits'], {'thousands': True})
                    params = {'pivot': 'Name', 'value': 'Credits'}
                summary, df = self.run_tool(op, cols, params, refs)
                self.assertGreaterEqual(len(df), 1)

    def test_dates_and_formats(self):
        frame = pd.DataFrame({'When': ['01/02/2025', '2025-03-04 10:00', 'soon']})
        doc = self.studio.add(frame, 'dates')
        self.main = doc
        _, df = self.run_tool('date', ['When'])
        self.assertEqual(df['When'].tolist()[0], '2025-01-02')
        self.assertEqual(df['When'].tolist()[2], 'soon')  # unparseable values stay visible
        _, df = self.run_tool('format', ['When'], {'format_category': 'Date', 'code': 'mm/dd/yyyy'})

    def test_append_matches_columns_by_name(self):
        extra = self.studio.add(people().iloc[:2], 'more people')
        cols = list(people().columns)
        _, df = self.run_tool('append', [], {}, [{'alias': extra.label, 'left': cols, 'right': cols}])
        self.assertEqual(len(df), 6)

    # --------------------------------------------------------------- behaviour
    def test_preview_never_changes_data_and_apply_is_undoable(self):
        before = self.main.session.df.copy()
        step = {'operation': 'phone', 'columns': ['Phone'], 'params': {}}
        p = self.studio.preview(self.main, step, window=list(before.index))
        self.assertEqual(p['cells_changed'], {'Phone': 3})  # one value was already formatted
        self.assertIn('(409) 555-1236', [c['Phone'] for c in p['overlay'].values()])
        pd.testing.assert_frame_equal(self.main.session.df, before)
        self.studio.apply(self.main, [step])
        self.assertEqual(self.main.session.df['Phone'].iloc[0], '(409) 555-1234')
        self.main.session.undo()
        pd.testing.assert_frame_equal(self.main.session.df, before)

    def test_selected_and_filtered_rows_scope(self):
        self.studio.apply(self.main, [{'operation': 'upper', 'columns': ['Term'], 'params': {}}], {'type': 'selected', 'rows': [0]})
        self.assertEqual(self.main.session.df['Term'].tolist(), ['FALL', 'Spring', 'Fall', 'Fall'])
        self.studio.set_view(self.main, {'filters': {'Term': {'mode': 'values', 'values': ['Fall']}}})
        self.studio.apply(self.main, [{'operation': 'lower', 'columns': ['Term'], 'params': {}}], {'type': 'visible'})
        self.assertEqual(self.main.session.df['Term'].tolist(), ['FALL', 'Spring', 'fall', 'fall'])

    def test_unrelated_changes_keep_earlier_checks_valid(self):
        self.studio.apply(self.main, [{'operation': 'phone', 'columns': ['Phone'], 'params': {}}])
        check = next(c for c in self.main.session.df.attrs['workbench_review_columns'] if c.startswith('Phone'))
        flagged = self.main.session.df[check].tolist()
        self.studio.apply(self.main, [{'operation': 'upper', 'columns': ['Term'], 'params': {}}])
        self.assertEqual(self.main.session.df[check].tolist(), flagged)
        self.studio.edit(self.main, {'op': 'set_cell', 'row': 0, 'column': 'Name', 'value': 'X'})
        self.assertEqual(self.main.session.df[check].tolist(), flagged)
        self.studio.edit(self.main, {'op': 'set_cell', 'row': 0, 'column': 'Phone', 'value': '1'})
        self.assertTrue(all(v.startswith('RECHECK') for v in self.main.session.df[check]))

    def test_edits(self):
        s = self.studio
        s.edit(self.main, {'op': 'rename', 'old': 'Notes', 'new': 'Comments'})
        s.edit(self.main, {'op': 'insert_column', 'name': 'Blank', 'after': 'Name'})
        self.assertEqual(list(self.main.session.df.columns)[:2], ['Name', 'Blank'])
        s.edit(self.main, {'op': 'move_columns', 'columns': ['Term'], 'before': 'Name'})
        self.assertEqual(list(self.main.session.df.columns)[0], 'Term')
        s.edit(self.main, {'op': 'insert_row', 'at': 1})
        self.assertEqual(len(self.main.session.df), 5)
        s.edit(self.main, {'op': 'delete_rows', 'rows': [1]})
        s.edit(self.main, {'op': 'delete_columns', 'columns': ['Blank']})
        with self.assertRaises(server.ApiError):
            s.edit(self.main, {'op': 'rename', 'old': 'Name', 'new': 'Email'})
        self.assertEqual(len(self.main.session.df), 4)

    def test_save_never_overwrites_the_source(self):
        src = self.dir / 'people.csv'
        before = src.read_bytes()
        out = self.studio.save_copy(self.main)
        self.assertNotEqual(Path(out), src)
        self.assertTrue(Path(out).exists())
        with self.assertRaises(ValueError):
            self.studio.save_copy(self.main, str(src))
        self.assertEqual(src.read_bytes(), before)
        Path(out).unlink()

    def test_ctrl_s_saves_where_you_last_saved(self):
        chosen = self.dir / 'my choice.xlsx'
        self.assertEqual(Path(self.studio.save_copy(self.main, str(chosen))), chosen.resolve())
        self.main.label = 'Renamed table'                               # renaming the table doesn't start a new file
        again = self.studio.save_copy(self.main)                       # Ctrl+S
        self.assertEqual(Path(again), chosen.resolve())                # not a new "(cleaned)" file
        self.assertFalse(list(self.dir.glob('*(cleaned*')))
        chosen.unlink()

    def test_saved_sheet_keeps_its_name_and_errors_are_plain(self):
        import openpyxl
        out = Path(self.studio.save_copy(self.ref, str(self.dir / 'ref copy.xlsx')))
        self.assertEqual(openpyxl.load_workbook(out, read_only=True).sheetnames, ['Sheet1'])   # not "Reviewed data"
        with self.assertRaisesRegex(ValueError, 'does not exist'):
            self.studio.save_copy(self.ref, str(self.dir / 'no such folder' / 'x.xlsx'))
        from unittest import mock
        with mock.patch('workbench.core.files.os.replace', side_effect=PermissionError(13, 'Access is denied')):
            with self.assertRaisesRegex(ValueError, 'open in Excel'):
                self.studio.save_copy(self.ref, str(out))
        self.assertFalse([p for p in self.dir.iterdir() if p.name.startswith('tmp')])   # no half-written files left
        out.unlink()

    def test_workflow_roundtrip_with_renamed_column(self):
        steps = [{'operation': 'trim', 'columns': ['Name'], 'params': {}}, {'operation': 'proper', 'columns': ['Name'], 'params': {}}]
        self.studio.recipes.save({'name': 'Names', 'steps': steps})
        other = self.studio.add(pd.DataFrame({'Full name': ['  ANA  LEE']}), 'other')
        from workbench.core.recipes import bind_recipe
        recipe = self.studio.recipes.read()['recipes'][0]
        bound = bind_recipe(recipe, {'Name': 'Full name'})
        self.studio.apply(other, bound['steps'])
        self.assertEqual(other.session.df['Full name'].iloc[0], 'Ana Lee')

    def test_custom_id_rules(self):
        rules.use({'id': {'prefix': 'S', 'digits': 6, 'label': 'Student number'}})
        try:
            self.assertEqual(rules.normalize_id(' s123456 '), 'S123456')
            self.assertEqual(rules.normalize_id('L12345678'), 'INVALID S#')
            from workbench.core.ids import numbers
            self.assertEqual(numbers('ids S-123456 and 654321'), ['S123456', 'S654321'])
            self.assertIn('Student number', registry.find('normalize_id')['label'])
        finally:
            rules.use({})
        self.assertEqual(rules.normalize_id('l12345678'), 'L12345678')

    def test_custom_phone_rules(self):
        rules.use({'phone': {'format': 'AAA.BBB.CCCC'}})
        try:
            self.assertEqual(rules.normalize_phone('1 (409) 555-1234 x12'), '409.555.1234 ext. 12')
        finally:
            rules.use({})
        with self.assertRaises(ValueError):
            rules.validate({'phone': {'format': 'AAA-BBB'}})

    def test_plugin_tool(self):
        folder = Path(tempfile.mkdtemp(dir=TMP))
        plugins.ensure_folder(folder)
        tools, errors = plugins.load(folder)
        self.assertEqual(errors, {})
        tool = next(t for t in tools if t['id'] == 'plugin_initials')
        step = {'operation': tool['id'], 'columns': ['Name'], 'params': registry.defaults(tool)}
        self.studio.apply(self.main, [{'operation': 'trim', 'columns': ['Name'], 'params': {}}])
        self.studio.apply(self.main, [step])
        self.assertEqual(self.main.session.df['Initials'].iloc[0], 'JS')
        (folder / 'broken.py').write_text('TOOL = {}\n', encoding='utf-8')
        _, errors = plugins.load(folder)
        self.assertIn('broken.py', errors)

    def test_insights(self):
        from workbench.core import insights
        info = insights.column(self.main.session.df, 'Phone')
        self.assertIn('phone', [s['tool'] for s in info['suggestions']])
        info = insights.column(self.main.session.df, 'ID')
        self.assertIn('normalize_id', [s['tool'] for s in info['suggestions']])
        self.assertEqual(insights.table(self.main.session.df)['rows'], 4)

    def test_scrolling_reuses_the_last_preview(self):
        from unittest import mock
        step = {'operation': 'trim', 'columns': ['Name'], 'params': {}}
        first = self.studio.preview(self.main, step, None, window=[0, 1])
        with mock.patch.object(server.pipeline, 'run', side_effect=AssertionError('ran again')):
            again = self.studio.preview(self.main, step, None, window=[2, 3])   # a scroll: nothing else changed
        self.assertEqual(again['cells_changed'], first['cells_changed'])
        self.studio.apply(self.main, [{'operation': 'upper', 'columns': ['Term'], 'params': {}}])
        with mock.patch.object(server.pipeline, 'run', wraps=server.pipeline.run) as run:
            self.studio.preview(self.main, step, None, window=[0])                # the table changed: work it out again
            self.assertEqual(run.call_count, 1)

    def test_legacy_operations_still_run(self):
        steps = [{'operation': 'extract', 'columns': ['Notes'], 'params': {'output': 'IDs'}}]
        out = pipeline.run(self.main.session.df, steps)
        self.assertEqual(out['IDs'].tolist()[2], 'L34567890')


class HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.info = {}
        studio = server.Studio(recipes_path=Path(TMP) / 'http_recipes.json')
        threading.Thread(target=server.serve, kwargs=dict(port=0, open_browser=False, studio=studio, token='tok',
                                                          ready=lambda url, token, httpd: cls.info.update(url=url, httpd=httpd)), daemon=True).start()
        import time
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

    def test_token_required(self):
        self.assertEqual(self.call('bootstrap', {}, token='wrong')['status'], 403)

    def test_page_and_bootstrap(self):
        html = urllib.request.urlopen(self.info['url']).read().decode()
        self.assertIn("window.DW_TOKEN='tok'", html)
        boot = self.call('bootstrap', {})
        self.assertEqual({t['id'] for t in boot['catalog']['tools'] if t['builtin']}, {t['id'] for t in registry.builtin_tools()})
        for name in ('app.js', 'app.css'):
            self.assertGreater(len(urllib.request.urlopen(self.info['url'] + 'static/' + name).read()), 1000)

    def test_upload_rows_and_errors(self):
        data = people().to_csv(index=False).encode()
        req = urllib.request.Request(self.info['url'] + 'api/upload?name=p.csv&token=tok', data=data, headers={'X-DW-Token': 'tok'})
        opened = json.loads(urllib.request.urlopen(req).read())['opened'][0]
        rows = self.call('rows', {'doc': opened, 'start': 0, 'count': 2})
        self.assertEqual(rows['total'], 4)
        self.assertEqual(rows['rows'][0]['n'], 2)
        bad = self.call('preview', {'doc': opened, 'step': {'operation': 'split', 'columns': ['Name'], 'params': {'separator': '', 'outputs': []}}})
        self.assertEqual(bad['status'], 400)
        self.assertIn('error', bad)
        doc = self.call('doc', {'doc': opened})
        self.assertIsNone(doc['path'])  # uploads are copies; saving never targets the temp file

    def test_explain_and_countries(self):
        rows = '\n'.join(f'{i},{50 + i % 13}' for i in range(60)) + '\n60,9000\n'
        req = urllib.request.Request(self.info['url'] + 'api/upload?name=amounts.csv&token=tok', data=('Order,Amount\n' + rows).encode(), headers={'X-DW-Token': 'tok'})
        opened = json.loads(urllib.request.urlopen(req).read())['opened'][0]
        x = self.call('explain', {'doc': opened})
        self.assertEqual([c['Column'] for c in x['columns']], ['Order', 'Amount'])
        self.assertEqual(x['unusual'][0]['Row in file'], 62)
        boot = self.call('bootstrap', {})
        self.assertIn('US', [c[0] for c in boot['countries']])
        self.assertEqual(boot['settings']['region']['country'], 'US')


if __name__ == '__main__':
    unittest.main()


class CleanupAndNamesTests(unittest.TestCase):
    def setUp(self):
        rules.use({})

    def test_name_rules(self):
        from workbench.core.text import smart_capitalize_name as cap
        cases = {"JANE O'NEIL": "Jane O'Neil", 'kim o’neil': 'Kim O’Neil', 'DeShawn Smith': 'DeShawn Smith',
                 'mcdonald': 'McDonald', 'MacArthur': 'MacArthur', 'mary-jane watson-parker': 'Mary-Jane Watson-Parker',
                 'john smith jr': 'John Smith Jr', 'HENRY FORD III': 'Henry Ford III', "d'angelo": "D'Angelo",
                 "Na'ryiah": "Na'ryiah", '  anna-maria,  pérez\tgarcía  ': '  Anna-Maria,  Pérez\tGarcía  '}
        for raw, want in cases.items():
            self.assertEqual(cap(raw)[0], want, raw)
        self.assertTrue(cap('MACARTHUR')[1])  # Mac names are flagged, not guessed
        self.assertTrue(cap("na'ryiah")[1])

    def test_saved_workflows_keep_the_old_capitalization(self):
        from workbench.core.operations import apply_step
        frame = pd.DataFrame({'Name': ['DESHAWN MCDONALD']})
        old = apply_step(frame, {'operation': 'proper', 'columns': ['Name'], 'params': {}})
        new = apply_step(frame, {'operation': 'proper', 'columns': ['Name'], 'params': {'name_rules': True}})
        self.assertEqual(old['Name'].iloc[0], 'Deshawn Mcdonald')
        self.assertEqual(new['Name'].iloc[0], 'Deshawn McDonald')

    def test_cleanup_plan_detects_columns_and_runs(self):
        from workbench.core import cleanup
        frame = pd.DataFrame({'Student Name': ['  JANE SMITH', 'joe king', 'Ana Lee', 'Bo Wu'],
                              'Email': ['A@X.EDU', 'b@x.edu', 'c@x.edu', 'd@x.edu'],
                              'Cell Phone': ['4095551234', '(409) 555-1235', '409.555.1236', '12'],
                              'Student ID': ['l12345678', 'L23456789', '34567890', 'L45678901'],
                              'Term': ['Fall', 'Fall', 'Spring', 'Fall'], 'Major': ['ART', 'BIO', 'ART', 'MATH']})
        kinds = {c: cleanup.detect(c, frame[c].astype(str)) for c in frame}
        self.assertEqual(kinds, {'Student Name': 'name', 'Email': 'email', 'Cell Phone': 'phone', 'Student ID': 'id', 'Term': None, 'Major': None})
        items = cleanup.plan(frame)
        self.assertEqual({i['tool'] for i in items}, {'trim', 'proper', 'clean_email', 'phone', 'normalize_id'})
        out = pipeline.run(frame, cleanup.steps(items))
        self.assertEqual(out['Student Name'].tolist()[:2], ['Jane Smith', 'Joe King'])
        self.assertEqual(out['Student ID'].tolist()[:3], ['L12345678', 'L23456789', 'L34567890'])
        self.assertEqual(out['Email'].iloc[0], 'a@x.edu')
        self.assertEqual(out['Major'].tolist(), ['ART', 'BIO', 'ART', 'MATH'])  # not a name column: untouched
        off = [dict(i, on=i['tool'] != 'proper') for i in items]
        self.assertNotIn('proper', [s['operation'] for s in cleanup.steps(off)])

    def test_cleanup_choices_are_remembered_in_settings(self):
        s = rules.validate({'studio': {'cleanup': {'proper': False}}})
        self.assertEqual(s['studio']['cleanup'], {'proper': False})


class TransferReloadTests(unittest.TestCase):
    def setUp(self):
        rules.use({})
        self.dir = Path(tempfile.mkdtemp(dir=TMP))
        people().to_csv(self.dir / 'p.csv', index=False)
        self.studio = server.Studio(recipes_path=self.dir / 'r.json')
        self.doc = self.studio.workspace.get(self.studio.open_path(self.dir / 'p.csv')['opened'][0])

    def test_copy_columns_to_new_and_existing_tables(self):
        new = self.studio.transfer(self.doc, 'new', ['Name', 'Email'])
        self.assertEqual(list(new.session.df.columns), ['Name', 'Email'])
        other = self.studio.add(pd.DataFrame({'X': ['1', '2', '3', '4']}), 'other')
        self.studio.transfer(self.doc, other.id, ['Phone'])
        self.assertEqual(list(other.session.df.columns), ['X', 'Phone'])
        other.session.undo()
        self.assertEqual(list(other.session.df.columns), ['X'])

    def test_refresh_rereads_file_and_reruns_tool_steps(self):
        self.studio.apply(self.doc, [{'operation': 'upper', 'columns': ['Term'], 'params': {}}])
        self.studio.edit(self.doc, {'op': 'set_cell', 'row': 1, 'column': 'Name', 'value': 'typed by hand'})
        result = self.studio.refresh(self.doc)
        self.assertEqual(result['steps'], 1)
        self.assertEqual(result['manual_edits_not_replayed'], 1)
        self.assertEqual(self.doc.session.df['Term'].iloc[0], 'FALL')  # tool step re-run
        self.assertEqual(self.doc.session.df['Name'].iloc[1], 'joe  king')  # hand edit not replayed
        self.doc.session.undo()
        self.assertEqual(self.doc.session.df['Name'].iloc[1], 'typed by hand')

    def test_formatted_values_show_in_rows(self):
        frame = pd.DataFrame({'When': ['2025-01-02', '2025-03-04']})
        d = self.studio.add(frame, 'dates')
        self.studio.apply(d, [{'operation': 'format', 'columns': ['When'], 'params': {'format_category': 'Date', 'code': 'mm/dd/yyyy'}}])
        self.assertEqual(self.studio.rows(d, 0, 2)['rows'][0]['v'][0], '01/02/2025')

    def test_date_filters(self):
        d = self.studio.add(pd.DataFrame({'When': ['2025-01-02', '2024-03-04', 'x']}), 'd2')
        self.studio.set_view(d, {'filters': {'When': {'mode': 'date_year', 'value': '2025'}}})
        self.assertEqual(self.studio.visible(d), [0])
        self.studio.set_view(d, {'filters': {'When': {'mode': 'date_between', 'value': '2024-01-01', 'end': '2024-12-31'}}})
        self.assertEqual(self.studio.visible(d), [1])

    def test_multi_step_preview(self):
        r = self.studio.preview(self.doc, [{'operation': 'trim', 'columns': ['Name']}, {'operation': 'upper', 'columns': ['Term']}], window=[0, 1])
        self.assertEqual(set(r['cells_changed']), {'Name', 'Term'})
        self.assertIn('Term', r['overlay'][0])


class SourcesLinksProjectTests(unittest.TestCase):
    def setUp(self):
        rules.use({})
        self.dir = Path(tempfile.mkdtemp(dir=TMP))
        terms = self.dir / 'terms'
        terms.mkdir()
        pd.DataFrame({'Student ID': ['L00000001', 'L00000002'], 'GPA': ['3.1', '2.5'], 'Term': ['Fall', 'Fall']}).to_csv(terms / 'fall.csv', index=False)
        pd.DataFrame({'StudentID': ['l00000002', 'L00000003'], 'gpa': ['2.9', '3.8'], 'Advisor ': ['A', 'B']}).to_excel(terms / 'spring.xlsx', index=False)
        (terms / '~$lock.xlsx').write_bytes(b'')
        self.terms = terms
        self.studio = server.Studio(recipes_path=self.dir / 'r.json')

    def test_folder_combine_aligns_columns(self):
        from workbench.core import sources
        frame, report = sources.combine(self.terms)
        self.assertEqual(list(frame.columns), ['Student ID', 'GPA', 'Term', 'Advisor', 'Source file'])
        self.assertEqual(len(frame), 4)
        self.assertEqual(frame['Source file'].tolist(), ['fall.csv', 'fall.csv', 'spring.xlsx', 'spring.xlsx'])
        col = next(c for c in report['columns'] if c['name'] == 'Student ID')
        self.assertEqual((col['files'], col['of']), (2, 2))
        renamed, _ = sources.combine(self.terms, renames={'studentid': 'LNumber'})
        self.assertIn('LNumber', renamed.columns)

    def test_refresh_reruns_steps_on_new_files(self):
        frame, _ = __import__('workbench.core.sources', fromlist=['x']).combine(self.terms)
        spec = {'kind': 'folder', 'folder': str(self.terms)}
        doc = self.studio.add(self.studio.tidy(frame), 'terms', source=spec)
        self.studio.apply(doc, [{'operation': 'normalize_id', 'columns': ['Student ID'], 'params': {}}])
        pd.DataFrame({'Student ID': ['l00000009'], 'GPA': ['4.0'], 'Term': ['Summer']}).to_csv(self.terms / 'summer.csv', index=False)
        result = self.studio.refresh(doc)
        self.assertEqual(result['rows'], 5)
        self.assertIn('L00000009', doc.session.df['Student ID'].tolist())
        doc.session.undo()
        self.assertEqual(len(doc.session.df), 4)

    def test_link_diagnostics(self):
        from workbench.core import links
        left = pd.DataFrame({'ID': ['L00000001', 'l 00000002', 'L00000004', 'L00000004', '']})
        right = pd.DataFrame({'Student': ['L00000001', 'L00000002', 'L00000003'], 'X': ['a', 'b', 'c']})
        d = links.diagnose(left, ['ID'], right, ['Student'])
        self.assertEqual(d['left']['matched'], 2)
        self.assertEqual(d['left']['unmatched'], 2)
        self.assertEqual(d['left']['blank'], 1)
        self.assertEqual(d['kind'], 'many-to-one')
        self.assertEqual(d['exact_matched'], 1)  # 'l 00000002' only matches once IDs are standardized
        self.assertEqual(d['right']['unmatched'], 1)
        s = links.suggest(left, right)
        self.assertEqual((s[0]['left'], s[0]['right']), ('ID', 'Student'))
        self.assertEqual(len(links.unmatched(left, ['ID'], right, ['Student'], 'right')), 1)

    def test_project_roundtrip(self):
        src = self.dir / 'people.csv'
        people().to_csv(src, index=False)
        doc = self.studio.workspace.get(self.studio.open_path(src)['opened'][0])
        self.studio.apply(doc, [{'operation': 'upper', 'columns': ['Term'], 'params': {}}])
        saved = self.studio.save_project(self.dir / 'work')
        self.assertTrue(saved['path'].endswith('.dwproj'))
        other = server.Studio(recipes_path=self.dir / 'r2.json')
        result = other.open_path(saved['path'])
        self.assertEqual(result['problems'], [])
        reopened = other.workspace.get(result['opened'][0])
        self.assertEqual(reopened.session.df['Term'].tolist()[0], 'FALL')
        self.assertEqual(len(other.replay_steps(reopened)), 1)


class SupersededPreviewTests(unittest.TestCase):
    def test_a_waiting_preview_is_skipped_when_something_newer_arrives(self):
        studio = server.Studio(recipes_path=Path(TMP) / 'sup_recipes.json')
        doc = studio.add(pd.DataFrame({'Name': [' a ', 'b']}), 'T')
        handler = server.make_handler(studio, 'tok')
        step = {'operation': 'trim', 'columns': ['Name'], 'params': {}}
        old = {'doc': doc.id, 'step': step, '_ticket': studio.ticket(doc.id)}
        new = {'doc': doc.id, 'step': step, '_ticket': studio.ticket(doc.id)}   # arrived while the first waited
        self.assertEqual(handler.api_preview(None, old), {'superseded': True})
        self.assertIn('cells_changed', handler.api_preview(None, new))
        studio.ticket(doc.id)                                                    # an Apply arrives
        self.assertEqual(handler.api_preview(None, new), {'superseded': True})
