"""General studio operations, formula interpreter, recipes and documents."""
import json
import os
from pathlib import Path
import tempfile
import unittest
import pandas as pd
from openpyxl import load_workbook
from workbench.core.formulas import Formula,FormulaError
from workbench.core.operations import apply_step,execute,remap_steps
from workbench.core.recipes import RecipeStore,input_fields,bind_recipe,validate_recipe
from workbench.core.workspace import Workspace,transfer,write_workbook
from workbench.core.files import data_only


def step(op,columns=(),**params):return {'operation':op,'columns':list(columns),'params':params}
def ref(alias='Reference',left=('Key',),right=('ID',),values=('Value',)):return {'alias':alias,'left':list(left),'right':list(right),'values':list(values)}

class FormulaTests(unittest.TestCase):
    def evaluate(self,expression,row=None):
        row=row or {'Name':'  jared king  ','ID':'L12345678; L00000001','Amount':'12','Other':'3'}
        return Formula(expression,list(row)).evaluate(row)
    def test_named_fields_and_excel_references(self):
        f=Formula('=TRIM(A2)&"!"',['Name']);self.assertEqual(f.canonical(),'=(TRIM([Name])&"!")');self.assertEqual(f.evaluate({'Name':' Joe '}),'Joe!')
        self.assertEqual(self.evaluate('=LEFT([ID],9)'),'L12345678')
    def test_conditional_and_error_are_lazy(self):
        self.assertEqual(self.evaluate('=IF(TRUE,"ok",1/0)'),'ok');self.assertEqual(self.evaluate('=IFERROR(1/0,"No match")'),'No match');self.assertEqual(self.evaluate('=IF(FALSE,1/0,"ok")'),'ok')
    def test_arithmetic_and_comparison(self):
        self.assertEqual(self.evaluate('=VALUE([Amount])+[Other]*2'),18);self.assertTrue(self.evaluate('=AND([Amount]>10,[Other]=3)'));self.assertEqual(self.evaluate('=2^3^2'),512);self.assertEqual(self.evaluate('=-2^2'),-4)
    def test_round_matches_excel_half_away_from_zero(self):
        self.assertEqual(self.evaluate('=ROUND(2.5,0)'),3);self.assertEqual(self.evaluate('=ROUND(-2.5,0)'),-3)
    def test_text_id_comparison_preserves_leading_zeros(self):
        self.assertFalse(self.evaluate('="0012"="12"'));self.assertTrue(self.evaluate('="NAME"="name"'))
    def test_iferror_catches_invalid_decimal_calculation(self):
        self.assertEqual(self.evaluate('=IFERROR(ROUND(VALUE("Infinity"),0),"fallback")'),'fallback')
    def test_text_functions(self):
        self.assertEqual(self.evaluate('=TEXTBEFORE([ID],";")'),'L12345678');self.assertEqual(self.evaluate('=TRIM(TEXTAFTER([ID],";"))'),'L00000001');self.assertEqual(self.evaluate('=PROPER(TRIM([Name]))'),'Jared King');self.assertEqual(self.evaluate('=SUBSTITUTE("a-a-a","a","X",2)'),'a-X-a')
    def test_strings_escaping_and_semicolon(self):
        self.assertEqual(self.evaluate('=IF(TRUE;"He said ""hi""";"")'),'He said "hi"');self.assertEqual(self.evaluate('=TEXTJOIN("-",TRUE,"A","","B")'),'A-B')
    def test_dates_and_numbers(self):
        self.assertEqual(self.evaluate('=YEAR(DATE(2026,10,29))'),2026);self.assertEqual(self.evaluate('=ROUND(12.345,2)'),12.35);self.assertEqual(self.evaluate('=SUM(1,2,3)'),6);self.assertEqual(self.evaluate('=10%'),.1)
    def test_unsupported_excel_functions_rejected(self):
        for expression in ['=HYPERLINK("http://example.com")','=EXEC("bad")']:
            with self.subTest(expression=expression),self.assertRaises(FormulaError):Formula(expression,['Name'])
    def test_no_python_or_external_code(self):
        for expression in ['=__import__("os")','=open("file")','=[Name].__class__','=A2!B2']:
            with self.subTest(expression=expression),self.assertRaises(FormulaError):Formula(expression,['Name'])
    def test_missing_fields_wrong_arity_and_cross_row_rejected(self):
        for expression in ['=[Missing]','=LEFT()','=TRIM("x","y")','=Z2','=IF(TRUE)']:
            with self.subTest(expression=expression),self.assertRaises(FormulaError):Formula(expression,['Name'])
    def test_same_row_dollar_reference_and_structured_reference(self):
        self.assertEqual(Formula('=$A$2',['Name']).evaluate({'Name':'Joe'}),'Joe');self.assertEqual(Formula('=[@[Name]]',['Name']).evaluate({'Name':'Joe'}),'Joe')
    def test_negative_text_lengths_are_errors(self):
        with self.assertRaises(FormulaError):self.evaluate('=LEFT("abc",-1)')
    def test_field_mapping_keeps_formula_meaning(self):
        saved=Formula('=A2&"-"&B2',['First','Last']).canonical();mapped=remap_steps([step('formula',output='Full',formula=saved)],{'First':'Given','Last':'Surname'})
        out=apply_step(pd.DataFrame({'Surname':['King'],'Given':['Jared']}),mapped[0]);self.assertEqual(out.Full.iloc[0],'Jared-King')

class OperationTests(unittest.TestCase):
    def setUp(self):self.frame=pd.DataFrame({'Key':['a','a','b'],'Name':[' jose  king ','MARIA',''],'Amount':['1','bad','3'],'Answer':['L12345678','L00000001','none']})
    def test_chained_cleanup_is_transactional(self):
        original=self.frame.copy(deep=True);out=execute(self.frame,[step('trim',['Name']),step('proper',['Name']),step('extract',['Answer'],output='LNumber')]);self.assertEqual(out.Name.tolist(),['Jose King','Maria','']);self.assertEqual(out.LNumber.tolist(),['L12345678','L00000001','No match']);pd.testing.assert_frame_equal(self.frame,original)
    def test_invalid_later_step_does_not_mutate_source(self):
        original=self.frame.copy(deep=True)
        with self.assertRaisesRegex(ValueError,'Step 2'):execute(self.frame,[step('upper',['Name']),step('extract',['Missing'],output='LNumber')])
        pd.testing.assert_frame_equal(self.frame,original)
    def test_scope_writes_only_selected_rows(self):
        out=apply_step(self.frame,step('upper',['Name']),rows=[0]);self.assertEqual(out.Name.iloc[1],'MARIA');self.assertEqual(out.Name.iloc[0],' JOSE  KING ')
    def test_scope_count_uses_entire_population(self):
        out=apply_step(self.frame,step('duplicates',['Key'],output='Count'),rows=[0]);self.assertEqual(out.Count.tolist(),[1,'','']);self.assertIn('Count',out.attrs['workbench_numeric_columns'])
    def test_multiple_independent_reference_mappings(self):
        s=step('match',output='Matches');s['references']=[ref(),ref('Second',('Name',),('Who',),('Answer',))]
        refs={'Reference':pd.DataFrame({'ID':['a'],'Value':['one']}),'Second':pd.DataFrame({'Who':['MARIA'],'Answer':['two']})};out=apply_step(self.frame,s,refs);self.assertEqual(out.Matches.tolist(),['one','one; two','No match'])
    def test_merge_multiple_reference_ids_without_repeats(self):
        s=step('merge',['Answer'],output='All IDs');s['references']=[ref()];refs={'Reference':pd.DataFrame({'ID':['a','a'],'Value':['L12345678; L87654321','L87654321']})};out=apply_step(self.frame,s,refs);self.assertEqual(out['All IDs'].iloc[0],'L12345678; L87654321')
    def test_missing_reference_stops(self):
        s=step('match',output='Matched');s['references']=[ref()]
        with self.assertRaisesRegex(ValueError,'Reference'):apply_step(self.frame,s)
    def test_replace_and_fill(self):
        out=execute(self.frame,[step('replace',['Name'],find='MARIA',replacement='Maria'),step('fill',['Name'],value='Unknown')]);self.assertEqual(out.Name.tolist(),[' jose  king ','Maria','Unknown'])
    def test_fill_directions_and_scope_boundaries(self):
        frame=pd.DataFrame({'A':['x','','','y','']});self.assertEqual(apply_step(frame,step('fill_down',['A'])).A.tolist(),['x','x','x','y','y']);self.assertEqual(apply_step(frame,step('fill_up',['A'])).A.tolist(),['x','y','y','y','']);self.assertEqual(apply_step(frame,step('fill_down',['A']),rows=[1,2]).A.tolist(),frame.A.tolist())
    def test_split_and_combine(self):
        out=apply_step(pd.DataFrame({'Full':['A;B;C','D']}),step('split',['Full'],separator=';',outputs=['First','Rest']));self.assertEqual(out.Rest.tolist(),['B;C','']);out=apply_step(out,step('combine',['First','Rest'],output='Both',separator=' / '));self.assertEqual(out.Both.tolist(),['A / B;C','D'])
    def test_split_collision_rejected(self):
        with self.assertRaises(ValueError):apply_step(self.frame,step('split',['Name'],separator=' ',outputs=['Key','Second']))
    def test_validations_live_report_only(self):
        frame=pd.DataFrame({'Email':['good@example.edu','bad',''],'ID':['L12345678','wrong',''],'State':['TX','CA','TX']});out=execute(frame,[step('email',['Email']),step('pattern',['ID'],pattern='L[0-9]{8}'),step('allowed',['State'],allowed=['TX'])]);self.assertEqual(list(data_only(out)),list(frame));self.assertIn('CHECK',out['State • allowed validation'].iloc[1])
    def test_number_conversion_and_invalid_report(self):
        out=apply_step(self.frame,step('numeric',['Amount']));self.assertEqual(out.Amount.tolist(),[1.0,'',3.0]);self.assertIn('CHECK',out['Amount • numeric review'].iloc[1])
    def test_number_conversion_requires_explicit_thousands_option(self):
        frame=pd.DataFrame({'Number':['1,234','1,2']});out=apply_step(frame,step('numeric',['Number']));self.assertEqual(out.Number.tolist(),['','']);out=apply_step(frame,step('numeric',['Number'],thousands=True));self.assertEqual(out.Number.tolist(),[1234,''])
    def test_date_format_explicit(self):
        out=apply_step(pd.DataFrame({'Date':['10/29/2026','29/10/2026']}),step('date',['Date'],format='%m/%d/%Y'));self.assertEqual(out.Date.tolist(),['2026-10-29','29/10/2026'])
    def test_formula_errors_reported_separately(self):
        out=apply_step(self.frame,step('formula',output='Twice',formula='=VALUE([Amount])*2'));self.assertEqual(out.Twice.tolist(),[2,'#ERROR',6]);self.assertIn('CHECK FORMULA',out['Twice • Formula review'].iloc[1]);self.assertNotIn('Twice • Formula review',data_only(out))
    def test_formula_cannot_replace_its_source(self):
        with self.assertRaises(ValueError):apply_step(self.frame,step('formula',output='Amount',formula='=VALUE([Amount])*2',replace=True))
    def test_remove_duplicate_records_blank_keys_not_grouped(self):
        frame=pd.DataFrame({'Key':['a','a','',''],'Value':['first','last','blank1','blank2']});out=apply_step(frame,step('deduplicate',['Key'],keep='last'));self.assertEqual(out.Value.tolist(),['last','blank1','blank2'])
    def test_selected_deduplicate_preserves_outside_rows(self):
        out=apply_step(self.frame,step('deduplicate',['Key']),rows=[0,1]);self.assertEqual(len(out),2);self.assertEqual(out.Key.tolist(),['a','b'])
    def test_row_changer_not_allowed_before_scoped_next_step(self):
        with self.assertRaisesRegex(ValueError,'row-changing'):execute(self.frame,[step('deduplicate',['Key']),step('upper',['Name'])],rows=[0,1])
    def test_sort_numeric_and_stable(self):
        out=apply_step(pd.DataFrame({'N':['10','2','2'],'Label':['a','b','c']}),step('sort',['N'],numeric=True));self.assertEqual(out.Label.tolist(),['b','c','a'])
    def test_append_tables_matches_names_not_positions(self):
        s=step('append');s['references']=[ref(left=('Key','Name'),right=('Code','Person'),values=())];out=apply_step(self.frame[['Key','Name']],s,{'Reference':pd.DataFrame({'Person':['Joe'],'Code':['x']})});self.assertEqual(out.iloc[-1].tolist(),['x','Joe'])
    def test_append_schema_mismatch_stops(self):
        s=step('append');s['references']=[ref()]
        with self.assertRaises(ValueError):apply_step(self.frame,s,{'Reference':pd.DataFrame({'ID':['a'],'Value':['x']})})
    def test_join_returns_separate_named_columns(self):
        s=step('join',prefix='Ref ');s['references']=[ref(values=('Value','Term'))];out=apply_step(self.frame,s,{'Reference':pd.DataFrame({'ID':['a'],'Value':['One'],'Term':['202610']})});self.assertEqual(out['Ref Value'].tolist(),['One','One','No match']);self.assertEqual(len(out),len(self.frame))
    def test_compare_detects_changed_missing_and_ambiguous(self):
        s=step('compare',['Name'],output='Status');s['references']=[ref(values=('Name',))];out=apply_step(self.frame,s,{'Reference':pd.DataFrame({'ID':['a','a'],'Name':['X','Y']})});self.assertEqual(out.Status.tolist(),['Ambiguous','Ambiguous','No match'])
    def test_compare_all_includes_added_removed_and_changed_rows(self):
        frame=pd.DataFrame({'Key':['a','b','c'],'Name':['Same','New value','Added']});s=step('compare_all',['Name'],output='Changes');s['references']=[ref(values=('Name',))]
        before=frame.copy();out=apply_step(frame,s,{'Reference':pd.DataFrame({'ID':['a','b','d'],'Name':['Same','Old value','Removed']})})
        self.assertEqual(out.Changes.tolist(),['Unchanged','Changed','Added','Removed']);self.assertEqual(out.Key.tolist(),['a','b','c','d']);self.assertEqual(out.Name.iloc[-1],'Removed');pd.testing.assert_frame_equal(frame,before)
    def test_join_named_outputs_survive_reference_header_changes(self):
        s=step('join',output_names={'Renamed':'Stable result'});s['references']=[ref(values=('Renamed',))];out=apply_step(self.frame,s,{'Reference':pd.DataFrame({'ID':['a'],'Renamed':['Value']})});self.assertIn('Stable result',out);self.assertNotIn('Reference Renamed',out)
    def test_group_and_unpivot(self):
        frame=pd.DataFrame({'Key':['a','a','b'],'N':['1','2','3'],'M':['4','5','6']});out=apply_step(frame,step('group',['Key'],aggregation='sum',value='N',output='Total'));self.assertEqual(out.Total.tolist(),[3,3]);out=apply_step(frame,step('unpivot',['N','M']));self.assertEqual(list(out),['Key','Field','Value']);self.assertEqual(len(out),6)
    def test_pivot(self):
        frame=pd.DataFrame({'Key':['a','a'],'Term':['Fall','Spring'],'Hours':['3','6']});out=apply_step(frame,step('pivot',['Key'],pivot='Term',value='Hours',aggregation='sum'));self.assertEqual(out.Fall.tolist(),[3]);self.assertEqual(out.Spring.tolist(),[6])
    def test_disabled_steps_are_not_executed(self):
        s=step('upper',['Missing']);s['enabled']=False;pd.testing.assert_frame_equal(execute(self.frame,[s]),self.frame)
    def test_table_operations_reject_partial_scope(self):
        with self.assertRaisesRegex(ValueError,'Entire table'):apply_step(self.frame,step('sort',['Name']),rows=[0])

class WorkspaceTests(unittest.TestCase):
    def test_documents_have_independent_views_and_history(self):
        w=Workspace();a=w.add(pd.DataFrame({'Name':['A']}),'A');a.session.set_cells([0],['Name'],'Edited');a.session.query='edit';a.selected_columns=['Name'];b=w.add(pd.DataFrame({'Name':['B']}),'B');b.session.set_cells([0],['Name'],'Other');w.activate(a.id);self.assertEqual(a.session.df.Name.tolist(),['Edited']);self.assertEqual(a.session.query,'edit');a.session.undo();self.assertEqual(b.session.df.Name.tolist(),['Other'])
    def test_minimize_restore_and_close_preserve_other_tables(self):
        w=Workspace();a=w.add(pd.DataFrame({'A':['a']}),'A');b=w.add(pd.DataFrame({'B':['b']}),'B');w.minimize(b.id);self.assertEqual(w.active,a.id);self.assertTrue(b.minimized);w.activate(b.id);self.assertFalse(b.minimized);w.close(b.id);self.assertEqual(w.active,a.id)
    def test_minimize_all_retains_documents(self):
        w=Workspace();doc=w.add(pd.DataFrame({'A':['a']}));w.minimize(doc.id);self.assertIsNone(w.active);self.assertEqual(len(w.documents),1);self.assertEqual(w.activate(doc.id).session.df.A.iloc[0],'a')
    def test_sources_remain_protected_after_close(self):
        w=Workspace();doc=w.add(pd.DataFrame({'A':['a']}),sources=['source.csv']);w.close(doc.id);self.assertIn(str(Path('source.csv').resolve()),w.protected_paths)
    def test_link_is_read_only_refreshable_and_source_unchanged(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'ref.csv';path.write_text('A\none\n');w=Workspace();doc=w.add(pd.DataFrame({'A':['one']}),sources=[path],origin={'linked':True,'path':str(path),'sheet':'CSV'});self.assertTrue(doc.readonly);path.write_text('A\ntwo\n');w.refresh_link(doc.id);self.assertEqual(doc.session.df.A.iloc[0],'two');self.assertEqual(path.read_text(),'A\ntwo\n')
    def test_copy_columns_requires_same_row_count(self):
        with self.assertRaisesRegex(ValueError,'equal row counts'):transfer(pd.DataFrame({'A':['a','b']}),pd.DataFrame({'B':['b']}))
    def test_copy_columns_and_append_rows(self):
        a=pd.DataFrame({'A':['1','2']});b=pd.DataFrame({'B':['x','y']});out=transfer(a,b);self.assertEqual(list(out),['B','A']);self.assertEqual(b.columns.tolist(),['B']);out=transfer(a,a,mode='append');self.assertEqual(len(out),4)
    def test_copy_preserves_numeric_count_metadata(self):
        source=pd.DataFrame({'Count':[3]});source.attrs['workbench_numeric_columns']=['Count'];new=transfer(source,pd.DataFrame(),mode='replace');self.assertEqual(new.attrs['workbench_numeric_columns'],['Count']);joined=transfer(source,pd.DataFrame({'ID':['0012']}));self.assertEqual(joined.attrs['workbench_numeric_columns'],['Count'])
    def test_copy_selected_rows_to_new_table(self):
        out=transfer(pd.DataFrame({'A':['1','2'],'B':['x','y']}),pd.DataFrame(),['A'],[1],'replace');self.assertEqual(out.to_dict('list'),{'A':['2']})
    def test_copy_collision_rejected(self):
        with self.assertRaises(ValueError):transfer(pd.DataFrame({'A':['1']}),pd.DataFrame({'A':['2']}))
    def test_multisheet_export_preserves_ids_numeric_counts_and_hides_checks(self):
        frame=pd.DataFrame({'ID':['0012'],'Count':[3],'Review':['CHECK']});frame.attrs={'workbench_review_columns':['Review'],'workbench_numeric_columns':['Count']}
        with tempfile.TemporaryDirectory() as folder:
            dest=Path(folder)/'out.xlsx';write_workbook([('First',frame),('Second',pd.DataFrame({'Name':['José']}))],dest);book=load_workbook(dest);self.assertEqual(book.sheetnames,['First','Second']);self.assertEqual(book['First']['A2'].value,'0012');self.assertEqual(book['First']['B2'].data_type,'n');self.assertEqual(book['First'].max_column,2);book.close()
    def test_multisheet_export_rejects_source_and_alias(self):
        with tempfile.TemporaryDirectory() as folder:
            src=Path(folder)/'source.xlsx';src.write_bytes(b'original');alias=Path(folder)/'alias.xlsx';os.link(src,alias)
            for path in [src,alias]:
                with self.assertRaises(ValueError):write_workbook([('Data',pd.DataFrame({'A':['x']}))],path,[src])
            self.assertEqual(src.read_bytes(),b'original')
    def test_bad_sheet_names_preserve_prior_output(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'out.xlsx';path.write_bytes(b'old');frame=pd.DataFrame({'A':['x']})
            for tables in [[('Invalid/name',frame)],[('One',frame),('one',frame)]]:
                with self.assertRaises(ValueError):write_workbook(tables,path)
                self.assertEqual(path.read_bytes(),b'old')
    def test_multisheet_export_keeps_formula_like_text_inert(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'out.xlsx';write_workbook([('Data',pd.DataFrame({'Text':['=1+1']}))],path);book=load_workbook(path);self.assertEqual(book.active['A2'].data_type,'s');book.close()

class RecipeTests(unittest.TestCase):
    def test_save_reload_and_delete(self):
        with tempfile.TemporaryDirectory() as folder:
            store=RecipeStore(Path(folder)/'tools.json');recipe={'name':'Names','steps':[step('trim',['Name'])]};store.save(recipe);store.automatic('Names');self.assertEqual(RecipeStore(store.path).read()['automatic'],'Names');store.remove('Names');self.assertEqual(store.read()['recipes'],[]);self.assertIsNone(store.read()['automatic'])
    def test_replacing_saved_recipe_by_name(self):
        with tempfile.TemporaryDirectory() as folder:
            store=RecipeStore(Path(folder)/'tools.json');store.save({'name':'Names','steps':[step('trim',['Name'])]});store.save({'name':'names','steps':[step('upper',['Name'])]});self.assertEqual(len(store.read()['recipes']),1)
    def test_input_fields_exclude_generated_outputs(self):
        steps=[step('extract',['Answer'],output='LNumber'),step('combine',['Name','LNumber'],output='Combined')];self.assertEqual(input_fields(steps),['Answer','Name'])
    def test_mapping_reuses_same_tools_for_new_headers(self):
        recipe={'name':'Names','steps':[step('trim',['Name']),step('extract',['Answer'],output='LNumber')]};bound=bind_recipe(recipe,{'Name':'Customer','Answer':'Response'});out=execute(pd.DataFrame({'Response':['L12345678'],'Customer':[' Joe ']}),bound['steps']);self.assertEqual(out.Customer.iloc[0],'Joe');self.assertEqual(out.LNumber.iloc[0],'L12345678');self.assertEqual(recipe['steps'][0]['columns'],['Name'])
    def test_ambiguous_mapping_rejected(self):
        with self.assertRaises(ValueError):bind_recipe({'name':'Names','steps':[step('combine',['First','Last'],output='Name')]},{'First':'Same','Last':'Same'})
    def test_invalid_or_executable_recipes_rejected(self):
        for recipe in [{'name':'Bad','steps':[{'operation':'exec','code':'print(1)'}]},{'name':'','steps':[]},{'name':'Bad','steps':[{'operation':'trim','params':[]}]}]:
            with self.assertRaises(ValueError):validate_recipe(recipe)
    def test_store_contains_settings_no_table_values(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'tools.json';RecipeStore(path).save({'name':'Name repair','steps':[step('repair',['Name'])]});data=json.loads(path.read_text());self.assertEqual(data['format'],'data-workbench-tools');self.assertEqual(data['version'],1)

class RecipeExportTests(unittest.TestCase):
    def test_recipe_export_rejects_source_alias_and_wrong_extension(self):
        from workbench.core.recipes import write_recipe
        recipe={'name':'Trim','steps':[step('trim',['Name'])]}
        with tempfile.TemporaryDirectory() as folder:
            source=Path(folder)/'source.json';source.write_text('original');alias=Path(folder)/'alias.json';os.link(source,alias)
            with self.assertRaises(ValueError):write_recipe(recipe,alias,[source])
            with self.assertRaises(ValueError):write_recipe(recipe,Path(folder)/'output.csv')
            self.assertEqual(source.read_text(),'original')
    def test_recipe_export_is_portable_json(self):
        from workbench.core.recipes import write_recipe
        recipe={'name':'Trim','steps':[step('trim',['Name'])]}
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'workflow.json';write_recipe(recipe,path);data=json.loads(path.read_text());self.assertEqual(data['format'],'data-workbench-recipe');self.assertEqual(data['recipe'],recipe)
