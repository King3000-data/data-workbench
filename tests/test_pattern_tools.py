import unittest
import pandas as pd
from workbench.core.operations import apply_step
from workbench.core.pattern_tools import profile,recognized,kind_of
from workbench.core.recipes import bind_recipe,input_fields
from workbench.core.files import data_only

class PatternToolsTests(unittest.TestCase):
    def step(self,columns=None,**params):return {'operation':'route_values','columns':columns or ['Phone'],'params':{'route_destinations':{'Email':'Extracted Email','Phone':'Extracted Phone','LNumber':'Extracted LNumber'},**params}}
    def test_detects_mixed_types_and_format_variations(self):
        frame=pd.DataFrame({'Phone':['4095551234','(409) 555-1234','ana@example.edu','Jane Smith']});groups,expected=profile(frame,['Phone']);self.assertEqual({g['kind'] for g in groups},{'Phone','Email','Possible name'});self.assertEqual(sum(g['count'] for g in groups),4);self.assertEqual(len([g for g in groups if g['kind']=='Phone']),2)
    def test_prefixed_id_is_recognized_but_bare_eight_digits_need_review(self):
        self.assertEqual(kind_of('L12345678'),'LNumber');self.assertEqual(kind_of('20261030'),'8-digit ID candidate (review)');self.assertEqual(recognized('20261030')['LNumber'],[])
    def test_profile_creates_report_metadata_without_data_columns(self):
        frame=pd.DataFrame({'Phone':['4095551234']*3+['ana@example.edu']});out=apply_step(frame,{'operation':'profile','columns':['Phone'],'params':{}});pd.testing.assert_frame_equal(data_only(out),frame);self.assertIn('workbench_pattern_profile',out.attrs);self.assertTrue(any('CHECK' in v for v in out[out.attrs['workbench_review_columns'][0]]))
    def test_separate_output_columns_keep_source_and_names_require_explicit_choice(self):
        frame=pd.DataFrame({'Phone':['ana@example.edu','Jane Smith','4095551234','L12345678']});out=apply_step(frame,self.step());self.assertEqual(out.Phone.tolist(),frame.Phone.tolist());self.assertEqual(out['Extracted Email'].tolist(),['ana@example.edu','No match','No match','No match']);self.assertNotIn('Possible name',out);self.assertEqual(out['Extracted Phone'].iloc[2],'(409) 555-1234');self.assertEqual(out['Extracted LNumber'].iloc[3],'L12345678')
    def test_fill_only_blank_destinations_never_overwrites_populated_cells(self):
        frame=pd.DataFrame({'Phone':['ANA@EXAMPLE.EDU','other@example.edu'],'Email':['','existing@example.edu']});out=apply_step(frame,self.step(route_destinations={'Email':'Email'},routing_mode='Fill blank destinations'));self.assertEqual(out.Email.tolist(),['ana@example.edu','existing@example.edu']);self.assertEqual(out.Phone.tolist(),frame.Phone.tolist())
    def test_conflicts_do_not_choose_first_or_overwrite_blank_target(self):
        frame=pd.DataFrame({'Phone':['ana@example.edu'],'Other':['other@example.edu'],'Email':['']});out=apply_step(frame,self.step(['Phone','Other'],route_destinations={'Email':'Email'},routing_mode='Fill blank destinations'));self.assertEqual(out.Email.iloc[0],'');self.assertIn('CONFLICT',out[out.attrs['workbench_review_columns'][0]].iloc[0])
    def test_explicit_possible_name_destination(self):
        frame=pd.DataFrame({'Phone':['Jane Smith']});out=apply_step(frame,self.step(route_destinations={'Possible name':'Candidate name'}));self.assertEqual(out['Candidate name'].iloc[0],'Jane Smith');self.assertIn('POSSIBLE NAME',out[out.attrs['workbench_review_columns'][0]].iloc[0])
    def test_embedded_email_and_id_are_separately_routed(self):
        frame=pd.DataFrame({'Phone':['Student L12345678 email ana@example.edu']});out=apply_step(frame,self.step());self.assertEqual(out['Extracted Email'].iloc[0],'ana@example.edu');self.assertEqual(out['Extracted LNumber'].iloc[0],'L12345678')
    def test_existing_new_output_and_duplicate_destinations_are_rejected(self):
        frame=pd.DataFrame({'Phone':['4095551234'],'Existing':['old']})
        for destinations in [{'Phone':'Existing'},{'Phone':'Same','Email':'Same'}]:
            with self.assertRaises(ValueError):apply_step(frame,self.step(route_destinations=destinations))
        self.assertEqual(frame.Existing.iloc[0],'old')
    def test_no_match_blank_and_selected_rows_are_explicit(self):
        frame=pd.DataFrame({'Phone':['ana@example.edu','other@example.edu'],'Email':['No match','']});step=self.step(route_destinations={'Email':'Email'},routing_mode='Fill blank destinations');out=apply_step(frame,step,rows=[0]);self.assertEqual(out.Email.tolist(),['ana@example.edu','']);step['params']['no_match_blank']=False;self.assertEqual(apply_step(frame,step).Email.iloc[0],'No match')
    def test_saved_fill_destinations_map_to_new_files(self):
        step=self.step(route_destinations={'Email':'Email'},routing_mode='Fill blank destinations',existing_destinations=['Email'],outputs=['Email']);self.assertEqual(input_fields([step]),['Phone','Email']);bound=bind_recipe({'name':'Fix shifted emails','steps':[step]},{'Phone':'Mobile','Email':'Campus email'});self.assertEqual(bound['steps'][0]['params']['route_destinations'],{'Email':'Campus email'})
