import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts/ci'))
from wheel_metadata_layout import wheel_metadata_paths
class WheelLayoutTests(unittest.TestCase):
 def names(self):return ['example-1.0.dist-info/'+x for x in ['METADATA','WHEEL','RECORD']]
 def test_top_level(self):self.assertEqual(wheel_metadata_paths(self.names(),'example-1.0-py3-none-any.whl')[0],'example-1.0.dist-info/METADATA')
 def test_bundled_metadata_preserved(self):
  n=self.names()+['example/_vendor/dependency-2.0.dist-info/'+x for x in ['METADATA','WHEEL','RECORD']]
  self.assertEqual(wheel_metadata_paths(n,'example-1.0-py3-none-any.whl'),tuple(self.names()))
 def test_second_top_level_identity_denied(self):
  with self.assertRaises(ValueError):wheel_metadata_paths(self.names()+['other-1.0.dist-info/METADATA'],'example-1.0-py3-none-any.whl')
 def test_wrong_version_denied(self):
  with self.assertRaises(ValueError):wheel_metadata_paths(self.names(),'example-2.0-py3-none-any.whl')
 def test_missing_required_denied(self):
  for i in range(3):
   n=self.names();n.pop(i)
   with self.assertRaises(ValueError):wheel_metadata_paths(n,'example-1.0-py3-none-any.whl')
 def test_duplicate_required_denied(self):
  with self.assertRaises(ValueError):wheel_metadata_paths(self.names()+[self.names()[0]],'example-1.0-py3-none-any.whl')
 def test_normalized_name(self):
  n=[s.replace('example','example_package') for s in self.names()];self.assertEqual(wheel_metadata_paths(n,'example_package-1.0-py3-none-any.whl'),tuple(n))
if __name__=='__main__':unittest.main()
