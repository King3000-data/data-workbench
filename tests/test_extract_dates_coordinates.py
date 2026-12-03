import unittest
import pandas as pd
from workbench.core.operations import apply_step
from workbench.core.formulas import FUNCTIONS
from workbench.core.function_catalog import FUNCTION_HELP
from workbench.core.coordinates import column_letter
from workbench.core.files import data_only

class ExtractionDatesCoordinatesTests(unittest.TestCase):
    def extract(self,values,**params):return apply_step(pd.DataFrame({'Notes':values}),{'operation':'extract_values','columns':['Notes'],'params':{'output':'Found',**params}})
    def date(self,values,**params):return apply_step(pd.DataFrame({'Date':values}),{'operation':'date','columns':['Date'],'params':params})
    def test_messy_emails_html_plus_multiple_and_duplicates(self):
        out=self.extract(['Contact <ANA+work@example.edu>; backup b@example.edu, ANA+work@example.edu','Email: ana&#64;example.edu']);self.assertEqual(out.Found.tolist(),['ana+work@example.edu; b@example.edu','ana@example.edu'])
    def test_obfuscated_and_spaced_email_repairs_are_explicit(self):
        text='ana [at] example [dot] edu';self.assertEqual(self.extract([text]).Found.iloc[0],'No match');self.assertEqual(self.extract([text],deobfuscate=True).Found.iloc[0],'ana@example.edu');self.assertEqual(self.extract(['ana @ example . edu'],repair_spacing=True).Found.iloc[0],'ana@example.edu')
    def test_extract_first_last_and_separator(self):
        value=['a@example.edu; b@example.edu'];self.assertEqual(self.extract(value,take='First').Found.iloc[0],'a@example.edu');self.assertEqual(self.extract(value,take='Last').Found.iloc[0],'b@example.edu');self.assertEqual(self.extract(value,separator=' | ').Found.iloc[0],'a@example.edu | b@example.edu')
    def test_phone_url_id_and_custom_capture(self):
        self.assertEqual(self.extract(['Call 409-555-1234 now'],mode='Phone numbers').Found.iloc[0],'(409) 555-1234');self.assertEqual(self.extract(['Visit https://example.edu/path.'],mode='URLs').Found.iloc[0],'https://example.edu/path');self.assertEqual(self.extract(['https://example.edu/A https://example.edu/a'],mode='URLs').Found.iloc[0],'https://example.edu/A; https://example.edu/a');self.assertEqual(self.extract(['L12345678'],mode='LNumbers').Found.iloc[0],'L12345678');self.assertEqual(self.extract(['Code: abc-123; done'],mode='Regular expression',pattern=r'Code: ([^;]+)').Found.iloc[0],'abc-123')
    def test_typed_mode_source_conditions_and_multiple_inputs(self):
        self.assertEqual(self.extract(['Canceled: a@example.edu'],excluded_text='canceled|cancelled').Found.iloc[0],'No match');frame=pd.DataFrame({'A':['a@example.edu'],'B':['b@example.edu']});out=apply_step(frame,{'operation':'extract_values','columns':['A','B'],'params':{'output':'Result'}});self.assertEqual(out.Result.iloc[0],'a@example.edu; b@example.edu');self.assertEqual(list(data_only(out)),['A','B','Result'])
    def test_generic_extraction_does_not_replace_source(self):
        with self.assertRaisesRegex(ValueError,'source columns'):self.extract(['a@example.edu'],output='Notes',replace=True)
    def test_parse_dates_keeps_invalid_and_time_by_default(self):
        out=self.date(['10/29/2026 09:30','2026-10-30','not a date','']);self.assertEqual(out.Date.tolist(),['2026-10-29 09:30:00','2026-10-30','not a date','']);self.assertTrue(any('kept original' in v for v in out[out.attrs['workbench_review_columns'][0]]))
    def test_date_explicit_format_retains_nonmatching_source(self):self.assertEqual(self.date(['29/10/2026','10/29/2026'],format='%d/%m/%Y').Date.tolist(),['2026-10-29','10/29/2026'])
    def test_blank_invalid_and_remove_times_require_explicit_settings(self):self.assertEqual(self.date(['bad','2026-10-29 09:30'],on_invalid='Blank invalid values',remove_time=True).Date.tolist(),['','2026-10-29'])
    def test_excel_friendly_format_alias_and_invalid_pattern(self):
        self.assertEqual(self.date(['10/29/2026'],format='MM/DD/YYYY').Date.iloc[0],'2026-10-29')
        with self.assertRaises(ValueError):self.date(['10/29/2026'],format='garbage')
    def test_excel_coordinates_and_complete_function_help(self):
        self.assertEqual([column_letter(i) for i in [0,25,26,51,52,701]],['A','Z','AA','AZ','BA','ZZ']);self.assertEqual(set(FUNCTION_HELP),FUNCTIONS);self.assertTrue(all(syntax and description for syntax,description in FUNCTION_HELP.values()))

    def test_custom_capture_can_return_all_distinct_occurrences(self):
        self.assertEqual(self.extract(['Code: ABC; Code: DEF; Code: ABC;'],mode='Regular expression',pattern=r'Code: ([A-Z]+)').Found.iloc[0],'ABC; DEF');self.assertEqual(self.extract(['Code: ABC; Code: abc;'],mode='Regular expression',pattern=r'Code: (\w+)',ignore_case=False).Found.iloc[0],'ABC; abc')
