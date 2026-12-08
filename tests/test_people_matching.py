"""Find person & return: typed IDs checked against names, conflicts explained, IDs not on the list, and the
Fix shifted rows tool. All rows are made up."""
import unittest
import pandas as pd
from workbench.core.operations import execute
from workbench.core import realign


def ref(mapping=None, value='ID'):
    mapping = mapping or {'id': ['ID'], 'email': ['Email'], 'name': ['Name']}
    return {'alias': 'Roster', 'record_mapping': mapping, 'right': [], 'left': [], 'values': [value]}


def step(mapping=None, **params):
    mapping = mapping or {'id': ['Typed'], 'email': ['Mail'], 'name': ['Who']}
    return {'operation': 'lookup_records', 'columns': [], 'params': {'record_mapping': mapping, 'output': 'Found', **params}, 'references': [ref()]}


ROSTER = pd.DataFrame({'ID': ['L10000001', 'L10000002', 'L10000003', 'L10000004'],
                       'Name': ['Rivera, Pat Ann', 'Lane, Chris', 'Lane, Robin', 'Ortiz, Sam'],
                       'Email': ['prive1@example.edu', 'clane2@example.edu', 'rlane3@example.edu', 'sortiz4@example.edu']})


def run(rows, **params):
    frame = pd.DataFrame(rows, columns=['Typed', 'Mail', 'Who'])
    out = execute(frame, [step(**params)], {'Roster': ROSTER})
    review = [c for c in out.attrs['workbench_review_columns'] if c.startswith('Found')][0]
    return out.Found.tolist(), out[review].tolist()


class PeopleMatchingTests(unittest.TestCase):
    def test_typed_id_wins_when_its_name_agrees_and_the_email_is_someone_elses(self):
        found, notes = run([['L10000002', 'rlane3@example.edu', 'Chris Lane']])
        self.assertEqual(found, ['L10000002'])
        self.assertIn('name agrees', notes[0])

    def test_conflict_is_flagged_with_who_each_clue_points_to(self):
        found, notes = run([['L10000004', 'clane2@example.edu', 'Chris Lane']])
        self.assertEqual(found, ['No match'])
        self.assertTrue(notes[0].startswith('CHECK CONFLICT'))
        self.assertIn('L10000004', notes[0])
        self.assertIn('L10000002', notes[0])

    def test_conflict_rule_keep_typed_id(self):
        found, notes = run([['L10000004', 'clane2@example.edu', 'Chris Lane']], conflict_rule='Use the typed ID')
        self.assertEqual(found, ['L10000004'])
        self.assertIn('kept the typed ID', notes[0])

    def test_conflict_rule_best_name_match(self):
        found, _ = run([['L10000004', 'clane2@example.edu', 'Chris Lane']], conflict_rule='Use the best name match')
        self.assertEqual(found, ['L10000002'])

    def test_sibling_with_same_last_name_does_not_beat_the_typed_id(self):
        found, _ = run([['L10000003', 'clane2@example.edu', 'Robin Lane']])
        self.assertEqual(found, ['L10000003'])

    def test_well_formed_id_not_on_the_list_is_kept_and_flagged(self):
        found, notes = run([['L19999999', '', '']])
        self.assertEqual(found, ['L19999999'])
        self.assertTrue(notes[0].startswith('CHECK LIST'))
        found, _ = run([['L19999999', '', '']], keep_unlisted_ids=False)
        self.assertEqual(found, ['No match'])

    def test_unlisted_typed_id_is_mentioned_when_the_email_finds_the_person(self):
        found, notes = run([['L19999999', 'sortiz4@example.edu', 'Sam Ortiz']])
        self.assertEqual(found, ['L10000004'])
        self.assertIn('L19999999 is not on the list', notes[0])

    def test_id_whose_name_does_not_match_is_returned_but_flagged(self):
        found, notes = run([['L10000004', '', 'Jordan Vale']])
        self.assertEqual(found, ['L10000004'])
        self.assertTrue(notes[0].startswith('CHECK NAME'))

    def test_bare_digits_typed_without_the_letter_still_match(self):
        found, notes = run([['10000001', '', 'Pat Rivera']])
        self.assertEqual(found, ['L10000001'])
        self.assertFalse(notes[0].startswith('CHECK'))

    def test_middle_name_breaks_a_tie_between_two_people_with_the_same_name(self):
        roster = pd.DataFrame({'ID': ['L30000001', 'L30000002'], 'Name': ['Hale, Drew Ann', 'Hale, Drew Lee'], 'Email': ['', '']})
        frame = pd.DataFrame({'Typed': [''], 'Mail': [''], 'Who': ['Drew Lee Hale']})
        out = execute(frame, [step()], {'Roster': roster})
        self.assertEqual(out.Found.tolist(), ['L30000002'])
        frame = pd.DataFrame({'Typed': [''], 'Mail': [''], 'Who': ['Drew Hale']})
        self.assertEqual(execute(frame, [step()], {'Roster': roster}).Found.tolist(), ['No match'])

    def test_list_row_with_no_id_is_not_a_rival(self):
        roster = pd.concat([ROSTER, pd.DataFrame({'ID': [''], 'Name': ['Somebody Else'], 'Email': ['sortiz4@example.edu']})], ignore_index=True)
        frame = pd.DataFrame({'Typed': ['L10000004'], 'Mail': ['sortiz4@example.edu'], 'Who': ['Sam Ortiz']})
        self.assertEqual(execute(frame, [step()], {'Roster': roster}).Found.tolist(), ['L10000004'])


def bookings(n=40, shifted=(5, 17, 29)):
    rows = []
    for i in range(n):
        row = [f'{10 + i % 2}/{1 + i % 28}/2026 {9 + i % 7}:30', f'Person {chr(65 + i % 26)} Test', f'p{i}@example.edu',
               f'409555{i:04d}', '', 'Advisor One', f'Advising Visit - Person {chr(65 + i % 26)} Test', '30', '0', '1', 'FALSE',
               '{"ID#": "L1000%04d"}' % i, 'Single', f'BK{i:06d}']
        if i in shifted:   # an extra blank after the name pushes everything one column right; the last cell falls off
            row = row[:2] + [''] + row[2:-1]
        rows.append(row)
    return pd.DataFrame(rows, columns=['When', 'Name', 'Email', 'Phone', 'Address', 'Staff', 'Service', 'Minutes', 'Price',
                                       'Count', 'Texts', 'Fields', 'Type', 'Booking'])


class ShiftedRowTests(unittest.TestCase):
    def test_finds_exactly_the_shifted_rows_and_moves_them_back(self):
        frame = bookings()
        out, moved = realign.realign_rows(frame)
        self.assertEqual(moved, 3)
        clean = bookings(shifted=())
        for i in (5, 17, 29):
            self.assertEqual(out.loc[i, 'Email'], clean.loc[i, 'Email'])
            self.assertEqual(out.loc[i, 'Fields'], clean.loc[i, 'Fields'])
            self.assertEqual(out.loc[i, 'Booking'], '')   # that cell was never in the file
        self.assertTrue(out.iloc[:, :-1].drop(index=[5, 17, 29]).equals(frame.drop(index=[5, 17, 29])))

    def test_clean_table_is_left_alone(self):
        out, moved = realign.realign_rows(bookings(shifted=()))
        self.assertEqual(moved, 0)

    def test_never_drops_a_filled_cell(self):
        frame = bookings()
        frame.loc[5, 'Email'] = 'not blank'   # the extra cell holds something: moving would lose it
        before = sorted(v for v in frame.loc[5] if v)
        out, _ = realign.realign_rows(frame)
        self.assertEqual(sorted(v for v in out.loc[5, frame.columns] if v), before)

    def test_tool_runs_from_steps_and_notes_each_row(self):
        out = execute(bookings(), [{'operation': 'realign_rows', 'columns': [], 'params': {}}], {})
        review = [c for c in out.attrs['workbench_review_columns'] if c.startswith('Shifted rows')][0]
        self.assertEqual((out[review] != '').sum(), 3)
        self.assertIn('1 column left', out[review].iloc[5])


if __name__ == '__main__':
    unittest.main()
