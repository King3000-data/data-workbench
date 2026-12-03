"""Regression checks for ribbon ownership, local formulas, date filters and formats."""
from pathlib import Path
import tempfile,unittest,importlib.util,math
from unittest.mock import patch
import numpy as np
import pandas as pd
from openpyxl import load_workbook
from workbench.core.history import TableSession
from workbench.core.formulas import Formula,FormulaError,CellError
from workbench.core.operations import apply_step,execute
from workbench.core.recipes import RecipeStore,bind_recipe
from workbench.core.cell_formats import apply_format,display_value,formatted,date_predicate,parse_date
from workbench.core.files import write_copy
from workbench.core.workspace import write_workbook
from workbench.core.excel_native import validate_native

class AdvancedFormulaTests(unittest.TestCase):
    def setUp(self):self.frame=pd.DataFrame({'Name':['A12x','B03'],'Amount':['1','2']})
    def eval(self,source):return Formula(source,list(self.frame),self.frame).evaluate(self.frame.iloc[0])
    def test_let_names_and_nested_scope(self):self.assertEqual(self.eval('=LET(x,2,y,x+3,LET(x,9,x)+y)'),14)
    def test_lambda_invocation_and_saved_binding(self):self.assertEqual(self.eval('=LET(double,LAMBDA(x,x*2),double(VALUE([Amount])))'),2)
    def test_digit_extraction_array_formula(self):self.assertEqual(self.eval('=LET(t,[Name],c,MID(t,SEQUENCE(LEN(t)),1),CONCAT(IF(ISNUMBER(IFERROR(--c,"")),c,"")))'),'12')
    def test_ranges_and_absolute_refs(self):self.assertEqual(self.eval('=SUM(B2:B3)+VALUE($B$3)'),5)
    def test_range_canonical_survives_column_move(self):
        saved=Formula('=SUM(A2:B3)',['Amount','Other'],pd.DataFrame({'Amount':['1','2'],'Other':['3','4']})).canonical();reordered=pd.DataFrame({'Other':['3','4'],'Amount':['1','2']});self.assertEqual(Formula(saved,list(reordered),reordered).evaluate(reordered.iloc[0]),10)
    def test_filter_unique_map_reduce(self):
        self.assertEqual(self.eval('=SUM(MAP(SEQUENCE(4),LAMBDA(x,x*2)))'),20);self.assertEqual(self.eval('=REDUCE(0,SEQUENCE(4),LAMBDA(acc,x,acc+x))'),10);self.assertEqual(np.asarray(self.eval('=FILTER({1;2;3},{TRUE;FALSE;TRUE})')).ravel().tolist(),[1,3]);self.assertEqual(np.asarray(self.eval('=UNIQUE({1;1;2})')).ravel().tolist(),[1,2])
    def test_textsplit_and_lookup(self):self.assertEqual(np.asarray(self.eval('=TEXTSPLIT("a;b",";")')).tolist(),[['a','b']]);self.assertEqual(self.eval('=XLOOKUP("B03",A2:A3,B2:B3)'),'2')
    def test_bad_names_and_array_limits_fail(self):
        with self.assertRaises(FormulaError):self.eval('=LET(x,1,missing)')
        with self.assertRaises(FormulaError):self.eval('=SEQUENCE(100001)')
    def test_spill_outputs_expand_without_changing_source(self):
        source=pd.DataFrame({'Raw':['Keep']});step={'operation':'formula','columns':[],'params':{'formula':'=SEQUENCE(3,2)','mode':'Spill array','output':'Result'}};out=apply_step(source,step);self.assertEqual(len(out),3);self.assertEqual(out['Result 1'].tolist(),[1,3,5]);self.assertEqual(out['Result 2'].tolist(),[2,4,6]);self.assertEqual(source.Raw.tolist(),['Keep'])
    def test_spill_output_conflict_fails_atomically(self):
        step={'operation':'formula','columns':[],'params':{'formula':'=SEQUENCE(3)','mode':'Spill array','output':'Name','replace':True}}
        # A formula with no input dependencies may explicitly replace an output, but not read/overwrite its input.
        step['params']['formula']='=COLVALUES([Name])'
        with self.assertRaisesRegex(ValueError,'source columns'):apply_step(self.frame,step)
    def test_row_arrays_are_flagged_until_spill_chosen(self):
        out=apply_step(self.frame,{'operation':'formula','columns':[],'params':{'formula':'=SEQUENCE(2)','output':'Calc'}});self.assertEqual(out.Calc.tolist(),['#ERROR','#ERROR']);self.assertIn('Spill',out['Calc • Formula review'].iloc[0])
    def test_native_rejects_network_and_cloud_functions(self):
        for formula in ['=WEBSERVICE("https://example.com")','=RTD("x",,"y")','=PY("print(1)")','=INDIRECT("A2")','=\u005fxlfn.WEBSERVICE("x")']:
            with self.subTest(formula=formula),self.assertRaises(ValueError):validate_native(formula)
    def test_native_platform_requirement_is_explicit(self):
        import os
        if os.name!='nt':
            from workbench.core.excel_native import evaluate_excel
            with self.assertRaisesRegex(ValueError,'Windows'):evaluate_excel(self.frame,'=SUM(B2:B3)')

    def test_relative_cross_row_references_and_range_padding(self):
        step={'operation':'formula','columns':[],'params':{'formula':'=VALUE(B3)','output':'Next'}};out=apply_step(self.frame,step);self.assertEqual(out.Next.tolist(),[2,0]);out=apply_step(self.frame,{'operation':'formula','columns':[],'params':{'formula':'=AVERAGE(B2:B3)','output':'Mean'}});self.assertEqual(out.Mean.tolist(),[1.5,2])
    def test_native_binding_maps_columns_without_rewriting_strings(self):
        from workbench.core.excel_native import native_bindings,rebind_native,native_fields
        expression='=SUM($A$2:A3)&"A2"';bindings=native_bindings(expression,['Score','Other']);self.assertEqual(bindings,{'A':'Score'});self.assertEqual(rebind_native(expression,bindings,['Other','Score']),'=SUM($B$2:B3)&"A2"');self.assertEqual(native_fields(expression,['Score','Other'],bindings),['Score'])
    def test_array_lookup_returns_array_values(self):self.assertEqual(np.asarray(self.eval('=XLOOKUP({1;2},{1;2},{10;20})')).ravel().tolist(),[10,20])

class CellFormatTests(unittest.TestCase):
    def setUp(self):self.frame=pd.DataFrame({'When':['2026-10-29 09:45:12','2026-11-01 18:30:00'],'Value':['12.5','0.15']})
    def test_date_format_preserves_raw_time(self):
        out=apply_format(self.frame,['When'],None,{'category':'Date','code':'mm/dd/yyyy'});self.assertEqual(display_value(out,0,'When'),'10/29/2026');self.assertEqual(out.When.iloc[0],'2026-10-29 09:45:12')
    def test_remove_time_is_an_explicit_data_change(self):
        out=apply_format(self.frame,['When'],[0],{'category':'Date','code':'dd/mm/yyyy'},True);self.assertEqual(out.When.tolist(),['2026-10-29','2026-11-01 18:30:00'])
    def test_cell_override_and_whole_column_reset(self):
        out=apply_format(self.frame,['When'],None,{'category':'Date','code':'yyyy-mm-dd'});out=apply_format(out,['When'],[1],{'category':'Date','code':'dd-mmm-yyyy'});self.assertEqual(display_value(out,1,'When'),'01-Nov-2026');self.assertEqual(display_value(out,0,'When'),'2026-10-29');out=apply_format(out,['When'],None,{'category':'Date','code':'mm/dd/yyyy'});self.assertEqual(display_value(out,1,'When'),'11/01/2026')
    def test_format_undo_redo_and_rename(self):
        s=TableSession();s.reset(self.frame);s.commit(apply_format(s.df,['When'],None,{'category':'Date','code':'mm/dd/yyyy'}));self.assertTrue(s.undo());self.assertNotIn('workbench_formats',s.df.attrs);s.redo();s.rename({'When':'Date'});self.assertEqual(display_value(s.df,0,'Date'),'10/29/2026')
    def test_cell_formats_follow_sort_and_delete(self):
        s=TableSession();s.reset(self.frame);s.commit(apply_format(s.df,['When'],[0],{'category':'Date','code':'mm/dd/yyyy'}));s.commit(apply_step(s.df,{'operation':'sort','columns':['When'],'params':{'descending':True}}));self.assertEqual(display_value(s.df,1,'When'),'10/29/2026');self.assertEqual(display_value(s.df,0,'When'),'2026-11-01 18:30:00');s.delete_rows([0]);self.assertEqual(display_value(s.df,0,'When'),'10/29/2026')
    def test_excel_and_csv_export_formats(self):
        out=apply_format(self.frame,['When'],None,{'category':'Date','code':'mm/dd/yyyy'})
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'copy.xlsx';write_copy(out,path,[]);book=load_workbook(path);cell=book.active['A2'];self.assertEqual(cell.number_format,'mm/dd/yyyy');self.assertEqual(cell.value.hour,9);book.close();csv=Path(tmp)/'copy.csv';write_copy(out,csv,[]);self.assertIn('10/29/2026',csv.read_text(encoding='utf-8-sig'));self.assertNotIn('09:45:12',csv.read_text())
    def test_workbook_export_keeps_cell_override(self):
        out=apply_format(self.frame,['When'],[1],{'category':'Date','code':'yyyy-mm-dd'})
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'all.xlsx';write_workbook([('Dates',out)],path);book=load_workbook(path);self.assertEqual(book['Dates']['A3'].number_format,'yyyy-mm-dd');self.assertEqual(book['Dates']['A2'].data_type,'s');book.close()
    def test_format_categories(self):
        for value,spec,expected in [('0.15',{'category':'Percentage','code':'0.0%'},'15.0%'),('-1234.5',{'category':'Accounting','code':'$#,##0.00;($#,##0.00)'},'($1,234.50)'),('1.5',{'category':'Number','code':'0.00'},'1.50'),('0.5',{'category':'Fraction','code':'# ?/?'},'1/2')]:self.assertEqual(formatted(value,spec),expected)
    def test_text_format_prevents_numeric_export(self):
        out=self.frame.copy();out.attrs['workbench_numeric_columns']=['Value'];out=apply_format(out,['Value'],None,{'category':'Text','code':'@'})
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'text.xlsx';write_copy(out,path,[]);book=load_workbook(path);self.assertEqual(book.active['B2'].data_type,'s');book.close()

    def test_format_can_be_saved_as_a_workflow_step(self):
        step={'operation':'format','columns':['When'],'params':{'format_category':'Date','code':'dd/mm/yyyy'}};out=apply_step(self.frame,step);self.assertEqual(display_value(out,0,'When'),'29/10/2026');self.assertEqual(out.When.iloc[0],self.frame.When.iloc[0])
    def test_saved_xlsx_formats_are_restored_when_reopened(self):
        from workbench.core.files import read_table
        out=apply_format(self.frame,['When'],None,{'category':'Date','code':'mm/dd/yyyy'})
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'copy.xlsx';write_copy(out,path,[]);before=path.read_bytes();reopened=read_table(path);self.assertEqual(display_value(reopened,0,'When'),'10/29/2026');self.assertEqual(path.read_bytes(),before)

class DateFilterTests(unittest.TestCase):
    def setUp(self):self.s=TableSession();self.s.reset(pd.DataFrame({'When':['2026-10-29 09:00','2026-10-29 20:00','2026-11-01','2025-01-01','','invalid'],'Type':['A','B','B','A','B','A']}))
    def test_day_selection_includes_all_times(self):self.s.filters['When']={'mode':'date_values','values':['2026-10-29']};self.assertEqual(self.s.visible(),[0,1])
    def test_year_month_and_between(self):
        for spec,expected in [({'mode':'date_year','value':'2026'},[0,1,2]),({'mode':'date_month','value':'10'},[0,1]),({'mode':'date_between','value':'2026-10-29','end':'2026-11-01'},[0,1,2])]:self.s.filters={'When':spec};self.assertEqual(self.s.visible(),expected)
    def test_independent_filters_and_invalid_date_values(self):self.s.filters={'When':{'mode':'date_values','values':['2026-10-29'],'raw_values':['invalid']},'Type':{'mode':'values','values':['A']}};self.assertEqual(self.s.visible(),[0,5])
    def test_invalid_ranges_fail_instead_of_silently_hiding(self):
        for spec in [{'mode':'date_between','value':'bad','end':'2026-01-01'},{'mode':'date_month','value':'13'},{'mode':'date_year','value':'nonsense'}]:
            with self.assertRaises(ValueError):date_predicate(spec)
    def test_explicit_dayfirst_and_excel_serial(self):self.assertTrue(date_predicate({'mode':'date_year','value':'2026','dayfirst':True})('29/10/2026'));self.assertTrue(date_predicate({'mode':'date_year','value':'1900','excel_serial':True})('2'))

class RibbonStoreTests(unittest.TestCase):
    def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.store=RecipeStore(Path(self.tmp.name)/'tools.json')
    def tearDown(self):self.tmp.cleanup()
    def recipe(self,name='Mine'):return {'name':name,'kind':'tool','category':'University','steps':[{'operation':'trim','columns':['Name'],'params':{}}]}
    def test_imported_category_is_available(self):self.store.save(self.recipe());self.assertIn('University',self.store.categories())
    def test_builtin_definitions_cannot_be_edited_or_deleted(self):
        with self.assertRaises(ValueError):self.store.edit_custom('builtin:trim',self.recipe())
        with self.assertRaises(ValueError):self.store.delete_custom('builtin:trim')
    def test_move_builtin_only_changes_placement(self):self.store.add_category('Daily');self.store.place('builtin:trim','Daily');self.assertEqual(self.store.read()['placements']['builtin:trim'],'Daily');self.assertEqual(self.store.read()['recipes'],[])
    def test_custom_edit_rename_and_delete_persist(self):
        self.store.save(self.recipe());self.store.automatic('Mine');recipe=self.recipe('New name');recipe['steps'][0]['operation']='upper';self.store.edit_custom('recipe:Mine',recipe);self.assertEqual(self.store.read()['automatic'],'New name');self.assertEqual(self.store.read()['recipes'][0]['steps'][0]['operation'],'upper');self.store.delete_custom('recipe:New name');self.assertEqual(self.store.read()['recipes'],[])
    def test_category_rename_and_delete_move_contents(self):self.store.save(self.recipe());self.store.place('builtin:trim','University');self.store.rename_category('University','Reporting');self.assertEqual(self.store.read()['placements']['builtin:trim'],'Reporting');self.store.delete_category('Reporting');self.assertEqual(self.store.read()['recipes'][0]['category'],'My tools');self.assertEqual(self.store.read()['placements']['builtin:trim'],'My tools')
    def test_builtin_categories_are_not_deletable(self):
        with self.assertRaises(ValueError):self.store.delete_category('Text & names')

class FormulaBindingTests(unittest.TestCase):
    def test_formula_literals_are_not_bound_as_columns(self):
        from workbench.core.recipes import input_fields,bind_recipe
        recipe={'name':'Brackets','steps':[{'operation':'formula','columns':[],'params':{'formula':'=[Name]&"[Name]"','output':'New'}}]};self.assertEqual(input_fields(recipe['steps']),['Name']);mapped=bind_recipe(recipe,{'Name':'Student'});self.assertEqual(mapped['steps'][0]['params']['formula'],'=[Student]&"[Name]"')
