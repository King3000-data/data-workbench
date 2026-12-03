import unittest
import pandas as pd
from workbench.core.text import normalize,extract,repair_names,extract_ids,match_rows

LEFT={'name':'Customer Name','email':'Customer Email','phone':'Customer Phone','service':'Service','fallback':'L# Normalization'}
RIGHT={'id':'ID','email':'LUEmail','given':'First Name','surname':'Last Name','phone':'Phone'}

def customer(**fields):
    row={v:'' for v in LEFT.values()};row.update({LEFT[k]:v for k,v in fields.items()});return pd.DataFrame([row])

def reference():
    return pd.DataFrame([{'ID':'L12345678','LUEmail':'na@example.edu','First Name':"Na'Ryiah",'Last Name':'Holmes-Smith','Phone':'4095551234'},
                         {'ID':'L87654321','LUEmail':'aidan@example.edu','First Name':'Aidan','Last Name':'Coleman','Phone':'4095554321'}])

class IdentityTests(unittest.TestCase):
    def resolve(self,ref=None,**fields):
        return match_rows(customer(**fields),reference() if ref is None else ref,LEFT,RIGHT).iloc[0]
    def test_mojibake_apostrophe(self):self.assertEqual(normalize('Naâ€™Ryiah'),"Na'Ryiah")
    def test_preserve_accents_case(self):self.assertEqual(normalize('  José  de la Cruz  '),'José de la Cruz')
    def test_encoded_accents(self):self.assertEqual(normalize('JosÃ©'),'José')
    def test_entities_quotes(self):self.assertEqual(normalize('Na&#x20;Ryiah&nbsp;&amp; ‘A’'),"Na Ryiah & 'A'")
    def test_null(self):self.assertEqual(normalize(None),'')
    def test_last_colon(self):self.assertEqual(extract('Question 234: old 99: L12345678')[0],'L12345678')
    def test_extra_digits_review(self):self.assertIn('Extra digits',extract('1234567890')[1]);self.assertEqual(extract('1234567890')[0],'L12345678')
    def test_invalid_and_blank(self):self.assertEqual(extract('123')[0],'INVALID L#');self.assertEqual(extract('')[0],'')
    def test_ascii_digits_only(self):self.assertEqual(extract('１２３４５６７８')[0],'INVALID L#')
    def test_no_source_mutation(self):
        frame=pd.DataFrame({'Name':['Naâ€™Ryiah'],'L#':['Answer: 12345678']});original=frame.copy(deep=True)
        self.assertEqual(repair_names(frame,['Name']).iloc[0,2],"Na'Ryiah")
        extract_ids(frame,'L#');pd.testing.assert_frame_equal(frame,original)
    def test_no_column_overwrite(self):
        frame=pd.DataFrame({'Name':['Naâ€™Ryiah'],'Name • Cleaned':['Keep']})
        out=repair_names(frame,['Name']);self.assertEqual(out['Name • Cleaned'].iloc[0],'Keep');self.assertIn('Name • Cleaned (2)',out)
    def test_unrepairable_flag(self):self.assertEqual(repair_names(pd.DataFrame({'Name':['N�ryiah']}),['Name'])['Name • Review'].iloc[0],'CHECK ENCODING')
    def test_email_priority(self):self.assertEqual(self.resolve(email='NA@EXAMPLE.EDU',name='Aidan Coleman')['Identity • Result'],'L12345678')
    def test_formula_phone_email(self):self.assertEqual(self.resolve(phone='aidan@example.edu')['Identity • Result'],'L87654321')
    def test_phone_phone_option(self):
        out=match_rows(customer(phone='(409) 555-1234'),reference(),LEFT,RIGHT,'phone');self.assertEqual(out['Identity • Result'].iloc[0],'L12345678')
    def test_service_fallback(self):self.assertEqual(self.resolve(service='In-Person Continuing Student Appointment - Aidan Coleman')['Identity • Result'],'L87654321')
    def test_service_fallback_requires_both_blank(self):self.assertEqual(self.resolve(service='Virtual - Aidan Coleman',email='unmatched@example.com')['Identity • Result'],'CHECK SLATE')
    def test_cancellation_overrides_match(self):
        for value in ['Canceled appointment','Cancelled appt']:
            self.assertEqual(self.resolve(service=value,email='na@example.edu')['Identity • Result'],'DELETE')
    def test_apostrophe_hyphen(self):self.assertEqual(self.resolve(name='Naâ€™Ryiah Holmes')['Identity • Result'],'L12345678')
    def test_reordered_name(self):self.assertEqual(self.resolve(name='Coleman, Aidan')['Identity • Result'],'L87654321')
    def test_reverse_order(self):self.assertEqual(self.resolve(name='Coleman Aidan')['Identity • Result'],'L87654321')
    def test_hyphen_overlap_both_sides(self):self.assertEqual(self.resolve(name="Na'Ryiah Brown-Holmes")['Identity • Result'],'L12345678')
    def test_ambiguous_blocks_default(self):
        ref=reference();ref.loc[1,'LUEmail']='na@example.edu'
        self.assertEqual(self.resolve(ref,email='na@example.edu')['Identity • Result'],'CHECK SLATE')
        out=match_rows(customer(email='na@example.edu'),ref,LEFT,RIGHT,first_match=True)
        self.assertEqual(out['Identity • Result'].iloc[0],'L12345678')
    def test_duplicate_same_id_not_conflict(self):
        ref=pd.concat([reference().iloc[:1]]*2,ignore_index=True)
        self.assertEqual(self.resolve(ref,email='na@example.edu')['Identity • Result'],'L12345678')
    def test_fallback(self):self.assertEqual(self.resolve(fallback='L22222222')['Identity • Result'],'L22222222')
    def test_bad_fallback(self):
        for value in ['INVALID L#','L123','12345678','']:
            self.assertEqual(self.resolve(fallback=value)['Identity • Result'],'CHECK SLATE')
    def test_bad_reference_id(self):
        ref=reference();ref.loc[0,'ID']='INVALID L#';self.assertEqual(self.resolve(ref,email='na@example.edu')['Identity • Result'],'CHECK SLATE')
    def test_phone_reference_required(self):
        with self.assertRaises(ValueError):match_rows(customer(phone='123'),reference(),LEFT,{**RIGHT,'phone':''},'phone')

if __name__=='__main__':unittest.main()
