"""Synthetic keys and custody only; no real enrollment, signing or remote writes."""
import base64
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import runpy
import subprocess
import urllib.request
import pytest
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import padding,rsa
ROOT=Path(__file__).resolve().parents[1]
H=runpy.run_path(str(ROOT/'scripts/ci/historical_dispositions.py'))
S=runpy.run_path(str(ROOT/'scripts/ci/historical_scan.py'))
G=runpy.run_path(str(ROOT/'scripts/ci/evaluate-gitleaks-gate.py'))
NOW=1000


def key():
    private=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    return private,private.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo).decode().strip()


class Witness:
    def __init__(self,chain):self.chain=chain;self.tip='b'*40;self.reads=0;self.after=None
    def read(self):
        self.reads+=1
        if self.reads>1 and self.after:self.after(self)
        return self.tip,copy.deepcopy(self.chain)


@pytest.fixture
def env():
    class Env:pass
    e=Env();e.keys={k:key() for k in ('owner','custody','recovery')}
    e.sign=lambda kind,value,who=None:{'statement':copy.deepcopy(value),'signature':e.keys[who or {'activation':'owner','policy':'owner','revocation':'custody','recovery':'recovery'}[kind]][0].sign(H['DOMAINS'][kind]+H['canonical'](value),padding.PKCS1v15(),hashes.SHA256()).hex()}
    e.source=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
    e.catalog=(ROOT/'deploy/readiness/phase3a/finding-dispositions.PROPOSED.json').read_bytes();e.scanner=(ROOT/'.gitleaks.toml').read_bytes()
    e.history=json.loads((ROOT/'deploy/readiness/phase3a/history-gitleaks.redacted.json').read_bytes())
    e.config={'schema_version':1,'activation_enabled':True,'repository':{'id':1,'full_name':'test/source','owner_id':1},
      'keys':{k:v[1] for k,v in e.keys.items()},'scope_sha256':'a'*64,'restrictions_sha256':'b'*64,
      'evidence_sha256':{k:'c'*64 for k in ('rotation','revocation','session_invalidation','all_consumer_inventory','legacy_rejection','replacement_positive','historical_owner_attestation')},
      'custody':{'repository':'test/custody','id':2,'owner_id':2,'branch':'security-history','bootstrap_commit':'b'*40,'bootstrap_digest':None,'ruleset_ids':[8],'max_records':16},'activation':None}
    e.policy={'purpose':'historical-scanner-disposition','id':'synthetic-scan-only','repository':e.config['repository'],'anchor_commit':e.source,'issued_at':900,'expires_at':2000,
      'catalog_sha256':H['sha'](e.catalog),'scanner_config_sha256':H['sha'](e.scanner),
      'record_hashes':{r['id']:sorted([r['raw_record_sha256'],*r.get('hosted_record_sha256',[])]) for r in json.loads(e.catalog)['records'] if r['id'] in H['IDS']},
      'scope_sha256':e.config['scope_sha256'],'evidence_sha256':e.config['evidence_sha256'],'restrictions_sha256':e.config['restrictions_sha256'],
      'historical_limitations':copy.deepcopy(H['LIMITATIONS']),'authority_kind':'owner-attestation','independent_review':False,'reuse':'UNKNOWN','owner_key_epoch':0,'release_authorization':False}
    e.rev={'purpose':'historical-revocation','repository_id':1,'sequence':0,'previous_sha256':'0'*64,'issued_at':950,'expires_at':1800,'policy_sha256':H['digest'](e.policy),'owner_key_epoch':0,'revoked_keys':[],'revoked_policies':[]}
    e.record=lambda:{'policy':e.sign('policy',e.policy),'revocation':e.sign('revocation',e.rev),'recovery':None}
    def enroll():
        e.config['custody']['bootstrap_digest']=H['digest'](e.rev)
        activation={'purpose':'historical-scanner-activation','configuration_sha256':H['digest']({k:v for k,v in e.config.items() if k!='activation'}),'issued_at':900,'expires_at':10000,'release_authorization':False}
        e.config['activation']=e.sign('activation',activation)
    e.enroll=enroll;e.enroll();e.witness=Witness([e.record()]);e.root=H['pin'](e.keys['owner'][1]);e.clock=lambda:NOW
    def start():return H['Evaluator'](e.config,e.witness,clock=e.clock,owner_root=e.root)
    e.start=start
    def finish(v,session,**kw):
        args=dict(catalog=e.catalog,scanner_config=e.scanner,history=e.history,current=[],source_sha=e.source,repository='test/source',git_source=ROOT);args.update(kw)
        return v.finish(session,**args)
    e.finish=finish
    return e


def test_enabled_signed_history_only_decision(env):
    v=env.start();decision=env.finish(v,v.begin())
    assert decision['closed_ids']==['GL-1','GL-2','GL-3','GL-4']
    assert decision['execution_allowed'] is False and decision['release_authorization'] is False and decision['independent_review'] is False


@pytest.mark.parametrize('kind',['activation','policy','revocation','recovery'])
def test_signature_domains_cannot_be_replayed(env,kind):
    signed=env.sign(kind,env.policy)
    for other in H['DOMAINS']:
        if kind!=other:
            with pytest.raises(ValueError):H['envelope'](signed,env.keys[{'activation':'owner','policy':'owner','revocation':'custody','recovery':'recovery'}[kind]][1],other)


@pytest.mark.parametrize('attack',['expiry','future','ttl','scope','evidence','restrictions','limitations','reuse','independent','release','repository','epoch','fingerprint','missing-id','unknown-field','bad-signature'])
def test_owner_signed_policy_cannot_expand_scope(env,attack):
    p=env.policy
    if attack=='expiry':p['expires_at']=999
    elif attack=='future':p['issued_at']=1001
    elif attack=='ttl':p['expires_at']=p['issued_at']+30*86400+1
    elif attack=='scope':p['scope_sha256']='d'*64
    elif attack=='evidence':p['evidence_sha256']=dict(p['evidence_sha256'],rotation='d'*64)
    elif attack=='restrictions':p['restrictions_sha256']='d'*64
    elif attack=='limitations':p['historical_limitations']={}
    elif attack=='reuse':p['reuse']='NONE'
    elif attack=='independent':p['independent_review']=True
    elif attack=='release':p['release_authorization']=True
    elif attack=='repository':p['repository']={**p['repository'],'id':99}
    elif attack=='epoch':p['owner_key_epoch']=1
    elif attack=='fingerprint':p['record_hashes']['GL-1']=['f'*64]
    elif attack=='missing-id':p['record_hashes'].pop('GL-4')
    elif attack=='unknown-field':p['allow_new_secrets']=True
    env.rev['policy_sha256']=H['digest'](p);env.enroll();env.witness.chain=[env.record()]
    if attack=='bad-signature':env.witness.chain[0]['policy']['signature']='00'
    with pytest.raises(ValueError):
        v=env.start();env.finish(v,v.begin())


@pytest.mark.parametrize('attack',['new','changed','duplicate','missing','current','same-value-current','catalog','scanner'])
def test_every_new_or_changed_finding_denies(env,attack):
    history=copy.deepcopy(env.history);kwargs={}
    if attack=='new':history.append({'RuleID':'new-secret'})
    elif attack=='changed':history[0]['StartLine']=999
    elif attack=='duplicate':history[-1]=history[0]
    elif attack=='missing':history.pop()
    elif attack in {'current','same-value-current'}:kwargs['current']=[history[0]]
    elif attack=='catalog':kwargs['catalog']=env.catalog+b' '
    elif attack=='scanner':kwargs['scanner_config']=env.scanner+b'\n'
    v=env.start()
    with pytest.raises(ValueError):env.finish(v,v.begin(),history=history,**kwargs)


@pytest.mark.parametrize('attack',['expired','future','ttl','sequence','previous','unrevoke-key','unrevoke-policy','reordered','signature','custody-revoked','recovery-revoked'])
def test_revocation_freshness_chain_and_monotonicity(env,attack):
    first=env.record();r=copy.deepcopy(env.rev);r.update(sequence=1,previous_sha256=H['digest'](first['revocation']['statement']),issued_at=960)
    if attack=='expired':r['expires_at']=999
    elif attack=='future':r['issued_at']=1001
    elif attack=='ttl':r['expires_at']=r['issued_at']+86401
    elif attack=='sequence':r['sequence']=0
    elif attack=='previous':r['previous_sha256']='d'*64
    elif attack.startswith('unrevoke'):
        item='revoked_keys' if attack=='unrevoke-key' else 'revoked_policies';env.rev[item]=['d'*64];env.enroll();first=env.record();r['previous_sha256']=H['digest'](env.rev)
    elif attack=='custody-revoked':r['revoked_keys']=[H['pin'](env.keys['custody'][1])]
    elif attack=='recovery-revoked':r['revoked_keys']=[H['pin'](env.keys['recovery'][1])]
    second={'policy':env.sign('policy',env.policy),'revocation':env.sign('revocation',r),'recovery':None};chain=[first,second]
    if attack=='reordered':chain.reverse()
    if attack=='signature':second['revocation']['signature']='00'
    with pytest.raises(ValueError):H['verify_chain'](env.config,chain,NOW)


def test_policy_or_owner_revocation_denies(env):
    for field,value in [('revoked_keys',H['pin'](env.keys['owner'][1])),('revoked_policies',H['digest'](env.policy))]:
        env.rev[field]=[value];env.enroll();env.witness.chain=[env.record()]
        with pytest.raises(ValueError):
            v=env.start();env.finish(v,v.begin())


@pytest.mark.parametrize('attack',['head','contents','unavailable','clock','expires-during-read'])
def test_end_of_scan_rechecks_custody_and_time(env,attack):
    v=env.start();session=v.begin()
    if attack=='head':env.witness.after=lambda w:setattr(w,'tip','c'*40)
    elif attack=='contents':env.witness.after=lambda w:w.chain[0]['policy']['statement'].update(id='changed')
    elif attack=='unavailable':
        def fail(w):raise OSError('synthetic custody outage')
        env.witness.after=fail
    elif attack=='clock':v.clock=lambda:999
    else:env.witness.after=lambda w:setattr(v,'clock',lambda:2001)
    with pytest.raises((ValueError,OSError)):env.finish(v,session)


def test_configuration_cannot_replace_initial_trust_root(env):
    v=env.start();new=key();v.config['keys']['owner']=new[1]
    with pytest.raises(ValueError):v.begin()


def recovery_chain(env):
    new=key();env.keys['new']=new
    previous=env.record();p=copy.deepcopy(env.policy);p['owner_key_epoch']=1
    r=copy.deepcopy(env.rev);r.update(sequence=1,previous_sha256=H['digest'](env.rev),issued_at=960,owner_key_epoch=1,revoked_keys=[env.root],policy_sha256=H['digest'](p))
    recovery={'purpose':'historical-owner-key-recovery','repository_id':1,'previous_epoch':0,'next_epoch':1,'previous_owner_sha256':env.root,'new_owner_public_key':new[1],'effective_at':955,'expires_at':1200}
    record={'policy':env.sign('policy',p,'new'),'revocation':env.sign('revocation',r),'recovery':env.sign('recovery',recovery)}
    return [previous,record],recovery


def test_offline_recovery_root_rotates_revoked_owner_only(env):
    chain,recovery=recovery_chain(env);env.witness.chain=chain
    v=env.start();assert env.finish(v,v.begin())['release_authorization'] is False


@pytest.mark.parametrize('attack',['self-recovery','epoch','old-key','expiry','new-custody-key','missing-old-revocation','replay'])
def test_key_recovery_cannot_escalate_or_replay(env,attack):
    chain,rec=recovery_chain(env);r=chain[1]['revocation']['statement']
    if attack=='self-recovery':chain[1]['recovery']=env.sign('recovery',rec,'owner')
    elif attack=='epoch':rec['next_epoch']=2
    elif attack=='old-key':rec['previous_owner_sha256']='d'*64
    elif attack=='expiry':rec['expires_at']=959
    elif attack=='new-custody-key':rec['new_owner_public_key']=env.keys['custody'][1]
    elif attack=='missing-old-revocation':r['revoked_keys']=[]
    elif attack=='replay':chain.append(copy.deepcopy(chain[1]))
    if attack!='self-recovery':chain[1]['recovery']=env.sign('recovery',rec)
    chain[1]['revocation']=env.sign('revocation',r)
    with pytest.raises(ValueError):H['verify_chain'](env.config,chain,NOW)


@pytest.mark.parametrize('raw',[b'{"a":1,"a":2}',b'{"x":NaN}',b'{"x":1.5}',b'{"x":9007199254740992}',b'\xef\xbb\xbf{}',b'{"x":"\\ud800"}'])
def test_malformed_or_ambiguous_json_rejected(raw):
    with pytest.raises((ValueError,UnicodeError)):H['strict_json'](raw)


class API:
    def __init__(self,env,chain):
        self.calls=[];self.routes={};c=env.config['custody'];base='/repos/'+c['repository'];self.base=base
        self.routes[base]={'id':2,'owner':{'id':2},'private':False}
        self.routes[base+'/rulesets/8']={'id':8,'target':'branch','enforcement':'active','bypass_actors':[],
          'conditions':{'ref_name':{'include':['refs/heads/security-history'],'exclude':[]}},'rules':[{'type':k} for k in ('deletion','non_fast_forward','required_linear_history')]}
        ids=['b'*40,'c'*40]
        self.routes[base+'/git/ref/heads/security-history']={'object':{'type':'commit','sha':ids[len(chain)-1]}}
        for i,record in enumerate(chain):
            raw=H['canonical'](record)
            self.routes[base+'/git/commits/'+ids[i]]={'sha':ids[i],'tree':{'sha':'f'*40},'parents':[] if i==0 else [{'sha':ids[i-1]}]}
            self.routes[base+'/contents/checkpoint.json?ref='+ids[i]]={'type':'file','encoding':'base64','size':len(raw),'sha':hashlib.sha1(b'blob %d\0'%len(raw)+raw,usedforsecurity=False).hexdigest(),'content':base64.b64encode(raw).decode()}
    def get(self,path):self.calls.append(path);return copy.deepcopy(self.routes[path])


def test_github_checkpoint_validates_real_commit_blob_and_protection_shapes(env):
    api=API(env,[env.record()]);checkpoint=H['GitHubCheckpoint'](env.config,api)
    tip,chain=checkpoint.read();assert tip=='b'*40 and chain==[env.record()]
    assert all(p.startswith('/repos/test/custody') for p in api.calls)


@pytest.mark.parametrize('attack',['repo','owner','private','bypass','disabled','scope','force','blob','size','genesis','missing','parents'])
def test_custody_tampering_or_missing_protection_denies(env,attack):
    chain,rec=recovery_chain(env);api=API(env,chain);b=api.base
    if attack=='repo':api.routes[b]['id']=999
    elif attack=='owner':api.routes[b]['owner']['id']=1
    elif attack=='private':api.routes[b]['private']=True
    elif attack=='bypass':api.routes[b+'/rulesets/8']['bypass_actors']=[{'actor_id':1}]
    elif attack=='disabled':api.routes[b+'/rulesets/8']['enforcement']='disabled'
    elif attack=='scope':api.routes[b+'/rulesets/8']['conditions']['ref_name']['exclude']=['refs/heads/security-history']
    elif attack=='force':api.routes[b+'/rulesets/8']['rules']=[{'type':'deletion'}]
    elif attack=='blob':api.routes[b+'/contents/checkpoint.json?ref='+'c'*40]['sha']='0'*40
    elif attack=='size':api.routes[b+'/contents/checkpoint.json?ref='+'c'*40]['size']=2**24
    elif attack=='genesis':env.config['custody']['bootstrap_digest']='d'*64
    elif attack=='missing':api.routes.pop(b+'/rulesets/8')
    elif attack=='parents':api.routes[b+'/git/commits/'+'c'*40]['parents']=[{'sha':'b'*40},{'sha':'d'*40}]
    with pytest.raises((ValueError,KeyError)):H['GitHubCheckpoint'](env.config,api).read()


def test_custody_head_rollback_after_observation_denies(env):
    chain,rec=recovery_chain(env);api=API(env,chain);checkpoint=H['GitHubCheckpoint'](env.config,api);checkpoint.read()
    api.routes[api.base+'/git/ref/heads/security-history']['object']['sha']='b'*40
    with pytest.raises(ValueError,match='rollback'):checkpoint.read()


def test_disabled_enrollment_has_no_network_or_new_authority():
    config=H['strict_json']((ROOT/'deploy/security/historical-dispositions.enrollment.json').read_bytes())
    assert config['activation_enabled'] is False and H['enrollment'](config,NOW) is None
    with pytest.raises(ValueError):H['Evaluator'](config,None,clock=lambda:NOW)


def test_https_api_fixed_origin_readonly_no_redirect(monkeypatch):
    calls=[]
    class Response(io.BytesIO):status=200
    class Opener:
        def open(self,req,timeout):calls.append(req);return Response(b'{"id":2}')
    monkeypatch.setattr(urllib.request,'build_opener',lambda *a:Opener())
    assert H['GitHubAPI']('synthetic-readonly').get('/repos/test/custody')=={'id':2}
    assert calls[0].full_url=='https://api.github.com/repos/test/custody' and calls[0].method=='GET'
    with pytest.raises(ValueError):H['NoRedirect']().redirect_request(None,None,None,None,None,'https://evil.invalid')


def test_gate_disabled_preserves_legacy_denial(tmp_path):
    rc,result=G['evaluate_gate'](out_dir=tmp_path,history_report=G['ROOT']/'deploy/readiness/phase3a/history-gitleaks.redacted.json')
    assert rc==1 and result['independent_review'] is False


def test_gate_invalid_selected_enrollment_never_falls_back(tmp_path,monkeypatch):
    config=json.loads((ROOT/'deploy/security/historical-dispositions.enrollment.json').read_bytes());config['activation_enabled']=True
    path=tmp_path/'enrollment.json';path.write_text(json.dumps(config))
    monkeypatch.setitem(G['evaluate_gate'].__globals__,'DURABLE_ENROLLMENT',path)
    with pytest.raises(ValueError):G['evaluate_gate'](out_dir=tmp_path,history_report=G['ROOT']/'deploy/readiness/phase3a/history-gitleaks.redacted.json')


def test_exact_tree_export_ignores_attributes_and_never_follows_symlinks(tmp_path):
    repo=tmp_path/'repo';repo.mkdir();subprocess.run(['git','init','-q',repo],check=True)
    (repo/'.gitattributes').write_text('canary export-ignore\n');(repo/'canary').write_text('synthetic-visible')
    (repo/'link').symlink_to('/etc/passwd')
    subprocess.run(['git','-C',repo,'add','.'],check=True)
    subprocess.run(['git','-C',repo,'-c','user.name=Synthetic','-c','user.email=fixture@example.invalid','-c','commit.gpgsign=false','commit','-qm','synthetic tree'],check=True)
    revision=subprocess.check_output(['git','-C',repo,'rev-parse','HEAD'],text=True).strip();dest=tmp_path/'export';dest.mkdir()
    S['export_tree'](repo,revision,dest)
    assert (dest/'canary').read_text()=='synthetic-visible' and not (dest/'link').is_symlink()
    assert (dest/'link').read_text()=='/etc/passwd'


@pytest.mark.parametrize('pr_mode',[True,False])
def test_enabled_gate_uses_durable_decision_but_no_release_authority(env,tmp_path,monkeypatch,pr_mode):
    path=tmp_path/'enrollment.json';path.write_bytes(H['canonical'](env.config))
    history=tmp_path/'history.json';history.write_bytes(json.dumps(env.history).encode());current=tmp_path/'current.json';current.write_text('[]')
    api=API(env,[env.record()]);hooks=dict(H)
    hooks['enrollment']=lambda c,t:H['enrollment'](c,t,env.root)
    hooks['Evaluator']=lambda c,w,clock:H['Evaluator'](c,w,clock=clock,owner_root=env.root)
    hooks['GitHubAPI']=lambda token:api
    hooks['verify_promotion']=lambda *args:{'activation_performed':False}
    monkeypatch.setitem(G['evaluate_gate'].__globals__,'HISTORICAL',hooks)
    monkeypatch.setitem(G['evaluate_gate'].__globals__,'DURABLE_ENROLLMENT',path)
    monkeypatch.setitem(G['HISTORICAL_SCAN'],'run_scans',lambda *args:{'history':history,'current':current})
    monkeypatch.setenv('GITHUB_REPOSITORY','test/source')
    rc,result=G['evaluate_gate'](out_dir=tmp_path,expected_source=env.source,now=NOW,pr_mode=pr_mode,expected_pr_number=73,expected_base_ref='main')
    assert rc==0 and result['review_complete'] is True and result['release_authorization'] is False
    receipt=json.loads((tmp_path/'durable-decision.json').read_text())
    assert receipt['purpose']=='historical-scan-audit-only' and receipt['execution_allowed'] is False
    current.write_bytes(json.dumps([env.history[0]]).encode())
    with pytest.raises(ValueError):G['evaluate_gate'](out_dir=tmp_path,expected_source=env.source,now=NOW,pr_mode=True)


def test_inert_scans_reject_inline_allow_ignore_file_and_export_ignore(tmp_path):
    import string
    repo=tmp_path/'repo';repo.mkdir();subprocess.run(['git','init','-q',repo],check=True)
    canary=string.ascii_letters+string.digits
    (repo/'secret.txt').write_text('api_key = "'+canary+'" # gitleaks:allow\n')
    (repo/'.gitattributes').write_text('secret.txt export-ignore\n')
    (repo/'.gitleaksignore').write_text('secret.txt:generic-api-key:1\n')
    subprocess.run(['git','-C',repo,'add','.'],check=True)
    subprocess.run(['git','-C',repo,'-c','user.name=Synthetic','-c','user.email=fixture@example.invalid','-c','commit.gpgsign=false','commit','-qm','synthetic scan'],check=True)
    revision=subprocess.check_output(['git','-C',repo,'rev-parse','HEAD'],text=True).strip()
    reports=S['run_scans'](repo,revision,ROOT/'.gitleaks.toml',G['find_gitleaks'](),tmp_path/'reports','test/source')
    historical=json.loads(reports['history'].read_bytes())
    assert historical[0]['Link'].startswith('https://github.com/test/source/blob/'+revision+'/')
    for name in ('history','current'):
        findings=json.loads(reports[name].read_bytes())
        assert any(f['File'].endswith('secret.txt') for f in findings)


def test_durable_release_signature_is_not_existing_short_lived_authority(env):
    # Domain-separated lease envelopes cannot be repurposed as release/old closure.
    r=env.record()['policy'];p=env.policy
    with pytest.raises(ValueError):
        G['verify_solo_owner_closure'](policy={'mode':'solo-portfolio-credential-closure'},envelope=r,
            public_key_pem=env.keys['owner'][1],catalog_bytes=env.catalog,history_sha256='a'*64,now=NOW)


def test_report_floats_are_data_not_authority():
    assert H['strict_report'](b'[{"Entropy":3.5}]')==[{"Entropy":3.5}]
    with pytest.raises(ValueError):H['strict_json'](b'{"issued_at":3.5}')
    for raw in (b'[{"Entropy":NaN}]',b'[{"File":"a","File":"b"}]'):
        with pytest.raises(ValueError):H['strict_report'](raw)


def test_key_domains_reject_same_rsa_material_with_different_pem_encoding(env):
    env.config['keys']['custody']=env.keys['owner'][1].replace('\n','\r\n')
    env.enroll()
    with pytest.raises(ValueError,match='Separate'):env.start()


def test_recovery_rejects_retired_key_under_new_textual_pin(env):
    chain,rec=recovery_chain(env)
    rec['new_owner_public_key']=env.keys['owner'][1].replace('\n','\r\n')
    chain[1]['recovery']=env.sign('recovery',rec)
    with pytest.raises(ValueError,match='material'):H['verify_chain'](env.config,chain,NOW)


@pytest.mark.parametrize('field',['repository','historical_limitations'])
def test_signed_boolean_integer_confusion_denied(env,field):
    if field=='repository':env.policy['repository']={**env.policy['repository'],'id':True}
    else:env.policy['historical_limitations']={**env.policy['historical_limitations'],'exhaustive_credential_copy_coverage':0}
    env.rev['policy_sha256']=H['digest'](env.policy);env.enroll();env.witness.chain=[env.record()]
    with pytest.raises(ValueError):
        v=env.start();env.finish(v,v.begin())


@pytest.fixture
def promotion_source(env,tmp_path):
    trusted=tmp_path/'trusted';repo=tmp_path/'candidate';repo.mkdir();trusted.mkdir()
    for path in H['PROTECTED_PATHS']:
        raw=H['canonical'](env.config) if path.endswith('enrollment.json') else ('synthetic '+path).encode()
        for root in (trusted,repo):
            target=root/path;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(raw)
    (repo/'scripts/ci/historical_dispositions.py').write_text('synthetic changed verifier')
    subprocess.run(['git','init','-q',repo],check=True);subprocess.run(['git','-C',repo,'add','.'],check=True)
    subprocess.run(['git','-C',repo,'-c','user.name=Synthetic','-c','user.email=fixture@example.invalid','-c','commit.gpgsign=false','commit','-qm','synthetic promotion'],check=True)
    revision=subprocess.check_output(['git','-C',repo,'rev-parse','HEAD'],text=True).strip()
    hashes={k:H['sha'](v) for k,v in H['candidate_files'](repo,revision).items()}
    statement={'purpose':'historical-trust-promotion','repository_id':1,'source_sha':revision,'current_configuration_sha256':H['digest'](env.config),
      'candidate_files_sha256':hashes,'issued_at':950,'expires_at':1200,'release_authorization':False}
    return trusted,repo,revision,statement


def test_recovery_root_can_approve_exact_trust_promotion_without_activating(env,promotion_source):
    trusted,repo,revision,p=promotion_source
    proof=env.sign('promotion',p,'recovery')
    result=H['verify_promotion'](env.config,repo,revision,proof,NOW,trusted)
    assert result['promotion_required'] and result['activation_performed'] is False


@pytest.mark.parametrize('attack',['absent','owner-signed','wrong-sha','config','files','expired','release'])
def test_candidate_cannot_self_authorize_trust_root_changes(env,promotion_source,attack):
    trusted,repo,revision,p=promotion_source
    if attack=='wrong-sha':p['source_sha']='d'*40
    elif attack=='config':p['current_configuration_sha256']='d'*64
    elif attack=='files':p['candidate_files_sha256']['.gitleaks.toml']='d'*64
    elif attack=='expired':p['expires_at']=999
    elif attack=='release':p['release_authorization']=True
    proof=None if attack=='absent' else env.sign('promotion',p,'owner' if attack=='owner-signed' else 'recovery')
    with pytest.raises(ValueError):H['verify_promotion'](env.config,repo,revision,proof,NOW,trusted)


def test_workflows_pin_gitleaks_8_24_3_and_git_env_isolated(monkeypatch):
    for name in ('ci.yml','security.yml','pr-gitleaks-verifier.yml'):
        text=(ROOT/'.github/workflows'/name).read_text()
        assert 'gitleaks_8.24.3_linux_x64.tar.gz' in text
        assert '9991e0b2903da4c8f6122b5c3186448b927a5da4deef1fe45271c3793f4ee29c' in text
    monkeypatch.setenv('GIT_CONFIG_GLOBAL','/nonexistent/gitconfig')
    monkeypatch.setenv('GIT_REPLACE_OBJECTS','1')
    env_dict=H['_git_env']()
    assert env_dict['GIT_NO_REPLACE_OBJECTS']=='1'
    assert env_dict['GIT_CONFIG_NOSYSTEM']=='1'
    assert env_dict['GIT_CONFIG_GLOBAL']==os.devnull


def test_exact_sha_path_uses_hardened_scan_and_rejects_current_findings(env,tmp_path,monkeypatch):
    import string
    durable=runpy.run_path(str(ROOT/'scripts/durable-release.py'))
    priv,pub_pem=env.keys['owner'];pub_path=tmp_path/'owner.pub.pem';pub_path.write_text(pub_pem)
    pinned_sha=H['sha'](pub_pem.strip().encode())
    repo=tmp_path/'repo';repo.mkdir();subprocess.run(['git','init','-q',repo],check=True)
    canary=string.ascii_letters+string.digits
    (repo/'secret.txt').write_text('api_key = "'+canary+'" # gitleaks:allow\n')
    (repo/'.gitattributes').write_text('secret.txt export-ignore\n')
    (repo/'.gitleaksignore').write_text('secret.txt:generic-api-key:1\n')
    subprocess.run(['git','-C',repo,'add','.'],check=True)
    subprocess.run(['git','-C',repo,'-c','user.name=Synthetic','-c','user.email=fixture@example.invalid','-c','commit.gpgsign=false','commit','-qm','synthetic secret'],check=True)
    revision=subprocess.check_output(['git','-C',repo,'rev-parse','HEAD'],text=True).strip()
    monkeypatch.setenv('GITHUB_REPOSITORY','test/source')
    # Even when durable enrollment is disabled, history_report=None uses hardened inert scan and denies current-tree secrets.
    with pytest.raises(ValueError,match='Current-tree secret findings'):
        G['evaluate_gate'](out_dir=tmp_path/'out1',expected_source=revision,scan_source=repo,pr_mode=True,now=NOW)

    # Also test passing explicit history_report + non-empty current_report denies even with a valid PR closure.
    hist_path=tmp_path/'history.json';hist_path.write_bytes(json.dumps(env.history).encode())
    cur_path=tmp_path/'current.json';cur_path.write_bytes(json.dumps([env.history[0]]).encode())
    cond={'project':'cloudforge-local','namespace':'cf-cloudforge-local','synthetic_data':True,'customer_credentials':False,'external_ai':False,'protected_reserve_usd':'50.00','not_before':900,'expires_at':900+86400}
    pol={'mode':'solo-portfolio-pr-credential-closure','activation_enabled':True,'pr_number':73,'base_ref':'main','source_sha':revision,'owner_id':192711715,'issuer':'github','subject':'sufiyannadeem','owner_key_sha256':pinned_sha,'scope_sha256':'a'*64,'conditions':cond}
    ev={k:{'path':f'{k}.json','sha256':'b'*64} for k in ('rotation','revocation','session_invalidation','all_consumer_inventory','legacy_rejection','replacement_positive')}
    stmt={'purpose':'solo-portfolio-pr-credential-closure','authority_kind':'owner-attestation','pr_number':73,'base_ref':'main','source_sha':revision,'independent_review':False,'owner_id':192711715,'issuer':'github','subject':'sufiyannadeem','scope_sha256':'a'*64,'restrictions_sha256':H['sha'](durable['canonical'](cond)),'catalog_sha256':H['sha'](env.catalog),'raw_report_sha256':{'history_gitleaks':H['sha'](hist_path.read_bytes()),'history_gitleaks_records':G['history_records_digest'](env.history)},'finding_ids':['GL-1','GL-2','GL-3','GL-4'],'reuse':'UNKNOWN','issued_at':950,'expires_at':1050,'evidence':ev}
    sig=priv.sign(durable['canonical'](stmt),padding.PKCS1v15(),hashes.SHA256()).hex()
    closures=tmp_path/'closures.json';closures.write_text(json.dumps({'schema_version':1,'entries':{revision:{'policy':pol,'envelope':{'statement':stmt,'signature':sig}}}}))
    with pytest.raises(ValueError,match='Current-tree secret findings'):
        G['evaluate_gate'](out_dir=tmp_path/'out2',pr_closures_path=str(closures),solo_pubkey_path=str(pub_path),history_report=hist_path,current_report=cur_path,now=NOW,expected_source=revision,pr_mode=True,expected_pr_number=73,expected_base_ref='main',pinned_owner_key_sha256=pinned_sha)
    # Clean current_report preserves canonical GL-1..GL-6 signature verification.
    cur_path.write_text('[]')
    rc,res=G['evaluate_gate'](out_dir=tmp_path/'out3',pr_closures_path=str(closures),solo_pubkey_path=str(pub_path),history_report=hist_path,current_report=cur_path,now=NOW,expected_source=revision,pr_mode=True,expected_pr_number=73,expected_base_ref='main',pinned_owner_key_sha256=pinned_sha)
    assert rc==0 and res['authority_kind']=='owner-attestation-pr' and res['independent_review'] is False
