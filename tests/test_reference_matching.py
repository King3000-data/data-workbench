import tempfile
from pathlib import Path
import unittest
import pandas as pd
from openpyxl import load_workbook
from workbench.core.matching import match_values,count_duplicates
from workbench.core.files import data_only,write_copy

class ReferenceMatchingTests(unittest.TestCase):
    def refs(self):
        return [{'frame':pd.DataFrame({'Mail':['ONE','one','two'],'ID':['A','A','B']}),'left':['Email'],'right':['Mail'],'values':['ID'],'label':'File one'},
                {'frame':pd.DataFrame({'Person':['one','three'],'Number':['C','D']}),'left':['Email'],'right':['Person'],'values':['Number'],'label':'File two'}]
    def test_value_match_or_no_match(self):
        out=match_values(pd.DataFrame({'Email':['one','missing']}),self.refs(),'Match');self.assertEqual(out.Match.tolist(),['A; C','No match']);self.assertEqual(list(data_only(out)),['Email','Match'])
    def test_multiple_return_columns(self):
        refs=self.refs()[:1];refs[0]['frame']['Other']=['X','Y','Z'];refs[0]['values']=['ID','Other'];self.assertEqual(match_values(pd.DataFrame({'Email':['one']}),refs,'Match').Match.iloc[0],'A; X; Y')
    def test_blank_keys_not_matched(self):
        refs=[{'frame':pd.DataFrame({'Key':[''],'ID':['secret']}),'left':['Email'],'right':['Key'],'values':['ID']}];self.assertEqual(match_values(pd.DataFrame({'Email':['']}),refs,'Result').Result.iloc[0],'No match')
    def test_duplicates_current_file_other_rows(self):
        out=count_duplicates(pd.DataFrame({'Email':['one','one','two','']}),['Email'],'Count');self.assertEqual(out.Count.tolist(),[1,1,0,0])
    def test_duplicates_total_occurrences(self):self.assertEqual(count_duplicates(pd.DataFrame({'Email':['one','one','two']}),['Email'],'Count',total=True).Count.tolist(),[2,2,1])
    def test_duplicates_across_multiple_files(self):
        out=count_duplicates(pd.DataFrame({'Email':['one','one','two','missing']}),['Email'],'Count',self.refs());self.assertEqual(out.Count.tolist(),[4,4,1,0])
    def test_reference_only_count(self):
        out=count_duplicates(pd.DataFrame({'Email':['one','one']}),['Email'],'Count',self.refs(),include_main=False);self.assertEqual(out.Count.tolist(),[3,3])
    def test_composite_duplicate_keys(self):
        frame=pd.DataFrame({'Email':['one','one','one'],'Term':['A','B','A']});self.assertEqual(count_duplicates(frame,['Email','Term'],'Count').Count.tolist(),[1,0,1])
    def test_preserves_input(self):
        frame=pd.DataFrame({'Email':['one','missing']});before=frame.copy();match_values(frame,self.refs(),'Result');count_duplicates(frame,['Email'],'Count',self.refs());pd.testing.assert_frame_equal(frame,before)
    def test_counts_are_numeric_in_excel(self):
        out=count_duplicates(pd.DataFrame({'Email':['one','one']}),['Email'],'Count')
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'result.xlsx';write_copy(out,path,[]);book=load_workbook(path);self.assertEqual(book.active['B2'].data_type,'n');self.assertEqual(book.active['B2'].value,1);book.close()
    def test_reference_keys_must_follow_same_duplicate_definition(self):
        with self.assertRaises(ValueError):count_duplicates(pd.DataFrame({'Email':['one'],'Name':['Other']}),['Name'],'Count',self.refs())
    def test_blank_return_is_no_match_with_separate_reason(self):
        refs=[{'frame':pd.DataFrame({'Mail':['one'],'ID':['']}),'left':['Email'],'right':['Mail'],'values':['ID']}]
        out=match_values(pd.DataFrame({'Email':['one']}),refs,'Result');self.assertEqual(out.Result.iloc[0],'No match');self.assertIn('blank return',out['Result • Review'].iloc[0])
