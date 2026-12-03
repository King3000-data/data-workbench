import unittest
import pandas as pd
from workbench.core.text import match_many
from test_identity import customer,LEFT

class MultipleReferenceTests(unittest.TestCase):
    def entries(self):
        return [
            {'frame':pd.DataFrame({'Campus ID':['L12345678'],'Campus address':['example@school.edu']}),'mapping':{'id':'Campus ID','email':'Campus address'},'label':'Emails.csv'},
            {'frame':pd.DataFrame({'Student':['L87654321'],'Display name':['Aidan Coleman'],'Mobile':['4095554321']}),'mapping':{'id':'Student','full':'Display name','phone':'Mobile'},'label':'Contacts.xlsx'}]
    def test_different_files_and_headers(self):
        rows=pd.concat([customer(email='example@school.edu'),customer(name='Aidan Coleman')],ignore_index=True)
        out=match_many(rows,self.entries(),LEFT)
        self.assertEqual(out['Identity • Result'].tolist(),['L12345678','L87654321'])
        self.assertIn('Emails.csv',out['Identity • Sources'].iloc[0]);self.assertIn('Contacts.xlsx',out['Identity • Sources'].iloc[1])
    def test_priority_across_files(self):
        out=match_many(customer(email='example@school.edu',name='Aidan Coleman'),self.entries(),LEFT)
        self.assertEqual(out['Identity • Result'].iloc[0],'L12345678')
    def test_conflict_across_files(self):
        entries=self.entries();entries[1]['frame']['Mail']=['example@school.edu'];entries[1]['mapping']['email']='Mail'
        out=match_many(customer(email='example@school.edu'),entries,LEFT)
        self.assertEqual(out['Identity • Result'].iloc[0],'CHECK SLATE');self.assertIn('Contacts.xlsx',out['Identity • Sources'].iloc[0])
    def test_phone_only_reference(self):
        entries=self.entries()[1:];entries[0]['mapping'].pop('full')
        self.assertEqual(match_many(customer(phone='409-555-4321'),entries,LEFT,'phone')['Identity • Result'].iloc[0],'L87654321')
    def test_reference_requires_id_and_lookup(self):
        with self.assertRaises(ValueError):match_many(customer(email='x'),[],LEFT)
        entries=self.entries();entries[0]['mapping']={'id':'Campus ID'}
        with self.assertRaises(ValueError):match_many(customer(email='x'),entries,LEFT)
    def test_first_row_follows_file_order(self):
        entries=self.entries();entries[1]['frame']['Mail']=['example@school.edu'];entries[1]['mapping']['email']='Mail'
        out=match_many(customer(email='example@school.edu'),entries[::-1],LEFT,first_match=True)
        self.assertEqual(out['Identity • Result'].iloc[0],'L87654321')
