import unittest
import pandas as pd
from workbench.core.operations import apply_step,execute,remap_steps
from workbench.core.recipes import input_fields,bind_recipe
from workbench.core.files import data_only
from workbench.core.history import TableSession

class CombineTests(unittest.TestCase):
    def step(self,**params):return {'operation':'combine','columns':['A','B'],'params':{'output':'Target','target_exists':True,'write_mode':'Fill blanks only',**params}}
    def frame(self):return pd.DataFrame({'A':['Ana','Joe','','L12345678'],'B':['Maria','Jim','Pat','L87654321'],'Target':['',' KEEP ','Existing','']})
    def test_join_fills_only_blanks_preserving_existing_exactly(self):
        df=self.frame();before=df.copy();out=apply_step(df,self.step(separator=' / '));self.assertEqual(out.Target.tolist(),['Ana / Maria',' KEEP ','Existing','L12345678 / L87654321']);self.assertTrue(df.equals(before));self.assertTrue(out.A.equals(df.A));self.assertTrue(out.B.equals(df.B))
    def test_first_last_specific_and_priority(self):
        df=pd.DataFrame({'A':['A',''],'B':['B','C'],'Target':['','']})
        for method,extra,want in [('First nonblank',{},['A','C']),('Last nonblank',{},['B','C']),('Specific column',{'pick_column':'A'},['A','']),('First nonblank',{'source_order':['B','A']},['B','C'])]:
            self.assertEqual(apply_step(df,self.step(method=method,**extra)).Target.tolist(),want)
    def test_zero_false_and_null_are_handled_as_values_and_blanks(self):
        df=pd.DataFrame({'A':[0,False,None],'B':['fallback']*3,'Target':['',None,'  ']})
        self.assertEqual(apply_step(df,self.step(method='First nonblank')).Target.tolist(),[0,False,'fallback'])
    def test_preserve_target_even_when_sources_invalid_or_no_match(self):
        df=pd.DataFrame({'A':['garbage','No match'],'B':['',''],'Target':['L12345678','No match']})
        self.assertEqual(apply_step(df,self.step(value_kind='LNumbers')).Target.tolist(),df.Target.tolist())
    def test_no_match_is_empty_only_when_explicit(self):
        df=pd.DataFrame({'A':['No match','New'],'B':['Second',''],'Target':['','No match']})
        self.assertEqual(apply_step(df,self.step(method='First nonblank')).Target.tolist(),['No match','No match'])
        self.assertEqual(apply_step(df,self.step(method='First nonblank',blank_values=['No match'])).Target.tolist(),['Second','New'])
    def test_replace_modes_dont_clear_without_explicit_permission(self):
        df=pd.DataFrame({'A':['new',''],'B':['',''],'Target':['old','keep']})
        self.assertEqual(apply_step(df,self.step(write_mode='Replace with nonblank result')).Target.tolist(),['new','keep'])
        self.assertEqual(apply_step(df,self.step(write_mode='Replace even with blank result')).Target.tolist(),['new',''])
    def test_row_conditions_all_sources_and_selected_scope(self):
        df=pd.DataFrame({'A':['Ana','Joe','Lee'],'B':['M','J',''],'Target':['','',''],'Status':['Go','Stop','Go']})
        step=self.step(condition={'column':'Status','operator':'Equals','value':'go'},require_all_sources=True)
        self.assertEqual(apply_step(df,step).Target.tolist(),['Ana; M','',''])
        self.assertEqual(apply_step(df,self.step(),rows=[1]).Target.tolist(),['','Joe; J',''])
    def test_lnumbers_are_unique_across_cells_and_references(self):
        df=pd.DataFrame({'A':['L12345678; L87654321'],'B':['L12345678'],'Target':[''],'Key':['k']})
        ref=pd.DataFrame({'ID':['k'],'Values':['L87654321; L22222222']});step=self.step(value_kind='LNumbers',separator=' | ');step['references']=[{'alias':'Ref','left':['Key'],'right':['ID'],'values':['Values']}]
        out=apply_step(df,step,{'Ref':ref});self.assertEqual(out.Target.iloc[0],'L12345678 | L87654321 | L22222222');self.assertEqual(ref.Values.iloc[0],'L87654321; L22222222')
    def test_generic_unique_split_and_case_choices(self):
        df=pd.DataFrame({'A':[' x ; y'],'B':['X'],'Target':['']})
        self.assertEqual(apply_step(df,self.step(split_separator=';',ignore_case=True,separator=',')).Target.iloc[0],'x,y')
        self.assertEqual(apply_step(df,self.step(split_separator=';',unique=False,separator=',')).Target.iloc[0],'x,y,X')
    def test_fixed_value_and_new_target(self):
        df=pd.DataFrame({'Target':['','keep']});step={'operation':'combine','columns':[],'params':{'output':'Target','write_mode':'Fill blanks only','method':'Fixed value','value':'Missing'}}
        self.assertEqual(apply_step(df,step).Target.tolist(),['Missing','keep']);step['params']['output']='New';self.assertEqual(apply_step(df,step).New.tolist(),['Missing','Missing'])
    def test_same_input_as_target_is_allowed_in_working_copy(self):
        df=pd.DataFrame({'A':['','Keep'],'B':['From B','Other']});step=self.step(output='A');self.assertEqual(apply_step(df,step).A.tolist(),['From B','Keep'])
    def test_validation_fails_atomically(self):
        df=self.frame();before=df.copy()
        for p in [{'source_order':['B']},{'method':'Specific column','pick_column':'Missing'},{'target_exists':True,'output':'Gone'},{'condition':{'column':'A','operator':'Matches pattern','value':'['}}]:
            with self.assertRaises(ValueError):apply_step(df,self.step(**p))
            self.assertTrue(df.equals(before))
    def test_report_fields_are_protected_and_not_exported(self):
        df=self.frame();df['Review']='x';df.attrs['workbench_review_columns']=['Review']
        with self.assertRaises(ValueError):apply_step(df,self.step(output='Review'))
        out=apply_step(df,self.step());self.assertEqual(list(data_only(out)),['A','B','Target'])
    def test_history_and_later_failure(self):
        df=self.frame();session=TableSession();session.reset(df);session.commit(execute(df,[self.step()]));self.assertEqual(session.df.Target.iloc[0],'Ana; Maria');session.undo();self.assertEqual(session.df.Target.iloc[0],'');session.redo();self.assertEqual(session.df.Target.iloc[0],'Ana; Maria')
        with self.assertRaises(ValueError):execute(df,[self.step(),{'operation':'trim','columns':['Gone']}])
        self.assertEqual(df.Target.iloc[0],'')
    def test_recipe_bindings_include_existing_target_and_condition(self):
        step=self.step(source_order=['B','A'],pick_column='B',condition={'column':'A','operator':'Is not blank'})
        self.assertEqual(set(input_fields([step])),{'A','B','Target'})
        mapped=remap_steps([step],{'A':'X','B':'Y','Target':'Destination'})[0];self.assertEqual(mapped['params']['source_order'],['Y','X']);self.assertEqual(mapped['params']['output'],'Destination');self.assertEqual(mapped['params']['condition']['column'],'X')
    def test_previous_combine_recipe_keeps_previous_behavior(self):
        df=pd.DataFrame({'A':['x'],'B':['y']});step={'operation':'combine','columns':['A','B'],'params':{'output':'Joined','separator':'-'}};self.assertEqual(apply_step(df,step).Joined.iloc[0],'x-y')
    def test_lookup_match_flag_without_returned_columns(self):
        df=pd.DataFrame({'Key':['a','b']});ref=pd.DataFrame({'ID':['a']});step={'operation':'join','params':{'return_mode':'Match flag','output':'Found'},'references':[{'alias':'Ref','left':['Key'],'right':['ID'],'values':[]}]}
        self.assertEqual(apply_step(df,step,{'Ref':ref}).Found.tolist(),['Match','No match'])
    def test_compare_files_can_omit_removed_rows(self):
        df=pd.DataFrame({'Key':['a'],'Value':['x']});ref=pd.DataFrame({'ID':['b'],'Other':['y']});step={'operation':'compare_all','columns':['Value'],'params':{'output':'Status','include_removed':False},'references':[{'alias':'Ref','left':['Key'],'right':['ID'],'values':['Other']}]}
        self.assertEqual(len(apply_step(df,step,{'Ref':ref})),1)
    def test_combined_lookup_values_and_flags_support_multiple_references(self):
        df=pd.DataFrame({'Key':['a','b']});r1=pd.DataFrame({'ID':['a'],'Value':['One']});r2=pd.DataFrame({'ID':['a','b'],'Value':['Two','Three']})
        refs=[{'alias':n,'left':['Key'],'right':['ID'],'values':['Value']} for n in ['First','Second']]
        step={'operation':'join','params':{'return_mode':'Combined values','output':'Returned'},'references':refs}
        self.assertEqual(apply_step(df,step,{'First':r1,'Second':r2}).Returned.tolist(),['One; Two','Three'])
        step['params']['return_mode']='Match flag';self.assertEqual(apply_step(df,step,{'First':r1,'Second':r2}).Returned.tolist(),['Match','Match'])
