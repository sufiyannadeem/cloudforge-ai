"""Security invariants for credential-free local Compose and retained AWS IRSA."""
import json,os,re,shutil,subprocess,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class LocalCredentialIsolation(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  if not shutil.which('docker'):raise unittest.SkipTest('Docker Compose CLI required; no daemon needed')
  text=(ROOT/'docker-compose.yml').read_text();env={k:v for k,v in os.environ.items() if not k.startswith('AWS_')}
  for name in re.findall(r'\$\{([A-Z][A-Z0-9_]*):\?',text):env[name]='/tmp/synthetic-tls-fixture' if name.endswith('_FILE') else 'synthetic-test-value-not-a-secret'
  env.update(AWS_ACCESS_KEY_ID='SYNTHETIC_STATIC_TRAP',AWS_SECRET_ACCESS_KEY='SYNTHETIC_STATIC_TRAP',AWS_SESSION_TOKEN='SYNTHETIC_STATIC_TRAP',AWS_PROFILE='synthetic-trap')
  p=subprocess.run(['docker','compose','--project-directory',str(ROOT),'--env-file','/dev/null','-f',str(ROOT/'docker-compose.yml'),'config','--format','json'],env=env,capture_output=True,text=True)
  if p.returncode:raise AssertionError('Synthetic Compose rendering failed (no credentials or daemon used)')
  cls.services=json.loads(p.stdout)['services']
 def test_no_ambient_aws_credential_provider(self):
  for name in ['infrastructure-service','deployment-service','aiops-service','finops-service']:
   with self.subTest(service=name):
    e=self.services[name]['environment'];self.assertFalse(set(e)&{'AWS_ACCESS_KEY_ID','AWS_SECRET_ACCESS_KEY','AWS_SESSION_TOKEN','AWS_PROFILE','AWS_ROLE_ARN','AWS_WEB_IDENTITY_TOKEN_FILE','AWS_CONTAINER_CREDENTIALS_FULL_URI','AWS_CONTAINER_CREDENTIALS_RELATIVE_URI'});self.assertEqual(e['AWS_CONFIG_FILE'],'/dev/null');self.assertEqual(e['AWS_SHARED_CREDENTIALS_FILE'],'/dev/null');self.assertEqual(e['AWS_EC2_METADATA_DISABLED'],'true');self.assertEqual(e['BOTO_CONFIG'],'/dev/null')
 def test_no_developer_aws_mount(self):
  for name,s in self.services.items():
   for v in s.get('volumes',[]):self.assertNotEqual(v['target'],'/home/appuser/.aws',name)
 def test_workspaces_and_kube_volumes_remain(self):
  self.assertIn('/var/lib/cloudforge/terraform',{x['target'] for x in self.services['infrastructure-service']['volumes']});self.assertIn('/var/lib/cloudforge/kube',{x['target'] for x in self.services['deployment-service']['volumes']})
 def test_local_execution_and_billing_stay_disabled(self):
  self.assertEqual(self.services['infrastructure-service']['environment']['TERRAFORM_READ_ONLY'],'true');self.assertEqual(self.services['deployment-service']['environment']['DEPLOYMENT_EXECUTOR'],'simulated');self.assertEqual(self.services['aiops-service']['environment']['AI_PROVIDER'],'mock');self.assertEqual(self.services['finops-service']['environment']['CLOUDFORGE_AWS_BILLING_ENABLED'],'false')
 def test_template_does_not_recommend_long_lived_keys(self):
  t=(ROOT/'.env.example').read_text();self.assertNotIn('Standard Access Keys',t);self.assertNotIn('~/.aws mounted',t);self.assertNotRegex(t,r'(?m)^AWS_(ACCESS_KEY_ID|SECRET_ACCESS_KEY|SESSION_TOKEN|PROFILE)=');self.assertIn('IRSA',t)
 def test_production_scoped_irsa_capability_retained(self):
  runtime=(ROOT/'infrastructure/terraform/bootstrap/iam.tf').read_text();db=(ROOT/'infrastructure/terraform/environments/dev/workload_database.tf').read_text();self.assertIn('sts:AssumeRoleWithWebIdentity',runtime);self.assertIn('system:serviceaccount:cloudforge:',runtime);self.assertIn('rds-db:connect',db);self.assertIn('sts:AssumeRoleWithWebIdentity',db)
if __name__=='__main__':unittest.main(verbosity=2)
