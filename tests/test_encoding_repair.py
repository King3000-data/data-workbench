import tempfile
from pathlib import Path
import unittest
import pandas as pd
from workbench.core.text import repair_text,repair_names,normalize
from workbench.core.files import read_table

class EncodingRepairTests(unittest.TestCase):
    def test_scripts_outside_old_replacement_list(self):
        for original in ['São Tomé','Łukasz Żółć','Αλέξανδρος','Мария','李明','山田太郎','김민수','😀','© € ™ … —']:
            with self.subTest(original=original):
                fixed,review,_=repair_text(original.encode('utf8').decode('latin1'))
                self.assertEqual(fixed,original);self.assertEqual(review,'Changed')
    def test_multiple_legacy_misdecodings(self):
        count=0
        for codec in ['cp1250','cp1251','cp1252','cp1253','cp1254','cp1257','iso8859-2','mac_roman','cp437']:
            for original in ['José','Мария','李明','😀']:
                try:broken=original.encode('utf8').decode(codec)
                except UnicodeError:continue
                with self.subTest(codec=codec,original=original):
                    self.assertEqual(repair_text(broken,misdecoded_as=codec)[0],original);count+=1
        self.assertGreater(count,15)
    def test_repeated_mojibake(self):
        value='José'
        for _ in range(3):value=value.encode('utf8').decode('latin1')
        self.assertEqual(repair_text(value)[0],'José')
    def test_mixed_good_and_bad(self):self.assertEqual(repair_text('José / Naâ€™Ryiah / 李明')[0],"José / Na'Ryiah / 李明")
    def test_nested_entities(self):self.assertEqual(repair_text('Na&amp;#x2019;Ryiah')[0],"Na'Ryiah")
    def test_valid_international_text_preserved(self):
        for value in ['José','Łukasz','Αλέξανδρος','Мария','李明','山田太郎','김민수','😀','ﬃ','ＡＢＣ']:
            self.assertEqual(repair_text(value)[0],value)
    def test_lost_char_not_guessed(self):
        fixed,note,details=repair_text('Jos�');self.assertEqual(fixed,'Jos�');self.assertEqual(note,'CHECK ENCODING');self.assertIn('U+FFFD',details)
    def test_custom_correction(self):
        fixed,note,details=repair_text('Jos�',[('Jos�','José')]);self.assertEqual(fixed,'José');self.assertEqual(note,'Changed');self.assertIn('User-defined',details)
    def test_custom_after_automatic(self):self.assertEqual(repair_text('Naâ€™Ryiah',[("Na'Ryiah","Na'ryiah")])[0],"Na'ryiah")
    def test_custom_remove_and_empty_find(self):
        self.assertEqual(repair_text('A|B',[('|','')])[0],'AB')
        with self.assertRaises(ValueError):repair_text('Test',[('','a')])
    def test_controls_flagged(self):self.assertEqual(repair_text('Jo\x00se')[1],'CHECK ENCODING')
    def test_details_and_unchanged_input(self):
        frame=pd.DataFrame({'Name':['JosÃ©']});before=frame.copy(deep=True);out=repair_names(frame,['Name'])
        self.assertIn('encode',out['Name • Repair details'].iloc[0]);pd.testing.assert_frame_equal(frame,before)
    def test_matching_normalization_remains_original(self):self.assertEqual(normalize('Naâ€™Ryiah'),"Na'Ryiah")
    def test_csv_bom_utf_encodings(self):
        with tempfile.TemporaryDirectory() as folder:
            for encoding in ['utf-8-sig','utf-16','utf-32']:
                path=Path(folder)/(encoding+'.csv');path.write_text('Name,ID\nJosé,00001234\n',encoding=encoding)
                df=read_table(path);self.assertEqual(df.Name.iloc[0],'José');self.assertEqual(df.ID.iloc[0],'00001234')
    def test_csv_explicit_legacy(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'sample.csv';path.write_bytes('Name\nJosé\n'.encode('cp1252'))
            self.assertEqual(read_table(path).Name.iloc[0],'José')  # Excel's Windows CSV opens on its own (7.20)
            self.assertEqual(read_table(path,encoding='cp1252').Name.iloc[0],'José')
            jp=Path(folder)/'jp.csv';jp.write_bytes('Name\n山田太郎\n'.encode('shift_jis'))
            with self.assertRaises(ValueError):read_table(jp)  # never guessed: Japanese read as Windows text would be garbage
    def test_csv_east_asian_encoding(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'sample.csv';path.write_bytes('Name\n山田太郎\n'.encode('shift_jis'))
            self.assertEqual(read_table(path,encoding='shift_jis').Name.iloc[0],'山田太郎')
    def test_unknown_codec(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'sample.csv';path.write_text('Name\nJosé\n')
            with self.assertRaises(ValueError):read_table(path,encoding='not-a-codec')

    def test_explicit_reversal_does_not_discard_bytes(self):
        value='José'
        fixed,note,_=repair_text(value,misdecoded_as='cp1252')
        self.assertEqual(fixed,value);self.assertEqual(note,'CHECK ENCODING')
    def test_explicit_other_intended_encoding(self):
        value='山田太郎'.encode('shift_jis').decode('latin1')
        self.assertEqual(repair_text(value,misdecoded_as='latin1',intended='shift_jis')[0],'山田太郎')
    def test_invalid_manual_codec(self):
        with self.assertRaises(ValueError):repair_text('Example',misdecoded_as='not-a-codec')
