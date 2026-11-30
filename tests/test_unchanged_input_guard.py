import json,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts/ci'))
from unchanged_input_guard import unchanged_inputs
class CacheGuardTests(unittest.TestCase):
 def test_observed_hash_detects_renamed_payload(self):
  pin='a'*64;self.assertEqual(len(unchanged_inputs([{'name':'different-name','sha256':pin}],[{'objects':[{'archive_path':'old-name.crate','observed_sha256':pin}]}])),1)
 def test_new_pin_is_not_mistaken_for_old_version(self):
  self.assertEqual(unchanged_inputs([{'name':'p','sha256':'a'*64}],[{'objects':[{'name':'p','sha256':'b'*64}]}]),[])
 def test_real_authorized_plan_contains_cached_rand(self):
  plan=json.loads((ROOT/'deploy/readiness/batch-11-9-remediation-replacements.PROPOSED.json').read_text())
  rand=next(o for o in plan['objects'] if o['name']=='rand')
  matches=unchanged_inputs(plan['objects'],[{'objects':[{'name':'rand','version':'0.9.3','observed_sha256':rand['sha256']}]}]);self.assertEqual([(x['name'],x['version']) for x in matches],[('rand','0.9.3')])
if __name__=='__main__':unittest.main()
