import unittest
import pandas as pd
from workbench.core.history import TableSession

class EditingTests(unittest.TestCase):
    def setUp(self):
        self.s=TableSession();self.original=pd.DataFrame({'Name':['José','Maria','Jose'],'Level':['UG','GR','UG'],'Hours':['10','20','30']});self.s.reset(self.original)
    def test_chained_undo_redo(self):
        self.s.set_cells([0,2],['Name'],'Joe');self.s.delete_rows([1]);self.assertEqual(len(self.s.df),2)
        self.s.undo();self.assertEqual(len(self.s.df),3);self.s.undo();pd.testing.assert_frame_equal(self.s.df,self.original)
        self.s.redo();self.s.redo();self.assertEqual(self.s.df.Name.tolist(),['Joe','Joe'])
    def test_new_edit_clears_redo(self):
        self.s.delete_rows([1]);self.s.undo();self.s.rename({'Name':'Student'});self.assertFalse(self.s.redo())
    def test_input_unchanged(self):self.s.set_cells([0],['Name'],'Other');self.assertEqual(self.original.Name.iloc[0],'José')
    def test_bulk_cell_cross_product(self):
        self.s.set_cells([0,2],['Name','Hours'],'X');self.assertEqual(self.s.df.loc[[0,2],['Name','Hours']].values.tolist(),[['X','X'],['X','X']])
    def test_column_delete_undo(self):
        self.s.delete_columns(['Name','Hours']);self.assertEqual(list(self.s.df),['Level']);self.s.undo();self.assertEqual(list(self.s.df),list(self.original))
    def test_multi_rename_and_filter(self):
        self.s.filters={'Name':{'mode':'contains','value':'jos'}};self.s.rename({'Name':'Student','Level':'Academic Level'});self.assertIn('Student',self.s.filters);self.s.undo();self.assertIn('Name',self.s.filters)
    def test_rename_collision_rejected_without_history(self):
        with self.assertRaises(ValueError):self.s.rename({'Name':'Level'})
        self.assertFalse(self.s.undo_stack);pd.testing.assert_frame_equal(self.s.df,self.original)
    def test_drag_multiple_columns(self):
        self.s.move(['Name','Level'],None);self.assertEqual(list(self.s.df),['Hours','Name','Level']);self.s.undo();self.assertEqual(list(self.s.df),list(self.original))
    def test_filters_combine_independently(self):
        self.s.filters={'Level':{'mode':'values','values':['UG']},'Hours':{'mode':'>','value':'15'}};self.assertEqual(self.s.visible(),[2]);self.assertEqual(len(self.s.df),3)
    def test_literal_global_search_all_columns(self):
        self.s.query='gr';self.assertEqual(self.s.visible(),[1]);self.s.query='.';self.assertEqual(self.s.visible(),[])
    def test_search_and_filter(self):
        self.s.query='jos';self.s.filters={'Hours':{'mode':'>','value':'20'}};self.assertEqual(self.s.visible(),[2])
    def test_empty_value_selection_means_no_rows(self):
        self.s.filters={'Name':{'mode':'values','values':[]}};self.assertEqual(self.s.visible(),[])
    def test_text_and_blank_filters(self):
        self.s.reset(pd.DataFrame({'A':['','abc','Abc',None]}));self.s.filters={'A':{'mode':'blank'}};self.assertEqual(self.s.visible(),[0,3]);self.s.filters={'A':{'mode':'equals','value':'abc'}};self.assertEqual(self.s.visible(),[1,2])
    def test_bad_numeric_filter(self):
        self.s.filters={'Hours':{'mode':'>','value':'text'}}
        with self.assertRaises(ValueError):self.s.visible()
    def test_delete_filtered_rows_keeps_other_records(self):
        self.s.filters={'Level':{'mode':'equals','value':'GR'}};self.s.delete_rows(self.s.visible());self.assertEqual(self.s.df.Name.tolist(),['José','Jose']);self.s.undo();self.assertEqual(self.s.visible(),[1])
    def test_attrs_preserved(self):
        self.s.df.attrs={'test':'value'};self.s.delete_rows([0]);self.assertEqual(self.s.df.attrs,{'test':'value'})
    def test_no_op_no_history(self):self.s.commit(self.s.df);self.assertFalse(self.s.undo_stack)
    def test_history_bound(self):
        self.s.limit=3
        for n in range(10):self.s.set_cells([0],['Name'],str(n))
        self.assertEqual(len(self.s.undo_stack),3)
    def test_scoped_tool_merge_in_place(self):
        from workbench.core.text import capitalize_names,merge_tool_result
        base=pd.DataFrame({'Name':['jose','maria']});result=capitalize_names(base.loc[[1]],['Name'])
        out=merge_tool_result(base,result,{'Name':'Name • Capitalized'},[1]);self.assertEqual(out.Name.tolist(),['jose','Maria']);self.assertNotIn('Name • Capitalized',out)
        self.assertEqual(base.Name.tolist(),['jose','maria'])
