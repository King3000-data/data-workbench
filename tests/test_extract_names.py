import unittest
import pandas as pd
from workbench.core.operations import apply_step
from workbench.core.recipes import bind_recipe,input_fields
from workbench.core.files import data_only

class ExtractNamesTests(unittest.TestCase):
    def step(self,**params):return {'operation':'extract_names','columns':['Service'],'params':{'output':'Extracted name',**params}}
    def run_extract(self,values,**params):return apply_step(pd.DataFrame({'Service':values}),self.step(**params))['Extracted name'].tolist()
    def test_service_default_keeps_name_spelling_after_space_dash_space(self):self.assertEqual(self.run_extract(['Appointment - Alex Morgan','Canceled: Appointment - robin hale','Virtual - Jordan Vale-Cruz']),['Alex Morgan','robin hale','Jordan Vale-Cruz'])
    def test_first_and_last_delimiter_are_explicit(self):
        self.assertEqual(self.run_extract(['Area - Appointment - Alex Morgan']),['Alex Morgan']);self.assertEqual(self.run_extract(['Area - Appointment - Alex Morgan'],occurrence='First'),['Appointment - Alex Morgan'])
    def test_before_delimiter(self):self.assertEqual(self.run_extract(['Alex Morgan | Appointment'],mode='Before delimiter',delimiter=' | '),['Alex Morgan'])
    def test_between_labels(self):self.assertEqual(self.run_extract(['Name: Alex Morgan; Email: a@example.edu'],mode='Between delimiters',delimiter='Name: ',end_delimiter=';'),['Alex Morgan'])
    def test_capture_pattern_and_named_group(self):self.assertEqual(self.run_extract(['Student = Alex Morgan [active]'],mode='Regular expression',pattern=r'Student = (?P<name>[^\[]+)'),['Alex Morgan'])
    def test_requires_delimiter_and_two_parts_by_default(self):self.assertEqual(self.run_extract(['No delimiter here','Appointment - Alex','Appointment - L12345678']),['No match','No match','No match'])
    def test_single_part_can_be_explicitly_allowed(self):self.assertEqual(self.run_extract(['Appointment - Ana'],two_parts=False),['Ana'])
    def test_required_and_excluded_source_conditions(self):self.assertEqual(self.run_extract(['Virtual - Alex Morgan','Canceled: Virtual - Robin Hale','In-Person - Jane Smith'],required_text='virtual',excluded_text='canceled|cancelled'),['Alex Morgan','No match','No match'])
    def test_blank_condition_and_keep_existing_value(self):
        frame=pd.DataFrame({'Service':['Appointment - Alex Morgan','Appointment - Robin Hale'],'Name':['Existing Name','']});out=apply_step(frame,self.step(when_blank='Name',otherwise='Keep condition column value'));self.assertEqual(out['Extracted name'].tolist(),['Existing Name','Robin Hale']);self.assertEqual(frame.Name.tolist(),['Existing Name','']);self.assertEqual(list(data_only(out)),['Service','Name','Extracted name'])
    def test_missing_closing_delimiter_is_no_match(self):self.assertEqual(self.run_extract(['Name: Alex Morgan'],mode='Between delimiters',delimiter='Name: ',end_delimiter=';'),['No match'])
    def test_invalid_settings_fail_before_modification(self):
        for settings in [dict(delimiter=''),dict(mode='Regular expression',pattern='['),dict(mode='Regular expression',pattern='Name'),dict(when_blank='Missing')]:
            with self.assertRaises(ValueError):self.run_extract(['Name: Alex Morgan'],**settings)
    def test_scoped_extraction_and_input_guard(self):
        frame=pd.DataFrame({'Service':['A - Alex Morgan','B - Jane Smith']});out=apply_step(frame,self.step(),rows=[1]);self.assertEqual(out['Extracted name'].tolist(),['','Jane Smith'])
        with self.assertRaisesRegex(ValueError,'source columns'):apply_step(frame,self.step(output='Service',replace=True))
    def test_blank_condition_recipe_maps_as_a_field(self):
        recipe={'name':'Extract only blanks','steps':[self.step(when_blank='Name')]};self.assertEqual(input_fields(recipe['steps']),['Service','Name']);mapped=bind_recipe(recipe,{'Service':'Appt','Name':'Customer'});self.assertEqual(mapped['steps'][0]['params']['when_blank'],'Customer')
