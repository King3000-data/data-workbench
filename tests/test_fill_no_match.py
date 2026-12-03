"""Every tool that fills or returns values can fill "No match" cells as well as blanks, and say what to write when
nothing matches. A second lookup against another workbook fills what the first one couldn't find."""
import unittest
import pandas as pd
from workbench.core.operations import execute


def lookup(output='Found', **params):
    mapping = {'email': ['Email']}
    return {'operation': 'lookup_records', 'columns': [], 'params': {'record_mapping': mapping, 'output': output, **params},
            'references': [{'alias': 'Ref', 'record_mapping': mapping, 'right': ['Email'], 'left': [], 'values': ['ID']}]}


class FillNoMatchTests(unittest.TestCase):
    main = pd.DataFrame({'Email': ['a@x.edu', 'b@x.edu', 'c@x.edu', 'd@x.edu'],
                         'Found': ['L00000001', 'No match', '', 'No match']})
    second = pd.DataFrame({'Email': ['a@x.edu', 'b@x.edu', 'c@x.edu'], 'ID': ['L99999999', 'L00000002', 'L00000003']})

    def test_a_second_lookup_fills_blank_and_no_match_but_keeps_what_was_found(self):
        out = execute(self.main, [lookup(write_where='Fill blank and No match cells')], {'Ref': self.second})
        self.assertEqual(out.Found.tolist(), ['L00000001', 'L00000002', 'L00000003', 'No match'])

    def test_blank_only_leaves_no_match_alone(self):
        out = execute(self.main, [lookup(write_where='Fill blank cells only')], {'Ref': self.second})
        self.assertEqual(out.Found.tolist(), ['L00000001', 'No match', 'L00000003', 'No match'])

    def test_replace_every_cell_and_the_old_guard(self):
        out = execute(self.main, [lookup(write_where='Replace every cell')], {'Ref': self.second})
        self.assertEqual(out.Found.tolist(), ['L99999999', 'L00000002', 'L00000003', 'No match'])
        with self.assertRaises(ValueError):              # a saved step from before: still refuses to overwrite silently
            execute(self.main, [lookup()], {'Ref': self.second})

    def test_what_to_write_when_nothing_matches(self):
        fresh = self.main.drop(columns=['Found'])
        out = execute(fresh, [lookup(no_match_text='Custom text', no_match_custom='Not on roster')], {'Ref': self.second})
        self.assertEqual(out.Found.tolist()[-1], 'Not on roster')
        out = execute(fresh, [lookup(no_match_text='Leave blank')], {'Ref': self.second})
        self.assertEqual(out.Found.tolist()[-1], '')

    def test_lookup_return_fields_flag_and_values(self):
        ref = pd.DataFrame({'Key': ['b'], 'Major': ['BIO']})
        main = pd.DataFrame({'Key': ['a', 'b'], 'Reference Major': ['CHEM', 'No match']})
        step = {'operation': 'join', 'params': {'return_mode': 'Values', 'prefix': 'Reference ', 'write_where': 'Fill blank and No match cells'},
                'references': [{'alias': 'R', 'left': ['Key'], 'right': ['Key'], 'values': ['Major']}]}
        self.assertEqual(execute(main, [step], {'R': ref})['Reference Major'].tolist(), ['CHEM', 'BIO'])
        flag = {'operation': 'join', 'params': {'return_mode': 'Match flag', 'output': 'On roster', 'no_match_text': 'Custom text', 'no_match_custom': 'No'},
                'references': [{'alias': 'R', 'left': ['Key'], 'right': ['Key'], 'values': []}]}
        self.assertEqual(execute(main, [flag], {'R': ref})['On roster'].tolist(), ['No', 'Match'])

    def test_fill_from_another_table_fills_no_match(self):
        main = pd.DataFrame({'Key': ['a', 'b', 'c'], 'Major': ['CHEM', 'No match', '']})
        ref = pd.DataFrame({'Key': ['a', 'b', 'c'], 'M': ['X', 'BIO', 'ART']})
        step = {'operation': 'update', 'params': {'mode': 'Fill blanks and No match'},
                'references': [{'alias': 'R', 'left': ['Key'], 'right': ['Key'], 'destinations': {'M': 'Major'}}]}
        self.assertEqual(execute(main, [step], {'R': ref}).Major.tolist(), ['CHEM', 'BIO', 'ART'])
        step['params']['mode'] = 'Fill blanks'
        self.assertEqual(execute(main, [step], {'R': ref}).Major.tolist(), ['CHEM', 'No match', 'ART'])

    def test_combine_fills_no_match(self):
        main = pd.DataFrame({'A': ['x1', 'x2', 'x3'], 'Target': ['keep', 'No match', '']})
        step = {'operation': 'combine', 'columns': ['A'], 'params': {'method': 'First nonblank', 'output': 'Target', 'write_mode': 'Fill blanks and No match'}}
        self.assertEqual(execute(main, [step]).Target.tolist(), ['keep', 'x2', 'x3'])

    def test_fill_down_can_treat_no_match_as_a_gap(self):
        main = pd.DataFrame({'G': ['Fall', 'No match', '', 'Spring', '#N/A']})
        step = {'operation': 'fill_down', 'columns': ['G'], 'params': {'also_no_match': True}}
        self.assertEqual(execute(main, [step]).G.tolist(), ['Fall', 'Fall', 'Fall', 'Spring', 'Spring'])
        step['params'] = {}
        self.assertEqual(execute(main, [step]).G.tolist(), ['Fall', 'No match', 'No match', 'Spring', '#N/A'])


if __name__ == '__main__':
    unittest.main()
