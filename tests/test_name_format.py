import unittest
import pandas as pd
from workbench.core.text import clean_name_punctuation,order_full_name,reorder_names

class NameFormatTests(unittest.TestCase):
    def clean(self,value):return clean_name_punctuation(pd.DataFrame({'Name':[value]}),['Name'])
    def test_word_end_apostrophe(self):self.assertEqual(self.clean("Marce'")['Name • Punctuation cleaned'].iloc[0],'Marce')
    def test_internal_apostrophe(self):self.assertEqual(self.clean("T'thlak")['Name • Punctuation cleaned'].iloc[0],"T'thlak")
    def test_multiple_name_parts(self):self.assertEqual(self.clean("Marce' T'thlak, Jose’")['Name • Punctuation cleaned'].iloc[0],"Marce T'thlak, Jose")
    def test_preserve_hyphens_accents(self):self.assertEqual(self.clean('José-Marie O’Neill')['Name • Punctuation cleaned'].iloc[0],'José-Marie O’Neill')
    def test_unknown_retained_and_flagged(self):
        out=self.clean('Marce?');self.assertEqual(out['Name • Punctuation cleaned'].iloc[0],'Marce?');self.assertIn('CHECK NAME PUNCTUATION',out['Name • Punctuation review'].iloc[0])
    def test_apostrophe_removal_optional(self):self.assertEqual(clean_name_punctuation(pd.DataFrame({'Name':["Marce'"]}),['Name'],False)['Name • Punctuation cleaned'].iloc[0],"Marce'")
    def test_blank_punctuation(self):self.assertEqual(self.clean('')['Name • Punctuation cleaned'].iloc[0],'')
    def test_given_to_surname(self):self.assertEqual(order_full_name('Jose Maria Gonzalez')[0],'Gonzalez, Jose Maria')
    def test_already_surname_skipped(self):self.assertEqual(order_full_name('Gonzalez, Jose Maria')[0],'Gonzalez, Jose Maria')
    def test_surname_to_given(self):self.assertEqual(order_full_name('Gonzalez, Jose Maria','given_first')[0],'Jose Maria Gonzalez')
    def test_already_given_skipped(self):self.assertEqual(order_full_name('Jose Maria Gonzalez','given_first')[0],'Jose Maria Gonzalez')
    def test_compound_surname_word_count(self):
        fixed,note=order_full_name('Maria de la Cruz',surname_words=3);self.assertEqual(fixed,'de la Cruz, Maria');self.assertIn('CHECK NAME ORDER',note)
    def test_multiple_commas_not_guessed(self):
        fixed,note=order_full_name('Smith, John, Jr.','given_first');self.assertEqual(fixed,'Smith, John, Jr.');self.assertIn('CHECK NAME ORDER',note)
    def test_suffix_not_guessed(self):self.assertIn('CHECK NAME ORDER',order_full_name('John Smith Jr.')[1])
    def test_mononym_not_guessed(self):self.assertEqual(order_full_name('Marce')[0],'Marce');self.assertIn('CHECK NAME ORDER',order_full_name('Marce')[1])
    def test_missing_part(self):self.assertIn('CHECK NAME ORDER',order_full_name('Smith,','given_first')[1])
    def test_blank_name(self):self.assertEqual(order_full_name(''),('','Blank'))
    def test_separate_columns_both_orders(self):
        data=pd.DataFrame({'First':['Maria'],'Middle':['Elena'],'Last':['de la Cruz']});before=data.copy()
        out=reorder_names(data,first='First',middle='Middle',last='Last');self.assertEqual(out['Name • Last, First Middle'].iloc[0],'de la Cruz, Maria Elena')
        out=reorder_names(data,'given_first',first='First',middle='Middle',last='Last');self.assertEqual(out['Name • First Middle Last'].iloc[0],'Maria Elena de la Cruz')
        pd.testing.assert_frame_equal(data,before)
    def test_optional_middle(self):
        out=reorder_names(pd.DataFrame({'First':['Marce'],'Last':["T'thlak"]}),first='First',last='Last');self.assertEqual(out['Name • Last, First Middle'].iloc[0],"T'thlak, Marce")
    def test_requires_distinct_columns(self):
        with self.assertRaises(ValueError):reorder_names(pd.DataFrame({'Name':['Jose']}),first='Name',last='Name')
