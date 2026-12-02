"""Scan-only signed authority and a read-only, separately administered GitHub witness.

No keys are generated/read privately, no signatures or remote writes are made.
GitHub and enrolled custody administration are trusted: compromise of that domain
can defeat its no-force rules. This is not independent review or all-admin immunity.
"""
import base64
import hashlib
import json
import re
import subprocess
import time
from pathlib import Path
import urllib.request
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

OWNER_ROOT='1ea4291cb9c7f6e5136c08bd272e2e1742cd138593fddbe6db616baeab3844a5'
DOMAINS={k:('cloudforge-ai/historical-'+k+'/v1\n').encode() for k in ('activation','policy','revocation','recovery','promotion')}
IDS=frozenset('GL-'+str(i) for i in range(1,7));CLOSED=frozenset('GL-'+str(i) for i in range(1,5))
LIMITATIONS={'reuse':'UNKNOWN','kubernetes_scope':'UNRESOLVED','exhaustive_credential_copy_coverage':False,
 'historical_retirement_or_deletion_claimed':False,'aws_deployment':'Owner reports none to best knowledge; not independently verified'}


def require(ok,message):
    if not ok:raise ValueError(message)


def canonical(value):
    def check(v,depth=0):
        require(depth<=24,'JSON nesting budget')
        if v is None or type(v) is bool:return
        if type(v) is int:require(abs(v)<=2**53-1,'Integer range');return
        if isinstance(v,str):require(len(v)<=65536 and '\x00' not in v,'String budget');v.encode('utf-8');return
        if isinstance(v,list):
            require(len(v)<=4096,'Array budget')
            for x in v:check(x,depth+1)
            return
        if isinstance(v,dict):
            require(len(v)<=128 and all(isinstance(k,str) for k in v),'Object shape')
            for k,x in v.items():check(k,depth+1);check(x,depth+1)
            return
        raise ValueError('Unsupported canonical type')
    check(value)
    return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=True,allow_nan=False).encode()


def strict_json(raw):
    require(isinstance(raw,bytes) and len(raw)<=2*1024*1024,'Bounded JSON bytes required')
    def pairs(values):
        out={}
        for k,v in values:require(k not in out,'Duplicate JSON key');out[k]=v
        return out
    def invalid(*args):raise ValueError('Non-integer JSON number denied')
    value=json.loads(raw.decode('utf-8'),object_pairs_hook=pairs,parse_float=invalid,parse_constant=invalid)
    canonical(value);return value


def strict_report(raw):
    # Entropy floats are scanner DATA, never signed authority.
    require(isinstance(raw,bytes) and len(raw)<=8*1024*1024,'Report byte budget')
    def pairs(values):
        out={}
        for k,v in values:require(k not in out,'Duplicate report key');out[k]=v
        return out
    def invalid(*args):raise ValueError('Non-finite report number')
    value=json.loads(raw.decode('utf-8'),object_pairs_hook=pairs,parse_constant=invalid)
    json.dumps(value,allow_nan=False)
    require(isinstance(value,list),'Scanner report array required')
    return value


def record_digest(value):
    return sha(json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode())


def sha(raw):return hashlib.sha256(raw).hexdigest()
def digest(value):return sha(canonical(value))
def fields(value,names):require(isinstance(value,dict) and set(value)==set(names.split()),'Exact object fields required')
def integer(v):return type(v) is int and 0<=v<=2**53-1
def hex64(v):return isinstance(v,str) and re.fullmatch('[a-f0-9]{64}',v) is not None
def commit(v):return isinstance(v,str) and re.fullmatch('[a-f0-9]{40}',v) is not None


def public_key(pem):
    require(isinstance(pem,str),'Public key text required')
    key=serialization.load_pem_public_key(pem.strip().encode())
    require(isinstance(key,rsa.RSAPublicKey) and key.key_size in {2048,3072,4096},'RSA public key required');return key


def pin(pem):public_key(pem);return sha(pem.strip().encode())

def key_material(pem):
    numbers=public_key(pem).public_numbers()
    return numbers.n,numbers.e


def envelope(value,pem,kind):
    fields(value,'statement signature')
    require(isinstance(value['signature'],str) and re.fullmatch('[0-9a-f]+',value['signature']) is not None,'Signature encoding')
    try:public_key(pem).verify(bytes.fromhex(value['signature']),DOMAINS[kind]+canonical(value['statement']),padding.PKCS1v15(),hashes.SHA256())
    except Exception as error:raise ValueError('Untrusted '+kind+' signature') from error
    return value['statement']


def window(s,now,ttl,live=True):
    a,b=s['issued_at'],s['expires_at']
    require(integer(a) and integer(b) and 0<b-a<=ttl and a<=now,'Invalid authority window')
    if live:require(now<b,'Expired authority')


def enrollment(config,now,owner_root=OWNER_ROOT):
    fields(config,'schema_version activation_enabled repository custody keys scope_sha256 evidence_sha256 restrictions_sha256 activation')
    require(type(config['schema_version']) is int and config['schema_version']==1 and type(config['activation_enabled']) is bool,'Enrollment schema')
    if config['activation_enabled'] is False:return None
    repo=config['repository'];fields(repo,'id full_name owner_id')
    require(integer(repo['id']) and repo['id']>0 and integer(repo['owner_id']) and repo['owner_id']>0,'Repository identity')
    require(re.fullmatch('[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',repo['full_name']) is not None,'Repository name')
    keys=config['keys'];fields(keys,'owner custody recovery');pins=[pin(keys[k]) for k in ('owner','custody','recovery')]
    require(len(set(pins))==3 and len({key_material(keys[k]) for k in keys})==3 and pins[0]==owner_root,'Separate enrolled key domains required')
    c=config['custody'];fields(c,'repository id owner_id branch bootstrap_commit bootstrap_digest ruleset_ids max_records')
    require(re.fullmatch('[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',c['repository']) is not None,'Custody repository')
    require(integer(c['id']) and c['id']>0 and integer(c['owner_id']) and c['owner_id']>0 and c['owner_id']!=repo['owner_id'],'Separate custody ownership required')
    require(re.fullmatch('[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*',c['branch']) is not None,'Custody branch')
    require(commit(c['bootstrap_commit']) and hex64(c['bootstrap_digest']),'Pinned custody genesis required')
    require(isinstance(c['ruleset_ids'],list) and 1<=len(c['ruleset_ids'])<=4 and len(set(c['ruleset_ids']))==len(c['ruleset_ids']) and all(integer(i) and i>0 for i in c['ruleset_ids']),'Custody ruleset pins')
    require(integer(c['max_records']) and 1<=c['max_records']<=128,'Bounded custody history')
    require(hex64(config['scope_sha256']) and hex64(config['restrictions_sha256']),'Scope bindings')
    fields(config['evidence_sha256'],'rotation revocation session_invalidation all_consumer_inventory legacy_rejection replacement_positive historical_owner_attestation')
    require(all(hex64(v) for v in config['evidence_sha256'].values()),'Evidence hashes')
    activation=envelope(config['activation'],keys['owner'],'activation')
    fields(activation,'purpose configuration_sha256 issued_at expires_at release_authorization')
    require(activation['purpose']=='historical-scanner-activation' and activation['release_authorization'] is False,'Scanner-only activation')
    require(activation['configuration_sha256']==digest({k:v for k,v in config.items() if k!='activation'}),'Enrollment configuration changed')
    window(activation,now,365*86400);return config


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):raise ValueError('Custody redirect denied')


class GitHubAPI:
    """Fixed-origin bounded HTTPS GET. A readonly ephemeral token is optional."""
    def __init__(self,token=None):self.token=token
    def get(self,path):
        require(path.startswith('/repos/') and not any(c in path for c in ('\\','\r','\n','#')),'GitHub path')
        headers={'Accept':'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28','User-Agent':'CloudForge-historical-custody','Cache-Control':'no-cache'}
        if self.token:headers['Authorization']='Bearer '+self.token
        request=urllib.request.Request('https://api.github.com'+path,headers=headers,method='GET')
        with urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect()).open(request,timeout=15) as response:
            require(response.status==200,'Custody API status');raw=response.read(2*1024*1024+1)
        return strict_json(raw)


class GitHubCheckpoint:
    """Read an actual protected immutable commit chain, never a status flag.

    The distinct custody administrator and continuous GitHub no-force/no-delete
    enforcement are trust assumptions. Source admins must not administer custody.
    """
    def __init__(self,config,api):self.c=strict_json(canonical(config['custody']));self.api=api;self.seen=None
    def read(self):
        c=self.c;base='/repos/'+c['repository'];deadline=time.monotonic()+90
        def get(path):
            require(time.monotonic()<deadline,'Custody read deadline')
            return self.api.get(path)
        repo=get(base)
        require(integer(repo['id']) and integer(repo['owner']['id']) and repo['id']==c['id'] and repo['owner']['id']==c['owner_id'] and repo['private'] is False,'Custody repository identity/visibility')
        for identity in c['ruleset_ids']:
            rule=get(base+'/rulesets/'+str(identity))
            require(integer(rule['id']) and rule['id']==identity and rule['target']=='branch' and rule['enforcement']=='active' and rule['bypass_actors']==[],'Custody protection unavailable')
            require(rule['conditions']=={'ref_name':{'include':['refs/heads/'+c['branch']],'exclude':[]}},'Custody rule scope')
            require({'deletion','non_fast_forward','required_linear_history'}<=set(r['type'] for r in rule['rules']),'Custody append-only protection')
        head=get(base+'/git/ref/heads/'+c['branch'])['object'];require(head['type']=='commit' and commit(head['sha']),'Custody head')
        tip=head['sha'];cursor=tip;chain=[];visited=set()
        for _ in range(c['max_records']):
            require(cursor not in visited,'Custody ancestry cycle');visited.add(cursor)
            meta=get(base+'/git/commits/'+cursor);require(meta['sha']==cursor and commit(meta['tree']['sha']),'Custody commit identity')
            file=get(base+'/contents/checkpoint.json?ref='+cursor)
            require(file['type']=='file' and file['encoding']=='base64' and integer(file['size']) and file['size']<=1024*1024,'Custody snapshot blob')
            raw=base64.b64decode(file['content'].replace('\n',''),validate=True)
            require(len(raw)==file['size'] and file['sha']==hashlib.sha1(b'blob %d\0'%len(raw)+raw,usedforsecurity=False).hexdigest(),'Custody blob identity')
            chain.append(strict_json(raw))
            if cursor==c['bootstrap_commit']:break
            parents=meta['parents'];require(isinstance(parents,list) and len(parents)==1 and commit(parents[0]['sha']),'Custody must append linearly');cursor=parents[0]['sha']
        else:raise ValueError('Custody genesis missing or history budget exceeded')
        chain.reverse();require(digest(chain[0]['revocation']['statement'])==c['bootstrap_digest'],'Custody genesis changed')
        current=(len(chain)-1,tip)
        if self.seen is not None:require(current[0]>=self.seen[0] and (current[0]!=self.seen[0] or current[1]==self.seen[1]),'Custody rollback/equivocation')
        self.seen=current;return tip,chain


def verify_chain(config,chain,now):
    require(isinstance(chain,list) and 1<=len(chain)<=config['custody']['max_records'],'Custody record budget')
    owner=config['keys']['owner'];epoch=0;previous='0'*64;revoked_keys=set();revoked_policies=set();last_time=-1
    used_keys={key_material(config['keys'][k]) for k in config['keys']}
    for sequence,record in enumerate(chain):
        fields(record,'revocation policy recovery');r=envelope(record['revocation'],config['keys']['custody'],'revocation')
        fields(r,'purpose repository_id sequence previous_sha256 issued_at expires_at policy_sha256 owner_key_epoch revoked_keys revoked_policies')
        require(r['purpose']=='historical-revocation' and type(r['repository_id']) is int and r['repository_id']==config['repository']['id'],'Revocation domain')
        require(type(r['sequence']) is int and r['sequence']==sequence and r['previous_sha256']==previous,'Revocation chain rollback/replay')
        require(integer(r['issued_at']) and r['issued_at']>last_time,'Revocation time rollback');window(r,now,86400,sequence==len(chain)-1)
        for k in ('revoked_keys','revoked_policies'):require(isinstance(r[k],list) and all(hex64(x) for x in r[k]) and len(r[k])==len(set(r[k])),'Revocation set')
        require(revoked_keys<=set(r['revoked_keys']) and revoked_policies<=set(r['revoked_policies']),'Revocations cannot be undone')
        revoked_keys=set(r['revoked_keys']);revoked_policies=set(r['revoked_policies'])
        if record['recovery'] is not None:
            recovery=envelope(record['recovery'],config['keys']['recovery'],'recovery')
            fields(recovery,'purpose repository_id previous_epoch next_epoch previous_owner_sha256 new_owner_public_key effective_at expires_at')
            require(recovery['purpose']=='historical-owner-key-recovery' and type(recovery['repository_id']) is int and recovery['repository_id']==config['repository']['id'],'Recovery domain')
            require(type(recovery['previous_epoch']) is int and type(recovery['next_epoch']) is int and recovery['previous_epoch']==epoch and recovery['next_epoch']==epoch+1,'Recovery epoch rollback')
            require(recovery['previous_owner_sha256']==pin(owner) and pin(owner) in revoked_keys,'Old owner must be revoked')
            require(integer(recovery['effective_at']) and integer(recovery['expires_at']) and recovery['effective_at']<=r['issued_at']<recovery['expires_at']<=recovery['effective_at']+86400,'Recovery expiry')
            new=recovery['new_owner_public_key'];require(pin(new) not in {pin(owner),pin(config['keys']['recovery']),pin(config['keys']['custody'])}|revoked_keys,'Recovery key substitution')
            require(key_material(new) not in used_keys,'Recovered key material reused')
            used_keys.add(key_material(new));owner=new;epoch+=1
        require(type(r['owner_key_epoch']) is int and r['owner_key_epoch']==epoch,'Owner epoch mismatch')
        prior_policy=envelope(record['policy'],owner,'policy')
        require(prior_policy.get('purpose')=='historical-scanner-disposition' and prior_policy.get('release_authorization') is False and type(prior_policy.get('owner_key_epoch')) is int and prior_policy['owner_key_epoch']==epoch,'Historical policy purpose/epoch')
        require(r['policy_sha256']==digest(prior_policy),'Policy/checkpoint tampering');previous=digest(r);last_time=r['issued_at']
    require(pin(config['keys']['custody']) not in revoked_keys and pin(config['keys']['recovery']) not in revoked_keys,'Custody/recovery root revoked; re-enrollment required')
    return owner,epoch,revoked_keys,revoked_policies,chain[-1]


def verify_policy(config,record,owner,epoch,revoked_keys,revoked_policies,catalog,scanner_config,history,current,now):
    p=envelope(record['policy'],owner,'policy')
    fields(p,'purpose id repository anchor_commit issued_at expires_at catalog_sha256 scanner_config_sha256 record_hashes scope_sha256 evidence_sha256 restrictions_sha256 historical_limitations authority_kind independent_review reuse owner_key_epoch release_authorization')
    require(p['purpose']=='historical-scanner-disposition' and isinstance(p['id'],str) and re.fullmatch('[a-zA-Z0-9._-]{1,96}',p['id']) is not None,'Policy purpose/id')
    require(canonical(p['repository'])==canonical(config['repository']) and commit(p['anchor_commit']),'Policy repository/anchor')
    require(p['authority_kind']=='owner-attestation' and p['independent_review'] is False and p['reuse']=='UNKNOWN' and p['release_authorization'] is False,'Historical authority cannot escalate')
    require(type(p['owner_key_epoch']) is int and p['owner_key_epoch']==epoch and pin(owner) not in revoked_keys and digest(p) not in revoked_policies,'Revoked historical authority');window(p,now,30*86400)
    require(p['catalog_sha256']==sha(catalog) and p['scanner_config_sha256']==sha(scanner_config),'Catalog/scanner configuration changed')
    require(p['scope_sha256']==config['scope_sha256'] and p['evidence_sha256']==config['evidence_sha256'] and p['restrictions_sha256']==config['restrictions_sha256'],'Historical scope/evidence changed')
    require(canonical(p['historical_limitations'])==canonical(LIMITATIONS),'Historical limitations must be preserved')
    expected={r['id']:sorted([r['raw_record_sha256'],*r.get('hosted_record_sha256',[])]) for r in strict_json(catalog)['records'] if r['id'] in IDS}
    require(set(expected)==IDS and p['record_hashes']==expected,'Exact fingerprint catalog required');known={}
    for identity,values in expected.items():
        for h in values:require(hex64(h) and h not in known,'Ambiguous fingerprint');known[h]=identity
    require(isinstance(history,list) and len(history)==6 and isinstance(current,list) and current==[],'Full historical multiset and zero current secrets required');seen=[]
    for finding in history:
        identity=known.get(record_digest(finding));require(identity is not None and identity not in seen,'New/changed/duplicate secret finding');seen.append(identity)
    require(set(seen)==IDS,'Missing historical record');return p


class Evaluator:
    def __init__(self,config,checkpoint,clock=time.time,owner_root=OWNER_ROOT):
        self.clock=clock;self.owner_root=owner_root;self.config=strict_json(canonical(config))
        require(enrollment(self.config,int(clock()),owner_root) is not None,'Durable activation is disabled');self.checkpoint=checkpoint
    def begin(self):
        now=int(self.clock());enrollment(self.config,now,self.owner_root)
        tip,chain=self.checkpoint.read();state=verify_chain(self.config,chain,now)
        return now,tip,digest(chain),state
    def finish(self,session,*,catalog,scanner_config,history,current,source_sha,repository,git_source):
        started,tip,chain_hash,state=session;now=int(self.clock());require(now>=started,'Verification clock rollback');enrollment(self.config,now,self.owner_root)
        require(repository==self.config['repository']['full_name'] and commit(source_sha),'Checked source identity')
        owner,epoch,keys,policies,record=state;p=verify_policy(self.config,record,owner,epoch,keys,policies,catalog,scanner_config,history,current,now)
        actual=subprocess.check_output(['git','-C',str(git_source),'rev-parse',source_sha+'^{commit}'],env=_git_env(),text=True,timeout=15,stderr=subprocess.DEVNULL).strip();require(actual==source_sha,'Missing checked commit')
        require(subprocess.run(['git','-C',str(git_source),'merge-base','--is-ancestor',p['anchor_commit'],source_sha],env=_git_env(),capture_output=True,timeout=15).returncode==0,'Source outside historical anchor ancestry')
        tip_after,chain_after=self.checkpoint.read();require(tip_after==tip and digest(chain_after)==chain_hash,'Custody changed during scan')
        end=int(self.clock());require(end>=now,'Verification clock rollback');enrollment(self.config,end,self.owner_root);verify_chain(self.config,chain_after,end);window(p,end,30*86400)
        return {'closed_ids':sorted(CLOSED),'authority_kind':'durable-historical-owner-attestation','independent_review':False,'execution_allowed':False,
          'release_authorization':False,'source_sha':source_sha,'policy_sha256':digest(p),'checkpoint_commit':tip,
          'checkpoint_sha256':digest(record['revocation']['statement']),'finding_count':6,'current_tree_findings':0,
          'scanner_config_sha256':sha(scanner_config),'catalog_sha256':sha(catalog),'issued_at':end}


PROTECTED_PATHS=(
 'deploy/security/historical-dispositions.enrollment.json', '.gitleaks.toml',
 'deploy/readiness/phase3a/finding-dispositions.PROPOSED.json',
 'scripts/ci/historical_dispositions.py','scripts/ci/historical_scan.py',
 'scripts/ci/evaluate-gitleaks-gate.py','scripts/ci/require-main-security.py',
 'scripts/review-scanner-dispositions.py','scripts/durable-release.py','scripts/release-images.py',
 '.github/workflows/pr-gitleaks-verifier.yml','.github/workflows/ci.yml','.github/workflows/security.yml',
 '.github/workflows/release-images.yml','.github/workflows/consolidated-release-verification.yml',
 '.github/workflows/semantic-release-verification.yml')


def _git_env():
    env={k:v for k,v in __import__('os').environ.items() if not k.startswith('GIT_')}
    env.update(GIT_NO_REPLACE_OBJECTS='1',GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL=__import__('os').devnull)
    return env


def candidate_files(repository,revision):
    require(commit(revision),'Exact promotion SHA required')
    env=_git_env()
    out={}
    for path in PROTECTED_PATHS:
        raw=subprocess.check_output(['git','-C',str(repository),'show',revision+':'+path],env=env,timeout=15,stderr=subprocess.DEVNULL)
        require(len(raw)<=2*1024*1024,'Trust file byte budget');out[path]=raw
    return out


def verify_promotion(config,repository,revision,proof,now,trusted_root=None):
    # Read candidate Git objects as data; never execute a candidate verifier.
    root=Path(trusted_root) if trusted_root is not None else Path(__file__).resolve().parents[2]
    candidate=candidate_files(repository,revision)
    trusted={path:(root/path).read_bytes() for path in PROTECTED_PATHS}
    if candidate==trusted:return {'promotion_required':False,'activation_performed':False}
    require(proof is not None,'Offline recovery approval required for trust-root changes')
    statement=envelope(proof,config['keys']['recovery'],'promotion')
    fields(statement,'purpose repository_id source_sha current_configuration_sha256 candidate_files_sha256 issued_at expires_at release_authorization')
    require(statement['purpose']=='historical-trust-promotion' and type(statement['repository_id']) is int and statement['repository_id']==config['repository']['id'],'Trust promotion identity')
    require(statement['source_sha']==revision and statement['current_configuration_sha256']==digest(config),'Trust promotion replay/configuration mismatch')
    require(statement['candidate_files_sha256']=={path:sha(raw) for path,raw in candidate.items()} and statement['release_authorization'] is False,'Trust promotion content mismatch')
    window(statement,now,86400)
    proposed=strict_json(candidate['deploy/security/historical-dispositions.enrollment.json'])
    require(proposed.get('activation_enabled') is True,'Active authority cannot silently fall back to legacy mode')
    # A new owner/configuration requires both the current offline recovery proof
    # and its own bound activation signature. The caller performs no promotion.
    enrollment(proposed,now,owner_root=pin(proposed['keys']['owner']))
    require(proposed['repository']==config['repository'] and proposed['scope_sha256']==config['scope_sha256'] and proposed['evidence_sha256']==config['evidence_sha256'] and proposed['restrictions_sha256']==config['restrictions_sha256'],'Trust promotion cannot expand historical scope')
    return {'promotion_required':True,'source_sha':revision,'activation_performed':False,'candidate_configuration_sha256':digest(proposed)}
