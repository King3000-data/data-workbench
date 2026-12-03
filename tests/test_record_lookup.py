from copy import deepcopy
import unittest
import pandas as pd
from workbench.core.operations import apply_step,execute
from workbench.core.recipes import bind_recipe,input_fields
from workbench.core.schema import rebind_steps
from workbench.core.files import data_only

class RecordLookupTests(unittest.TestCase):
    def ref(self,alias='Roster',mapping=None,value='ID'):
        mapping=mapping or {'name':['Name'],'email':['Email'],'id':['ID']}
        return {'alias':alias,'record_mapping':mapping,'right':list(dict.fromkeys(c for fields in mapping.values() for c in fields)),'left':[],'values':[value]}
    def step(self,mapping=None,refs=None,**params):return {'operation':'lookup_records','columns':[],'params':{'record_mapping':mapping or {'name':['Name'],'email':['Email'],'service':['Service'],'id':['ID']},'output':'Found',**params},'references':refs or [self.ref()]}
    def main(self,**fields):return pd.DataFrame({'Name':[''],'Email':[''],'Service':[''],'ID':[''],**fields})
    def roster(self,**fields):return pd.DataFrame({'Name':['Morgan, Alex'],'Email':['alex@example.edu'],'ID':['L12345678'],**fields})
    def run_lookup(self,frame,step=None,refs=None):return execute(frame,[step or self.step()],refs or {'Roster':self.roster()})
    def test_service_name_fallback_even_when_an_unmatched_email_is_present(self):
        frame=self.main(Email=['other@example.edu'],Service=['In-Person Returning Client Appointment - Alex Morgan']);out=self.run_lookup(frame);self.assertEqual(out.Found.tolist(),['L12345678']);self.assertEqual(frame.Service.iloc[0],'In-Person Returning Client Appointment - Alex Morgan')
    def test_supplied_service_examples_ignore_prefix_case_and_name_order(self):
        names=['Pat Rivera','Alex Morgan','Sam Ortiz','Chris Lane','robin hale','robin hale','Jordan Vale-Cruz','Taylor Brooks','Casey Reed','drew parker'];prefixes=['In-Person Returning Client Appointment','In-Person Returning Client Appointment','Business Services In-Person Returning Client Appt','Business Services In-Person Returning Client Appt','Canceled: In-Person Returning Client Appt','Virtual Returning Client Appt','In-Person Returning Client Appt','In-Person Returning Client Appt','In-Person Returning Client Appt','In-Person Returning Client Appt'];ids=['L'+str(12345670+i) for i in range(len(names))];ids[5]=ids[4]
        frame=pd.DataFrame({'Service':[a+' - '+b for a,b in zip(prefixes,names)]});roster=pd.DataFrame({'Name':[name.rsplit(' ',1)[1].upper()+', '+name.rsplit(' ',1)[0].upper() for name in names],'ID':ids});step=self.step({'service':['Service']},[self.ref(mapping={'name':['Name'],'id':['ID']})]);self.assertEqual(self.run_lookup(frame,step,{'Roster':roster}).Found.tolist(),ids)
    def test_any_mapped_email_can_match_any_mapped_reference_email(self):
        frame=self.main(Email=['no@example.edu'],Alt=['ALEX@EXAMPLE.EDU']);step=self.step({'email':['Email','Alt']});self.assertEqual(self.run_lookup(frame,step).Found.tolist(),['L12345678'])
    def test_lnumbers_are_matching_keys_not_just_fallback_outputs(self):
        step=self.step({'id':['ID']},[self.ref(mapping={'id':['ID']},value='Department')]);out=self.run_lookup(self.main(ID=['L12345678']),step,{'Roster':self.roster(Department=['Science'])});self.assertEqual(out.Found.tolist(),['Science'])
    def test_return_any_reference_value_without_reference_id(self):
        step=self.step({'name':['Name']},[self.ref(mapping={'name':['Name']},value='Email')]);out=self.run_lookup(self.main(Name=['ALEX MORGAN']),step,{'Roster':self.roster().drop(columns='ID')});self.assertEqual(out.Found.tolist(),['alex@example.edu'])
    def test_multiple_reference_files_have_independent_mappings_and_returns(self):
        a=pd.DataFrame({'Name':['Person A'],'Mail':['a@example.edu'],'Code':['L12345678']});b=pd.DataFrame({'Full':['Person B'],'Email':['b@example.edu'],'Number':['L23456789']});frame=pd.DataFrame({'Email':['a@example.edu','b@example.edu']});step=self.step({'email':['Email']},[self.ref('One',{'email':['Mail'],'id':['Code']},'Code'),self.ref('Two',{'email':['Email'],'id':['Number']},'Number')]);self.assertEqual(self.run_lookup(frame,step,{'One':a,'Two':b}).Found.tolist(),['L12345678','L23456789'])
    def test_conflicting_same_name_ids_do_not_choose_first_even_if_returned_value_agrees(self):
        roster=pd.DataFrame({'Name':['Alex Morgan','MORGAN, ALEX'],'ID':['L12345678','L23456789'],'Dept':['Science','Science']});step=self.step({'name':['Name']},[self.ref(mapping={'name':['Name'],'id':['ID']},value='Dept')]);out=self.run_lookup(self.main(Name=['alex morgan']),step,{'Roster':roster});self.assertEqual(out.Found.iloc[0],'No match');self.assertIn('AMBIGUOUS',str(out[out.attrs['workbench_review_columns'][0]].iloc[0]))
    def test_conflicting_id_and_email_evidence_is_not_silently_overridden(self):
        roster=pd.DataFrame({'Name':['A','B'],'Email':['a@example.edu','b@example.edu'],'ID':['L12345678','L23456789']});out=self.run_lookup(self.main(ID=['L12345678'],Email=['b@example.edu']),refs={'Roster':roster});self.assertEqual(out.Found.iloc[0],'No match')
    def test_duplicate_corroboration_is_safe_when_same_id_and_return_agree(self):
        roster=pd.concat([self.roster(),self.roster()],ignore_index=True);self.assertEqual(self.run_lookup(self.main(Name=['Alex Morgan']),refs={'Roster':roster}).Found.iloc[0],'L12345678')
    def test_blank_and_no_match_do_not_resolve_to_reference_sentinels(self):
        out=self.run_lookup(self.main(Name=['No match']),refs={'Roster':self.roster(Name=['No match'])});self.assertEqual(out.Found.iloc[0],'No match')
    def test_name_order_case_middle_and_hyphen_options(self):
        frame=self.main(Name=['Alex R Morgan']);self.assertEqual(self.run_lookup(frame).Found.iloc[0],'L12345678');self.assertEqual(self.run_lookup(frame,self.step(first_last=False)).Found.iloc[0],'No match')
    def test_separate_first_middle_last_mappings(self):
        frame=pd.DataFrame({'First':['Alex'],'Last':['Morgan']});self.assertEqual(self.run_lookup(frame,self.step({'first':['First'],'last':['Last']})).Found.iloc[0],'L12345678')
    def test_explicit_cancelled_rule_and_service_fallback_switch(self):
        frame=self.main(Service=['Canceled: Virtual Appointment - Alex Morgan']);self.assertEqual(self.run_lookup(frame).Found.iloc[0],'L12345678');self.assertEqual(self.run_lookup(frame,self.step(cancelled_delete=True)).Found.iloc[0],'DELETE');self.assertEqual(self.run_lookup(frame,self.step(service_fallback=False)).Found.iloc[0],'No match')
    def test_scan_embedded_email_and_prefixed_ids_across_all_columns(self):
        frame=pd.DataFrame({'Notes':['JSON L12345678: complete']});step=self.step({'service':[]},scan_all=True);self.assertEqual(self.run_lookup(frame,step).Found.iloc[0],'L12345678')
    def test_scan_does_not_read_diagnostic_columns(self):
        frame=self.main();frame['Hidden']='L12345678';frame.attrs['workbench_review_columns']=['Hidden'];self.assertEqual(self.run_lookup(frame,self.step(scan_all=True)).Found.iloc[0],'No match')
    def test_scoped_output_and_source_input_protection(self):
        frame=pd.concat([self.main(Name=['Alex Morgan'])]*2,ignore_index=True);step=self.step();out=execute(frame,[step],{'Roster':self.roster()},rows=[1]);self.assertEqual(out.Found.tolist(),['','L12345678']);self.assertEqual(list(data_only(out)),['Name','Email','Service','ID','Found'])
        step['params'].update(output='Name',replace=True)
        with self.assertRaisesRegex(ValueError,'source columns'):self.run_lookup(frame,step)
    def test_recipe_rebinding_and_reference_schema_rename(self):
        step=self.step();recipe={'name':'Reusable','steps':[step]};self.assertTrue({'Name','Email','Service','ID'}<=set(input_fields(recipe['steps'])));bound=bind_recipe(recipe,{'Name':'Customer','Email':'Mail','Service':'Appt','ID':'Number'});self.assertEqual(bound['steps'][0]['params']['record_mapping']['name'],['Customer']);changed=rebind_steps([step],{'Name':'Full','ID':'Number'},reference='Roster');self.assertEqual(changed[0]['references'][0]['record_mapping']['name'],['Full']);self.assertEqual(changed[0]['references'][0]['values'],['Number'])
    def test_invalid_or_missing_mappings_fail_before_writing(self):
        step=self.step();step['params']['record_mapping']={'name':['Missing']}
        with self.assertRaises(ValueError):self.run_lookup(self.main(),step)
        step=self.step();step['references'][0]['values']=['Missing']
        with self.assertRaises(ValueError):self.run_lookup(self.main(),step)

    def test_invalid_mapped_lnumber_return_is_not_returned_as_an_identity(self):
        out=self.run_lookup(self.main(Name=['Alex Morgan']),refs={'Roster':self.roster(ID=['INVALID'])});self.assertEqual(out.Found.iloc[0],'No match')
