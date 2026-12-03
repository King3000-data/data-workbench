"""Migrated general tools: safe outputs, scope, schema binding and replay."""
from copy import deepcopy
import unittest
import pandas as pd
from workbench.core.operations import TOOLS,apply_step,execute
from workbench.core.recipes import input_fields,bind_recipe
from workbench.core.schema import rebind_steps
from workbench.core import registry
from workbench.core.files import data_only

class ExtendedToolTests(unittest.TestCase):
    def step(self,op,cols=(),**params):return {'operation':op,'columns':list(cols),'params':params}
    def test_registry_lists_every_current_tool_once(self):
        listed=[t['id'] for t in registry.builtin_tools()];self.assertEqual(len(listed),len(set(listed)))
        self.assertEqual(set(listed),set(TOOLS.values())-set(registry.LEGACY))
        groups={g for g,_,_ in registry.GROUPS}
        for tool in registry.builtin_tools():
            self.assertIn(tool['group'],groups);self.assertTrue(tool['description']);self.assertIn('example',tool,tool['id'])
            for p in tool['params']:
                self.assertIn(p['type'],{'text','number','bool','choice','column','columns','list','pairs','mapping','mapping_names','condition','formula','column_or_new'},(tool['id'],p))
                if p['type']=='choice':self.assertIn(p['default'],p['choices'],(tool['id'],p['key']))
    def test_both_full_name_orders_have_named_outputs_and_hidden_review(self):
        frame=pd.DataFrame({'Name':['King, Jared Michael','Smith, Jane']});s=self.step('name_order',['Name'],output='Display name',order='First Middle Last');out=apply_step(frame,s);self.assertEqual(out['Display name'].tolist(),['Jared Michael King','Jane Smith']);self.assertEqual(list(data_only(out)),['Name','Display name']);self.assertEqual(list(frame),['Name'])
        out=apply_step(out,self.step('name_order',['Display name'],output='Surname first'));self.assertEqual(out['Surname first'].iloc[0],'King, Jared Michael');self.assertTrue(any('assumed' in str(v) for c in out.attrs['workbench_review_columns'] for v in out[c]))
    def test_separate_name_parts_preserve_compound_surnames(self):
        frame=pd.DataFrame({'Given':['Ana'],'Middle':['Maria'],'Family':['de la Cruz']});s=self.step('name_order',output='Full name',name_source='Separate name columns',first='Given',middle='Middle',last='Family');out=apply_step(frame,s);self.assertEqual(out['Full name'].iloc[0],'de la Cruz, Ana Maria')
    def test_name_order_requires_distinct_mappings_and_explicit_overwrite(self):
        frame=pd.DataFrame({'Name':['Joe Smith']})
        with self.assertRaisesRegex(ValueError,'source columns'):apply_step(frame,self.step('name_order',['Name'],output='Name',replace=False))
        with self.assertRaisesRegex(ValueError,'different columns'):apply_step(frame,self.step('name_order',output='New',name_source='Separate name columns',first='Name',last='Name'))
    def test_suffix_and_ambiguous_name_retained_for_review(self):
        out=apply_step(pd.DataFrame({'Name':['John Smith Jr.']}),self.step('name_order',['Name'],output='Ordered'));self.assertEqual(out.Ordered.iloc[0],'John Smith Jr.');self.assertIn('CHECK',out[out.attrs['workbench_review_columns'][0]].iloc[0])
    def test_name_order_selected_rows_only(self):
        out=apply_step(pd.DataFrame({'Name':['King, Jared','Smith, Jane']}),self.step('name_order',['Name'],output='Given first',order='First Middle Last'),rows=[1]);self.assertEqual(out['Given first'].iloc[1],'Jane Smith');self.assertEqual(out['Given first'].iloc[0],'')
    def test_punctuation_preserves_internal_apostrophes(self):
        out=apply_step(pd.DataFrame({'Name':["Na’ry’ O'Neil",'Jean-Luc']}),self.step('punctuation',['Name']));self.assertEqual(out.Name.tolist(),["Na’ry O'Neil",'Jean-Luc']);self.assertEqual(list(data_only(out)),['Name'])
    def test_case_option_can_preserve_internal_capitals(self):
        out=apply_step(pd.DataFrame({'Name':['jared McDonald']}),self.step('proper',['Name'],lower_remaining=False));self.assertEqual(out.Name.iloc[0],'Jared McDonald')
    def test_repair_explicit_encoding_and_custom_replacements(self):
        original='José'.encode('utf-8').decode('latin1');out=apply_step(pd.DataFrame({'Name':[original]}),self.step('repair',['Name'],misdecoded_as='latin1',intended='utf-8',replacements=[['José','Jose']]));self.assertEqual(out.Name.iloc[0],'Jose');self.assertTrue(any('Explicit encoding' in str(v) for c in out.attrs['workbench_review_columns'] for v in out[c]))
    def test_phone_id_email_cleanup_share_existing_rules(self):
        frame=pd.DataFrame({'Phone':['+1 (409) 555-1234 x42','123'],'ID':[' l20O12345 ','bad'],'Email':[' A@EXAMPLE.EDU ','']});out=execute(frame,[self.step('phone',['Phone']),self.step('normalize_id',['ID']),self.step('clean_email',['Email'])]);self.assertEqual(out.Phone.tolist(),['(409) 555-1234 ext. 42','INVALID PHONE']);self.assertEqual(out.ID.iloc[0],'L20012345');self.assertEqual(out.Email.iloc[0],'a@example.edu');self.assertEqual(len(data_only(out).columns),3)
    def identity(self):
        s=self.step('identity',output='Student ID',main_mapping={'email':'Email'});s['references']=[{'alias':'A','left':[],'right':['ID','Mail'],'values':[],'identity_mapping':{'id':'ID','email':'Mail'}},{'alias':'B','left':[],'right':['Number','Address'],'values':[],'identity_mapping':{'id':'Number','email':'Address'}}];return s
    def refs(self):return {'A':pd.DataFrame({'ID':['L12345678'],'Mail':['a@u.edu']}),'B':pd.DataFrame({'Number':['L00000001'],'Address':['b@u.edu']})}
    def test_identity_multiple_independent_references_and_no_match(self):
        frame=pd.DataFrame({'Email':['A@U.EDU','b@u.edu','missing']});out=apply_step(frame,self.identity(),self.refs());self.assertEqual(out['Student ID'].tolist(),['L12345678','L00000001','No match']);self.assertEqual(list(data_only(out)),['Email','Student ID']);self.assertEqual(list(frame),['Email'])
    def test_identity_conflicts_never_silently_choose(self):
        refs=self.refs();refs['B'].loc[0,'Address']='a@u.edu';out=apply_step(pd.DataFrame({'Email':['a@u.edu']}),self.identity(),refs);self.assertEqual(out['Student ID'].iloc[0],'No match');self.assertIn('Ambiguous',out[out.attrs['workbench_review_columns'][0]].iloc[0])
    def test_identity_duplicate_same_id_is_one_result(self):
        refs=self.refs();refs['B'].loc[0]=['L12345678','a@u.edu'];out=apply_step(pd.DataFrame({'Email':['a@u.edu']}),self.identity(),refs);self.assertEqual(out['Student ID'].iloc[0],'L12345678')
    def test_service_rules_opt_in_and_name_fallback(self):
        s=self.step('identity',output='ID',main_mapping={'service':'Service'});s['references']=[{'alias':'R','left':[],'right':['Number','Full'],'values':[],'identity_mapping':{'id':'Number','full':'Full'}}];frame=pd.DataFrame({'Service':['Cancelled appointment - Jane Smith']});refs={'R':pd.DataFrame({'Number':['L12345678'],'Full':['Jane Smith']})};self.assertEqual(apply_step(frame,s,refs).ID.iloc[0],'L12345678');s['params']['cancelled_delete']=True;self.assertEqual(apply_step(frame,s,refs).ID.iloc[0],'DELETE')
    def update(self):
        s=self.step('update',mode='Fill blanks',existing_destinations=['Name']);s['references']=[{'alias':'R','left':['Key'],'right':['ID'],'values':['Value'],'destinations':{'Value':'Name'}}];return s
    def test_update_fill_replace_and_input_protection(self):
        frame=pd.DataFrame({'Key':['a','b'],'Name':['','Old']});refs={'R':pd.DataFrame({'ID':['a','b'],'Value':['New A','New B']})};s=self.update();out=apply_step(frame,s,refs);self.assertEqual(out.Name.tolist(),['New A','Old']);s['params']['mode']='Replace with nonblank source';self.assertEqual(apply_step(frame,s,refs).Name.tolist(),['New A','New B']);self.assertEqual(frame.Name.tolist(),['','Old'])
    def test_update_duplicate_reference_keys_fail_atomically(self):
        frame=pd.DataFrame({'Key':['a'],'Name':['']});refs={'R':pd.DataFrame({'ID':['a','a'],'Value':['One','Two']})}
        with self.assertRaisesRegex(ValueError,'duplicate matching keys'):execute(frame,[self.update()],refs)
        self.assertEqual(frame.Name.iloc[0],'')
    def test_update_conflicting_sources_retains_current_value(self):
        frame=pd.DataFrame({'Key':['a'],'Name':['Original']});s=self.update();s['params']['mode']='Replace with nonblank source';s['references'].append(dict(s['references'][0],alias='S'));refs={'R':pd.DataFrame({'ID':['a'],'Value':['One']}),'S':pd.DataFrame({'ID':['a'],'Value':['Two']})};out=apply_step(frame,s,refs);self.assertEqual(out.Name.iloc[0],'Original');self.assertIn('CHECK UPDATE',out[out.attrs['workbench_review_columns'][0]].iloc[0])
    def test_update_new_named_destination_has_no_match(self):
        s=self.update();s['params']['existing_destinations']=[];s['references'][0]['destinations']={'Value':'Returned'};out=apply_step(pd.DataFrame({'Key':['a','missing']}),s,{'R':pd.DataFrame({'ID':['a'],'Value':['Value']})});self.assertEqual(out.Returned.tolist(),['Value','No match'])
    def test_flag_matches_ignores_blank_keys(self):
        s=self.step('flag_match',output='Found');s['references']=[{'alias':'R','left':['Key'],'right':['ID'],'values':[]}];out=apply_step(pd.DataFrame({'Key':['a','','x']}),s,{'R':pd.DataFrame({'ID':['a','']})});self.assertEqual(out.Found.tolist(),['Match','No match','No match'])
    def test_new_mappings_participate_in_recipe_binding(self):
        steps=[self.step('name_order',output='Full',name_source='Separate name columns',first='Given',last='Family'),self.identity(),self.update()];fields=input_fields(steps);self.assertTrue({'Given','Family','Email','Key','Name'}<=set(fields));mapped=bind_recipe({'name':'Reusable','steps':steps},{'Given':'First','Family':'Last','Email':'Campus email','Key':'Student key','Name':'Display name'});self.assertEqual(mapped['steps'][0]['params']['first'],'First');self.assertEqual(mapped['steps'][1]['params']['main_mapping']['email'],'Campus email');self.assertEqual(mapped['steps'][2]['references'][0]['destinations']['Value'],'Display name')
    def test_reference_schema_rebind_preserves_output_names(self):
        steps=rebind_steps([self.identity()],{'ID':'LNumber','Mail':'Campus email'},'A');self.assertEqual(steps[0]['references'][0]['identity_mapping'],{'id':'LNumber','email':'Campus email'});self.assertEqual(steps[0]['params']['output'],'Student ID');updated=rebind_steps([self.update()],{'Value':'Source name'},'R');self.assertEqual(updated[0]['references'][0]['destinations'],{'Source name':'Name'})

    def test_recipe_mapping_does_not_change_literal_fill_values(self):
        recipe={'name':'Fill','steps':[self.step('fill',['Name'],value='Name')]};mapped=bind_recipe(recipe,{'Name':'Student'});self.assertEqual(mapped['steps'][0]['columns'],['Student']);self.assertEqual(mapped['steps'][0]['params']['value'],'Name')

    def test_name_order_can_overwrite_input_without_mutating_original_frame(self):
        frame=pd.DataFrame({'Name':['Jared Michael King','Jane Smith'],'Other':['A','B']});out=apply_step(frame,self.step('name_order',['Name'],output='Name',replace=True));self.assertEqual(out.Name.tolist(),['King, Jared Michael','Smith, Jane']);self.assertEqual(frame.Name.tolist(),['Jared Michael King','Jane Smith']);self.assertEqual(list(data_only(out)),['Name','Other'])
    def test_name_order_overwrite_respects_row_scope(self):
        frame=pd.DataFrame({'Name':['Jared King','Jane Smith']});out=apply_step(frame,self.step('name_order',['Name'],output='Name',replace=True),rows=[1]);self.assertEqual(out.Name.tolist(),['Jared King','Smith, Jane'])
    def test_name_order_can_replace_existing_output_only_when_opted_in(self):
        frame=pd.DataFrame({'Name':['Jared King'],'Formatted':['Old']})
        with self.assertRaisesRegex(ValueError,'exists'):apply_step(frame,self.step('name_order',['Name'],output='Formatted'))
        out=apply_step(frame,self.step('name_order',['Name'],output='Formatted',replace=True));self.assertEqual(out.Formatted.tolist(),['King, Jared']);self.assertEqual(out.Name.tolist(),['Jared King'])
    def test_separate_name_parts_can_overwrite_named_working_destination(self):
        frame=pd.DataFrame({'First':['Jared'],'Last':['King']});out=apply_step(frame,self.step('name_order',output='First',replace=True,name_source='Separate name columns',first='First',last='Last'));self.assertEqual(out.First.tolist(),['King, Jared']);self.assertEqual(frame.First.tolist(),['Jared'])
