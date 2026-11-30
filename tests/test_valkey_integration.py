import copy,hashlib,json,runpy
from pathlib import Path
import pytest
ROOT=Path(__file__).resolve().parents[1]
H='sha256:'+'a'*64
def good(tmp):
    (tmp/'chart.tgz').write_bytes(b'c');(tmp/'crds.yaml').write_bytes(b'd')
    sha=lambda b:hashlib.sha256(b).hexdigest()
    return {'schema_version':1,'activation_enabled':False,'chart':{'file':'chart.tgz','version':'10.20.0','sha256':sha(b'c')},'crds':{'file':'crds.yaml','sha256':sha(b'd')},
      'images':{'argocd':'quay.io/argoproj/argocd@'+H,'redis':'ghcr.io/sufiyannadeem/cloudforge-ai/valkey-core@sha256:'+'b'*64},'signed_release_controller_image':'ghcr.io/sufiyannadeem/cloudforge-ai/valkey-core@sha256:'+'b'*64,
      'evidence':{k:'e'*64 for k in('provenance_sha256','sbom_sha256','scanner_sha256','signature_sha256')},
      'sso':{'issuer':'https://sso.example.org','client_id':'x','secret_reference':'s','observer_group':'g'},
      'tls':{'server_secret':'a-server','repo_secret':'a-repo','redis_secret':'a-redis','trust_configmap':'a-trust','redis_client_secrets':{'server':'c-s','repo-server':'c-r','application-controller':'c-a'},'redis_probe_secret':'c-p'}}
def v():return runpy.run_path(str(ROOT/'scripts/prepare-argocd-security.py'))['validate']
def test_valid_contract_accepted(tmp_path):assert v()(good(tmp_path),tmp_path)
@pytest.mark.parametrize('mut',[
 lambda c:c['images'].__setitem__('redis','docker.io/library/redis@sha256:'+'b'*64),
 lambda c:c['images'].__setitem__('redis',c['images']['argocd']),
 lambda c:c['tls']['redis_client_secrets'].__setitem__('repo-server','c-s'),
 lambda c:c['tls'].__setitem__('redis_probe_secret','c-s'),
 lambda c:c['tls'].__setitem__('redis_secret','a-server'),
 lambda c:c['tls'].pop('redis_client_secrets'),
 lambda c:c['tls']['redis_client_secrets'].pop('application-controller'),
 lambda c:c.__setitem__('signed_release_controller_image','ghcr.io/sufiyannadeem/cloudforge-ai/valkey-core@sha256:'+'c'*64),
 lambda c:c.__setitem__('signed_release_controller_image',None)])
def test_contract_rejects_shared_or_wrong_identities(tmp_path,mut):
    c=good(tmp_path);mut(c)
    with pytest.raises(ValueError):v()(copy.deepcopy(c),tmp_path)
def test_bound_values_demand_mtls_valkey(tmp_path):
    r=runpy.run_path(str(ROOT/'scripts/prepare-argocd-security.py'))['bound_values'](good(tmp_path))['required_redis']
    assert r['mutual_tls'] and r['tls_only'] and not r['shared_private_key'] and 'valkey-core@' in r['image']
def test_controller_images_separate_from_application_signatures():
    t=json.loads((ROOT/'deploy/release/immutable-images.template.json').read_text())
    assert not {'valkey-core','argocd'} & t['images'].keys()
    assert 'controller_images' not in t
    assert 'controller_provenance' not in t and 'argocd_provenance' not in t
