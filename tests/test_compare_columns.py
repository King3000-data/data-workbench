import unittest
import pandas as pd
from workbench.core.operations import apply_step,execute,TOOLS
from workbench.core.recipes import bind_recipe,input_fields
import json
from pathlib import Path
EXAMPLES=json.loads((Path(__file__).parents[1]/'workbench'/'core'/'tool_examples.json').read_text(encoding='utf-8'))
from workbench.core.files import data_only

class CompareColumnsTests(unittest.TestCase):
    def step(self,**params):return {'operation':'compare_columns','columns':['A','B'],'params':{'output':'Check',**params}}
    def test_same_row_status_does_not_match_missing_sentinels(self):
        frame=pd.DataFrame({'A':[' L12345678 ','x','','No match','0012'],'B':['l12345678','y','','No match','12']});out=apply_step(frame,self.step());self.assertEqual(out.Check.tolist(),['Match','Different','No match','No match','Different']);self.assertEqual(list(data_only(out)),['A','B','Check']);self.assertNotIn('Check',frame)
    def test_anywhere_uses_entire_column_even_with_scoped_output(self):
        frame=pd.DataFrame({'A':['Z','X','Q'],'B':['A','Z','X']});out=apply_step(frame,self.step(mode='Anywhere in column B'),rows=[0]);self.assertEqual(out.Check.tolist(),['Match','',''])
    def test_matching_values_returns_target_spelling(self):
        out=apply_step(pd.DataFrame({'A':['abc','missing'],'B':['ABC','other']}),self.step(result='Matching values'));self.assertEqual(out.Check.tolist(),['ABC','No match'])
    def test_case_and_spaces_are_explicit_options(self):
        frame=pd.DataFrame({'A':['abc',' a '],'B':['ABC','a']});self.assertEqual(apply_step(frame,self.step(case_sensitive=True,trim=False)).Check.tolist(),['Different','Different'])
    def test_lnumber_sets_deduplicate_and_ignore_order(self):
        frame=pd.DataFrame({'A':['L12345678; L23456789; L12345678'],'B':['L23456789; L12345678']});self.assertEqual(apply_step(frame,self.step(unit='LNumbers in each cell')).Check.tolist(),['Match']);self.assertEqual(apply_step(frame,self.step(unit='LNumbers in each cell',result='Matching values')).Check.tolist(),['L12345678; L23456789'])
    def test_partial_id_overlap_and_symmetric_differences(self):
        frame=pd.DataFrame({'A':['L12345678; L23456789'],'B':['L23456789; L34567890']});self.assertEqual(apply_step(frame,self.step(unit='LNumbers in each cell')).Check.tolist(),['Different']);self.assertEqual(apply_step(frame,self.step(unit='LNumbers in each cell',result='Differences')).Check.tolist(),['L12345678; L34567890'])
    def test_anywhere_differences_only_returns_unmatched_a_values(self):
        frame=pd.DataFrame({'A':['L12345678; L23456789',''],'B':['','L23456789']});self.assertEqual(apply_step(frame,self.step(unit='LNumbers in each cell',mode='Anywhere in column B',result='Differences')).Check.tolist(),['L12345678','No match'])
    def test_input_and_existing_output_guards(self):
        frame=pd.DataFrame({'A':['a'],'B':['b'],'Check':['old']})
        with self.assertRaises(ValueError):apply_step(frame,self.step())
        with self.assertRaisesRegex(ValueError,'source columns'):apply_step(frame,self.step(output='A',replace=True))
        self.assertEqual(apply_step(frame,self.step(replace=True)).Check.tolist(),['Different'])
    def test_requires_two_distinct_fields_and_known_options(self):
        frame=pd.DataFrame({'A':['a'],'B':['a']})
        for cols in [[],['A'],['A','A']]:
            step=self.step();step['columns']=cols
            with self.assertRaises(ValueError):apply_step(frame,step)
        for params in [dict(mode='bad'),dict(result='bad'),dict(unit='bad')]:
            with self.assertRaises(ValueError):apply_step(frame,self.step(**params))
    def test_recipe_bindings_and_chained_results(self):
        recipe={'name':'Reusable','steps':[self.step()]};self.assertEqual(input_fields(recipe['steps']),['A','B']);bound=bind_recipe(recipe,{'A':'First','B':'Second'});frame=pd.DataFrame({'First':['x'],'Second':['x']});self.assertEqual(execute(frame,bound['steps']).Check.tolist(),['Match'])
    def test_all_builtins_have_complete_synthetic_visual_examples(self):
        self.assertEqual(set(EXAMPLES),set(TOOLS.values()))
        for op,(before,rows,after,results,settings,destination) in EXAMPLES.items():
            self.assertTrue(settings and destination,op);self.assertTrue(rows and results,op);self.assertTrue(all(len(row)==len(before) for row in rows),op);self.assertTrue(all(len(row)==len(after) for row in results),op)
