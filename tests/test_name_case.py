import unittest
import pandas as pd
from workbench.core.text import capitalize_name,capitalize_names,repair_names

class NameCaseTests(unittest.TestCase):
    def test_given_examples(self):
        self.assertEqual(capitalize_name('jose Maria'),'Jose Maria')
        self.assertEqual(capitalize_name('Maria, gonzalez Jose'),'Maria, Gonzalez Jose')
    def test_first_middle_last(self):self.assertEqual(capitalize_name('jose luis gonzalez'),'Jose Luis Gonzalez')
    def test_all_caps(self):self.assertEqual(capitalize_name('JOSE MARIA'),'Jose Maria')
    def test_accented(self):self.assertEqual(capitalize_name('josé maría gonzález'),'José María González')
    def test_hyphens_and_punctuation(self):self.assertEqual(capitalize_name('  anna-maria,  pérez\tgarcía  '),'  Anna-Maria,  Pérez\tGarcía  ')
    def test_blank_and_null(self):self.assertEqual(capitalize_name(''),'');self.assertEqual(capitalize_name(None),'')
    def test_preserve_remaining_case_option(self):self.assertEqual(capitalize_name('jose McDonald',False),'Jose McDonald')
    def test_multiple_columns_no_mutation(self):
        data=pd.DataFrame({'First':['jose'],'Middle':['LUIS'],'Last':['gonzalez']});before=data.copy()
        out=capitalize_names(data,list(data.columns))
        self.assertEqual(out['First • Capitalized'].iloc[0],'Jose');self.assertEqual(out['Middle • Capitalized'].iloc[0],'Luis');self.assertEqual(out['Last • Capitalized'].iloc[0],'Gonzalez')
        pd.testing.assert_frame_equal(data,before)
    def test_apostrophes_and_mixed_case_flagged(self):
        out=capitalize_names(pd.DataFrame({'Name':["o'neill",'McDonald',"Na'ryiah"]}),['Name'])
        self.assertTrue(out['Name • Case review'].str.contains('CHECK NAME CASE').all())
        self.assertEqual(out['Name • Capitalized'].iloc[2],"Na'ryiah")
    def test_separate_from_repair(self):
        frame=pd.DataFrame({'Name':['jose Maria']})
        self.assertEqual(repair_names(frame,['Name'])['Name • Cleaned'].iloc[0],'jose Maria')
        out=capitalize_names(pd.DataFrame({'Name':['Naâ€™ryiah']}),['Name'])
        self.assertIn('CHECK ENCODING',out['Name • Case review'].iloc[0])
    def test_column_collision(self):
        out=capitalize_names(pd.DataFrame({'Name':['jose'],'Name • Capitalized':['keep']}),['Name'])
        self.assertEqual(out['Name • Capitalized'].iloc[0],'keep');self.assertEqual(out['Name • Capitalized (2)'].iloc[0],'Jose')
    def test_requires_columns(self):
        with self.assertRaises(ValueError):capitalize_names(pd.DataFrame(),[])
