"""Separate owner-enrolled portfolio foundation. No routes or execution permission.

Never use this controller/key enrollment for enterprise or restricted acceptance.
"""
import base64
import hashlib
from pathlib import Path
import runpy
import re
import time

ROOT=Path(__file__).resolve().parents[2]
D=runpy.run_path(str(ROOT/'scripts/durable-release.py'))
R=runpy.run_path(str(ROOT/'services/security-runtime/release_reconciliation.py'))
canonical=D['canonical']


class PortfolioBoundary:
    def __init__(self,controller,gates,policy,enrollment_reader,contract_verifier,teardown_verifier,security_verifier):
        self.controller,self.gates,self.policy=controller,gates,policy
        self.enrollment_reader,self.contract_verifier,self.teardown_verifier,self.security_verifier=enrollment_reader,contract_verifier,teardown_verifier,security_verifier
        expected=policy['expected_release'];conditions=policy['conditions'];owner=policy['owner_id']
        scopes={tuple(pair) for pair in controller.policy['protected_scopes']}
        if (set(conditions)!={'project','namespace','synthetic_data','customer_credentials','external_ai','protected_reserve_usd','not_before','expires_at','allowed_image_digests','teardown_scope_sha256'}
                or any(type(conditions[k]) is not int for k in ['not_before','expires_at'])
                or type(owner) is not int or owner<=0
                or not re.fullmatch('[0-9a-f]{64}',conditions['teardown_scope_sha256'])
                or not conditions['allowed_image_digests']
                or any(not re.fullmatch('sha256:[0-9a-f]{64}',v) for v in conditions['allowed_image_digests'])
                or expected['purpose']!='solo-portfolio-demo' or expected['requester']!=owner
                or set(controller.keys)!={owner}
                or scopes!={(expected['scope_sha256'],'solo-portfolio-demo')} or len(controller.policy['protected_scopes'])!=1
                or conditions['namespace']!='cf-'+conditions['project']
                or conditions['synthetic_data'] is not True or conditions['customer_credentials'] is not False
                or conditions['external_ai'] is not False or conditions['protected_reserve_usd']!='50.00'
                or not 0<conditions['expires_at']-conditions['not_before']<=345600
                or not all(callable(v) for v in [enrollment_reader,contract_verifier,teardown_verifier,security_verifier])):
            raise ValueError('Separate bounded owner-only portfolio policy required')
        # Normalize representation only after exact single-purpose validation.
        controller.policy['protected_scopes']=scopes

    def authenticate(self,intent,signature,request):
        expected=self.policy['expected_release'];c=self.policy['conditions'];now=int(time.time());owner=self.policy['owner_id']
        if (intent['project']!=c['project'] or intent['namespace']!=c['namespace']
                or intent['approver']!=owner or intent['scope_sha256']!=expected['scope_sha256']
                or intent['source']!=expected['source'] or intent['approval_id']!=request['receipt']['id']
                or expected['artifact_sha256']!=hashlib.sha256(canonical(intent)).hexdigest()
                or any(intent[k]!=expected[k] for k in ['repository','workflow','run_id','run_attempt'])
                or not c['not_before']<=now<intent['expires_at']<=c['expires_at']
                or not set(intent['image_digests'])<=set(c['allowed_image_digests'])):
            raise ValueError('Portfolio purpose/source/resource/window mismatch')
        envelope=self.enrollment_reader();e=envelope['statement']
        authority=Path(self.policy['enrollment_authority_key'])
        if hashlib.sha256(authority.read_bytes()).hexdigest()!=self.policy['enrollment_authority_sha256']:raise ValueError('Owner authority pin mismatch')
        D['verify_signature'](canonical(e),bytes.fromhex(envelope['signature']),authority)
        fields={'role','purpose','issuer','subject','owner_id','scope_sha256','source','restrictions_sha256','public_key_sha256','issued_at','expires_at'}
        if (set(e)!=fields or any(type(e[k]) is not int for k in ['owner_id','issued_at','expires_at'])
                or not isinstance(e['issuer'],str) or not e['issuer'] or not isinstance(e['subject'],str) or not e['subject']
                or e['role']!='portfolio-owner' or e['purpose']!='solo-portfolio-demo'
                or e['issuer']!=self.policy['owner_issuer'] or e['subject']!=self.policy['owner_subject']
                or e['owner_id']!=owner or e['scope_sha256']!=expected['scope_sha256'] or e['source']!=intent['source']
                or e['restrictions_sha256']!=hashlib.sha256(canonical(c)).hexdigest()
                or e['public_key_sha256']!=hashlib.sha256(Path(self.controller.keys[owner]).read_bytes()).hexdigest()
                or not e['issued_at']<=now<e['expires_at']<=c['expires_at']
                or not 0<e['expires_at']-e['issued_at']<=345600):
            raise ValueError('Actual scoped portfolio owner enrollment required')
        teardown=self.teardown_verifier(intent)
        if teardown!={'scope_sha256':c['teardown_scope_sha256'],'project':c['project'],'namespace':c['namespace'],'expires_at':c['expires_at']}:
            raise ValueError('Authenticated bounded teardown evidence required')
        contract=self.contract_verifier(intent)
        if contract!={'sha256':intent['release_contract_sha256'],'repository':intent['repository'],'source':intent['source'],'image_digests':sorted(intent['image_digests'])}:
            raise ValueError('Portfolio signed image contract mismatch')
        # Both modes retain actual raw security evidence and mandatory hosted gates.
        self.security_verifier(request['security_evidence'],intent)
        self.gates.verify(request['gate_statement'],base64.b64decode(request['gate_bundle'],validate=True),expected)
        self.controller.authenticated(request['receipt'],base64.b64decode(request['signature'],validate=True),expected)
        D['verify_signature'](canonical(intent),signature,self.controller.keys[owner])

    def offline_reconciler(self,journal,revocations,observer):
        return R['Reconciler'](journal,self.authenticate,revocations,observer,self.policy['cluster_uid'],self.policy.get('analysis_endpoints',()))
