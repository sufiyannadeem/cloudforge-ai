#!/usr/bin/env python3
"""Inactive solo owner-attestation review. Never enterprise approval or gate activation."""
import copy
import hashlib
from pathlib import Path
import re
import runpy
import time

ROOT=Path(__file__).resolve().parents[1]
D=runpy.run_path(str(ROOT/'scripts/durable-release.py'))
REVIEW=runpy.run_path(str(ROOT/'scripts/review-scanner-dispositions.py'))
KINDS=frozenset({'rotation','revocation','session_invalidation','all_consumer_inventory','legacy_rejection','replacement_positive'})
IDS=frozenset({'GL-1','GL-2','GL-3','GL-4'})
CREDENTIALS=frozenset({'cloudforge-frontend-project','cloudforge-frontend-infrastructure','cloudforge-frontend-deployment',
    'cloudforge-frontend-aiops','cloudforge-frontend-finops','cloudforge-aiops-deployment','cloudforge-frontend-credentials'})

def sha(raw):return hashlib.sha256(raw).hexdigest()

class SoloCredentialClosureReview:
    """Protected callbacks only. No production loader, server route or gate imports this.

    Owner signatures attest responsibility, not independent observation. The existing
    enterprise evaluator is deliberately not modified. Missing real automated evidence
    or protected local checkpoint/revocation adapters denies even offline completion.
    """
    def __init__(self,policy,evidence_root,owner_key,catalog,revocations=None,checkpoint=None,evidence_verifier=None,enrollment_verifier=None):
        self.policy=copy.deepcopy(policy);self.root=Path(evidence_root).resolve(strict=True);self.key=Path(owner_key)
        self.catalog=Path(catalog);self.revocations=revocations;self.checkpoint=checkpoint;self.verify_evidence=evidence_verifier;self.verify_enrollment=enrollment_verifier
        p=policy;c=p['conditions'];expected={'project','namespace','synthetic_data','customer_credentials','external_ai',
            'protected_reserve_usd','not_before','expires_at','allowed_image_digests','teardown_scope_sha256'}
        if (p['mode']!='solo-portfolio-credential-closure' or p['activation_enabled']is not False
                or type(p['owner_id'])is not int or p['owner_id']<=0 or not p['issuer']or not p['subject']
                or set(c)!=expected or not re.fullmatch('[a-z0-9][a-z0-9-]{0,62}',c['project'])
                or c['namespace']!='cf-'+c['project']or c['synthetic_data']is not True
                or c['customer_credentials']is not False or c['external_ai']is not False
                or c['protected_reserve_usd']!='50.00'or any(type(c[k])is not int for k in ['not_before','expires_at'])
                or not 0<c['expires_at']-c['not_before']<=345600 or not c['allowed_image_digests']
                or any(not re.fullmatch('sha256:[0-9a-f]{64}',s)for s in c['allowed_image_digests'])
                or not re.fullmatch('[0-9a-f]{64}',c['teardown_scope_sha256'])
                or not re.fullmatch('[0-9a-f]{40}',p['source_sha'])
                or any(not re.fullmatch('[0-9a-f]{64}',p[k])for k in ['scope_sha256','owner_key_sha256','catalog_sha256','account_inventory_sha256'])
                or not p['expected_consumers']or len(set(p['expected_consumers']))!=len(p['expected_consumers'])):
            raise ValueError('Separate single-project four-day synthetic portfolio policy required')

    def _fresh(self,receipt,now):
        state=self.revocations()
        if (not 0<=now-state['checked_at']<=30 or state['source']!=self.policy['source_sha']
                or state['scope_sha256']!=self.policy['scope_sha256']or self.policy['owner_id']in state['reviewers']
                or receipt['receipt_id']in state['approval_ids']or self.policy['id']in state['approval_ids']):
            raise ValueError('Stale or revoked solo authority/receipt')
        return state

    def verify(self,envelope,reports,source_evidence=None):
        if not all(callable(v)for v in [self.revocations,self.checkpoint,self.verify_evidence,self.verify_enrollment]):
            raise ValueError('Actual protected evidence/checkpoint/revocation adapters missing')
        if set(envelope)!={'statement','signature','owner_enrollment'}:raise ValueError('Exact signed owner envelope required')
        now=int(time.time());p=self.policy;policy_hash=sha(D['canonical'](p));c=p['conditions'];r=envelope['statement']
        fields={'purpose','authority_kind','independent_review','owner_id','issuer','subject','source_sha','scope_sha256',
            'project','namespace','restrictions_sha256','catalog_sha256','raw_report_sha256','finding_ids','reuse',
            'receipt_id','issued_at','expires_at','sequence','previous_sha256','evidence'}
        if (set(r)!=fields or r['purpose']!='solo-portfolio-credential-closure'
                or r['authority_kind']!='owner-attestation'or r['independent_review']is not False
                or r['owner_id']!=p['owner_id']or type(r['owner_id'])is not int
                or any(r[k]!=p[k]for k in ['issuer','subject','source_sha','scope_sha256','catalog_sha256'])
                or any(r[k]!=c[k]for k in ['project','namespace'])
                or r['restrictions_sha256']!=sha(D['canonical'](c))or r['reuse']!='UNKNOWN'
                or len(r['finding_ids'])!=4 or set(r['finding_ids'])!=IDS
                or not isinstance(r['receipt_id'],str)or not re.fullmatch('[A-Za-z0-9._-]{1,128}',r['receipt_id'])
                or any(type(r[k])is not int for k in ['issued_at','expires_at','sequence'])
                or not c['not_before']<=r['issued_at']<=now<r['expires_at']<=c['expires_at']
                or not 0<r['expires_at']-r['issued_at']<=86400
                or set(r['evidence'])!=KINDS or set(reports)!={'history_gitleaks','working_gitleaks'}
                or sha(self.key.read_bytes())!=p['owner_key_sha256']
                or sha(self.catalog.read_bytes())!=p['catalog_sha256']):
            raise ValueError('Exact owner-attested credential/project/source scope required')
        enrolled={'owner_id':p['owner_id'],'issuer':p['issuer'],'subject':p['subject'],'public_key_sha256':p['owner_key_sha256'],
            'role':'portfolio-owner','purpose':'solo-portfolio-demo','source':p['source_sha'],'scope_sha256':p['scope_sha256'],
            'restrictions_sha256':r['restrictions_sha256']}
        if self.verify_enrollment(envelope['owner_enrollment'],p)!=enrolled:
            raise ValueError('Actual scoped portfolio owner enrollment missing')
        D['verify_signature'](D['canonical'](r),bytes.fromhex(envelope['signature']),self.key)
        self._fresh(r,now);head=self.checkpoint()
        if (type(head['sequence'])is not int or r['sequence']!=head['sequence']+1
                or r['previous_sha256']!=head['sha256']or not re.fullmatch('[0-9a-f]{64}',head['sha256'])):
            raise ValueError('Durable local checkpoint/replay mismatch')
        raw_hashes={k:sha(Path(v).read_bytes())for k,v in reports.items()}
        if raw_hashes!=r['raw_report_sha256']:raise ValueError('Raw reports changed')
        baseline=REVIEW['evaluate'](list(reports.values()),self.catalog,now=now,source_evidence=source_evidence)
        if (baseline['missing_findings']or any(x['status']=='DENIED'and x['id']not in IDS for x in baseline['findings'])):
            raise ValueError('New, duplicate, changed or undispositioned finding')
        paths={};hashes={}
        for kind,item in r['evidence'].items():
            if set(item)!={'path','sha256'}or not re.fullmatch('[0-9a-f]{64}',item['sha256']):raise ValueError('Exact evidence hash required')
            path=self.root/item['path']
            if Path(item['path']).is_absolute()or '..'in Path(item['path']).parts or any(q.is_symlink()for q in [path,*path.parents]if q.is_relative_to(self.root)):
                raise ValueError('Evidence path escape')
            path=path.resolve(strict=True)
            if not path.is_relative_to(self.root)or not path.is_file()or path.stat().st_size>64*1024*1024:raise ValueError('Bounded protected raw evidence required')
            if sha(path.read_bytes())!=item['sha256']:raise ValueError('Evidence changed')
            paths[kind]=path;hashes[kind]=item['sha256']
        expected={'source_sha':p['source_sha'],'scope_sha256':p['scope_sha256'],'project':c['project'],'namespace':c['namespace'],
            'evidence_sha256':hashes,'consumer_ids':sorted(p['expected_consumers']),
            'completed':{k:sorted(p['expected_consumers'])for k in KINDS},'unknown_consumers':[],
            'cross_project_or_pair_reuse':False,'used_synthetic_authentication':False,'raw_evidence_preserved':True,
            'credential_categories':sorted(CREDENTIALS),'account_inventory_sha256':p['account_inventory_sha256'],
            'all_accounts_invalidated':True,'session_revocation_failures':[],
            'teardown_scope_sha256':c['teardown_scope_sha256']}
        # This callback must authenticate actual operation/test evidence, not accept
        # JSON PASS flags or owner's signature as proof that operations occurred.
        proof=self.verify_evidence(paths,p)
        if not isinstance(proof,dict):raise ValueError('Authenticated automated evidence required')
        checked=proof.get('checked_at')
        if (type(checked)is not int or not 0<=int(time.time())-checked<=300
                or {k:v for k,v in proof.items()if k!='checked_at'}!=expected):
            raise ValueError('Actual fresh all-consumer operation/test verification missing')
        end=int(time.time());self._fresh(r,end)
        if (sha(D['canonical'](p))!=policy_hash or self.verify_enrollment(envelope['owner_enrollment'],p)!=enrolled
                or not 0<=end-checked<=300 or self.checkpoint()!=head or end>=r['expires_at']or sha(self.key.read_bytes())!=p['owner_key_sha256']
                or sha(self.catalog.read_bytes())!=p['catalog_sha256']
                or any(sha(path.read_bytes())!=hashes[k]for k,path in paths.items())
                or {k:sha(Path(v).read_bytes())for k,v in reports.items()}!=raw_hashes):
            raise ValueError('Evidence/checkpoint/authority changed during verification')
        return {'review_complete':True,'authority_kind':'owner-attestation','independent_review':False,
            'closed_findings_for_review_only':sorted(IDS),'execution_allowed':False,'gate_integration_enabled':False,
            'receipt_sha256':sha(D['canonical'](r)),
            'ledger_action':'No write/consumption. Future adapter must atomically append signed receipt to protected local ledger.',
            'limitation':'Local tamper evidence is not independent custody or protection against privileged-owner rollback.'}
