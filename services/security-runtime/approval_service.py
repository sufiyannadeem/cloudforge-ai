"""mTLS approval boundary with externally witnessed journal and denied execution.

Enrollment and hosted gate bundles are verified before a ledger reservation. No
request can supply reviewer keys, policy, required gate inventory or witness.
"""
import base64
import hashlib
import http.server
import json
import os
import stat
from pathlib import Path
import re
import runpy
import sqlite3
import ssl
import subprocess
import threading
import time

ROOT=Path(__file__).resolve().parents[2]
DURABLE=runpy.run_path(str(ROOT/'scripts/durable-release.py'))
AUTH=runpy.run_path(str(ROOT/'scripts/release-authorization.py'))
canonical=DURABLE['canonical']
MANDATORY_GATES=frozenset(['full-history-gitleaks','all-severity-misconfiguration-review','postgres-admission-concurrency','semantic-release','immutable-image-verification','strict-schemas','internal-mtls-negative','restricted-connectivity','independent-risk-decisions','free-plan-eligibility'])


class WitnessedJournal:
    """External compare-and-swap witness is an independent monotonic trust anchor.

    A crash between witness CAS and local commit leaves a mismatch and denies
    further work. Never silently reset either head; reconcile under human review.
    This favors denial over duplicate effects. The witness must live outside this
    database's backup/rollback and caller/admin credential domains.
    """
    def __init__(self,database,witness):
        self.database=str(database);self.witness=witness;self.lock=threading.Lock()
        with sqlite3.connect(self.database) as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('CREATE TABLE IF NOT EXISTS events (sequence INTEGER PRIMARY KEY, previous TEXT NOT NULL, digest TEXT UNIQUE NOT NULL, body BLOB NOT NULL)')

    def snapshot(self):
        """Authenticated read; restoring local state never resets the witness."""
        with sqlite3.connect(self.database,timeout=30) as db:
            db.execute("BEGIN")
            rows=db.execute("SELECT sequence,previous,digest,body FROM events ORDER BY sequence").fetchall()
            head="0"*64;sequence=0
            for seq,previous,digest,body in rows:
                if seq!=sequence+1 or previous!=head or hashlib.sha256(bytes.fromhex(previous)+body).hexdigest()!=digest:
                    raise ValueError("Audit journal tampering")
                sequence,head=seq,digest
            if self.witness.read()!=(sequence,head):
                raise ValueError("Witness rollback or incomplete commit; review required")
            return head,[json.loads(row[3]) for row in rows]

    def append(self,event,expected_head=None):
        with self.lock,sqlite3.connect(self.database,timeout=30) as db:
            db.execute('PRAGMA synchronous=FULL');db.execute('BEGIN IMMEDIATE')
            rows=db.execute('SELECT sequence,previous,digest,body FROM events ORDER BY sequence').fetchall()
            head='0'*64;sequence=0
            for seq,previous,digest,body in rows:
                if seq!=sequence+1 or previous!=head or hashlib.sha256(bytes.fromhex(previous)+body).hexdigest()!=digest:
                    raise ValueError('Audit journal tampering')
                sequence,head=seq,digest
            if self.witness.read() != (sequence,head):
                raise ValueError('Witness rollback or incomplete commit; review required')
            if expected_head is not None and head!=expected_head:
                raise ValueError("Concurrent release-state change; retry from authenticated state")
            if event.get('kind')=='approval-intent':
                prior=[json.loads(row[3]) for row in rows]
                if any(e.get('approval')==event.get('approval') and e.get('kind') in {'approval-intent','revocation'} for e in prior):
                    raise ValueError('Witnessed approval already reserved or revoked')
            body=canonical(event);new=hashlib.sha256(bytes.fromhex(head)+body).hexdigest()
            db.execute('INSERT INTO events VALUES (?,?,?,?)',(sequence+1,head,new,body))
            self.witness.compare_and_swap((sequence,head),(sequence+1,new))
            db.commit()
            return new


class HTTPSWitness:
    def __init__(self,url,credentials):
        from urllib.parse import urlsplit
        u=urlsplit(url)
        if u.scheme!='https' or not u.hostname or u.username or u.password or u.query or u.fragment:
            raise ValueError('Exact protected HTTPS witness required')
        self.url,self.credentials=url,credentials

    def call(self,method,body=None):
        from urllib.request import build_opener,HTTPSHandler,HTTPRedirectHandler,Request,ProxyHandler
        class NoRedirect(HTTPRedirectHandler):
            def redirect_request(self,*args,**kwargs):return None
        opener=build_opener(ProxyHandler({}),NoRedirect,HTTPSHandler(context=self.credentials.context()))
        request=Request(self.url,data=canonical(body) if body is not None else None,method=method,headers={'Content-Type':'application/json'})
        with opener.open(request,timeout=5) as response:
            raw=response.read(8193)
        if len(raw)>8192:raise ValueError('Witness response limit')
        return json.loads(raw)

    def read(self):
        result=self.call('GET');return result['sequence'],result['digest']

    def compare_and_swap(self,previous,new):
        result=self.call('POST',{'previous':list(previous),'next':list(new)})
        if (result.get('sequence'),result.get('digest'))!=new:
            raise ValueError('Witness conflict')


class GateVerifier:
    def __init__(self,policy):
        if not MANDATORY_GATES <= set(policy.get('required_gates',[])):
            raise ValueError('Mandatory gate inventory cannot be reduced')
        self.policy=policy

    def verify(self,statement,bundle,expected):
        # Exact workflow identity is derived from protected expected source policy.
        workflow=expected['workflow']
        path=workflow if workflow.startswith('.github/workflows/') else '.github/workflows/'+workflow
        if self.policy['gate_signer_identity']!='https://github.com/'+expected['repository']+'/'+path+'@refs/heads/main':
            raise ValueError('Gate signer workflow mismatch')
        # Reject all unsuccessful, extra, missing, mismatched or stale gate claims.
        if (set(statement)!={'repository','workflow','source','run_id','run_attempt','artifact_sha256','scope_sha256','issued_at','expires_at','gates'}
                or any(statement.get(k)!=expected[k] for k in ['repository','workflow','source','run_id','run_attempt','artifact_sha256','scope_sha256'])
                or set(statement['gates'])!=set(self.policy['required_gates'])
                or any(v!='success' for v in statement['gates'].values())
                or not statement['issued_at']<=int(time.time())<statement['expires_at']
                or statement['expires_at']-statement['issued_at']>3600):
            raise ValueError('Mandatory hosted gates incomplete')
        import tempfile
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);(root/'statement').write_bytes(canonical(statement));(root/'bundle').write_bytes(bundle)
            command=['cosign','verify-blob','--bundle',str(root/'bundle'),
                     '--certificate-identity',self.policy['gate_signer_identity'],
                     '--certificate-oidc-issuer','https://token.actions.githubusercontent.com',
                     '--certificate-github-workflow-sha',expected['source'],
                     '--certificate-github-workflow-repository',expected['repository'],
                     '--certificate-github-workflow-ref','refs/heads/main',str(root/'statement')]
            result=subprocess.run(command,capture_output=True,timeout=30)
            if result.returncode:raise ValueError('Unauthenticated gate attestation')
            if int(time.time())>=statement['expires_at']:raise ValueError('Gate attestation expired during verification')
        return hashlib.sha256(canonical(statement)).hexdigest()


def verify_enrollment(enrollment,signature,authority_key,reviewer_key,policy,now=None):
    now=int(time.time()) if now is None else now
    DURABLE['verify_signature'](canonical(enrollment),signature,authority_key)
    fields={'issuer','subject','reviewer_id','public_key_sha256','scope_sha256','role','issued_at','expires_at','independence_checked'}
    if (set(enrollment)!=fields or enrollment['issuer']!=policy['identity_issuer']
            or not isinstance(enrollment['subject'],str) or not enrollment['subject']
            or type(enrollment['reviewer_id']) is not int or enrollment['reviewer_id']<=0
            or enrollment['public_key_sha256']!=hashlib.sha256(Path(reviewer_key).read_bytes()).hexdigest()
            or enrollment['scope_sha256']!=policy['scope_sha256'] or enrollment['role']!='independent-reviewer'
            or enrollment['independence_checked'] is not True
            or not enrollment['issued_at']<=now<enrollment['expires_at']
            or enrollment['expires_at']-enrollment['issued_at']>86400):
        raise ValueError('Actual identity enrollment required')
    return enrollment['reviewer_id']


class Boundary:
    def __init__(self,controller,journal,gate_verifier,policy,enrollments,reservation_evidence_verifier=None):
        self.controller,self.journal,self.gates,self.policy,self.enrollments=controller,journal,gate_verifier,policy,enrollments
        self.lock=threading.Lock()
        self.reservation_evidence_verifier=reservation_evidence_verifier

    def offline_reconciler(self,journal,revocation_reader,object_reader,contract_verifier):
        """Offline foundation only: protected callbacks; no new routes or writes."""
        if not callable(contract_verifier):raise ValueError('Existing signed release-contract verifier required')
        module=runpy.run_path(str(ROOT/'services/security-runtime/release_reconciliation.py'))
        def authenticate(intent,signature,request):
            expected=self.policy['expected_release']
            if (expected['purpose'] not in {'restricted-acceptance','production','solo-portfolio-demo'}
                    or expected['artifact_sha256']!=hashlib.sha256(canonical(intent)).hexdigest()
                    or intent['scope_sha256']!=expected['scope_sha256']
                    or intent['source']!=expected['source']
                    or any(intent[k]!=expected[k] for k in ['repository','workflow','run_id','run_attempt'])
                    or request['receipt']['id']!=intent['approval_id']
                    or request['receipt']['approver']!=intent['approver']):
                raise ValueError('Intent not bound to protected release approval')
            verified=contract_verifier(intent)
            if verified!={'sha256':intent['release_contract_sha256'],'repository':intent['repository'],'source':intent['source'],'image_digests':sorted(intent['image_digests'])}:
                raise ValueError('Verified immutable image contract mismatch')
            reviewer=self.enrollments.get(intent['approver'])
            if (not reviewer or reviewer['expires_at']<=int(time.time()) or reviewer['scope_sha256']!=intent['scope_sha256']
                    or intent['approver']==expected['requester']):
                raise ValueError('Current independent enrollment required')
            self.gates.verify(request['gate_statement'],base64.b64decode(request['gate_bundle'],validate=True),expected)
            self.controller.authenticated(request['receipt'],base64.b64decode(request['signature'],validate=True),expected)
            DURABLE['verify_signature'](canonical(intent),signature,self.controller.keys[intent['approver']])
        return module['Reconciler'](journal,authenticate,revocation_reader,object_reader,self.policy.get('cluster_uid'),self.policy.get('analysis_endpoints',()))

    def secure_offline_reconciler(self,journal,revocation_reader,object_reader,contract_verifier,security_verifier):
        """Mandatory raw evidence wrapper; no listener or execution activation."""
        if not callable(security_verifier):raise ValueError('Authenticated raw security evidence verifier required')
        reconciler=self.offline_reconciler(journal,revocation_reader,object_reader,contract_verifier)
        authenticate=reconciler.authenticate
        def verify(intent,signature,request):
            security_verifier(request['security_evidence'],intent)
            authenticate(intent,signature,request)
        reconciler.authenticate=verify
        return reconciler

    def submit(self,peer,request):
        if peer not in self.policy['submitter_peer_names']:
            raise ValueError('Unenrolled mTLS principal')
        if set(request)!={'receipt','signature','gate_statement','gate_bundle'}:
            raise ValueError('Exact approval submission required')
        receipt=request['receipt'];expected=self.policy['expected_release']
        # Enrollments are reverified at service construction/reload, not accepted from request.
        reviewer=receipt.get('approver');enrollment=self.enrollments.get(reviewer)
        if (not enrollment or enrollment['expires_at']<=int(time.time())
                or reviewer==expected['requester'] or enrollment['scope_sha256']!=expected['scope_sha256']):
            raise ValueError('Independent enrollment missing or expired')
        gate_hash=self.gates.verify(request['gate_statement'],base64.b64decode(request['gate_bundle'],validate=True),expected)
        signature=base64.b64decode(request['signature'],validate=True)
        self.controller.authenticated(receipt,signature,expected)
        if not callable(self.reservation_evidence_verifier):
            raise ValueError('Authenticated raw security evidence missing; cannot reserve approval')
        with self.lock:
            evidence_hash=self.reservation_evidence_verifier()
            if not isinstance(evidence_hash,str) or not re.fullmatch('[0-9a-f]{64}',evidence_hash):
                raise ValueError('Verified raw security evidence digest required')
            # Journal an authenticated intent before mutation. A witness failure denies
            # it. A crash may spend an intent without execution; no automatic retry.
            operation_hash=hashlib.sha256(canonical(receipt)).hexdigest()
            self.journal.append({'kind':'approval-intent','approval':receipt['id'],'receipt_sha256':operation_hash,'gate_sha256':gate_hash,'raw_evidence_sha256':evidence_hash})
            self.controller.register(receipt,signature,expected)
            if int(time.time())>=request['gate_statement']['expires_at']:
                raise ValueError('Gate attestation expired before reservation')
            self.controller.consume(receipt,signature,expected)
            receipt_hash=self.journal.append({'kind':'execution-receipt','approval':receipt['id'],'result':'DENIED_PENDING_INDEPENDENT_EXECUTION_INTEGRATION','receipt_sha256':operation_hash,'gate_sha256':gate_hash})
        return {'execution':'denied','receipt_sha256':receipt_hash}


    def revoke(self,peer,request):
        if peer not in self.policy.get('operator_peer_names',[]):
            raise ValueError('Enrolled revocation operator required')
        if set(request)!={'approval_id'} or not isinstance(request['approval_id'],str) or not re.fullmatch('[a-zA-Z0-9-]{16,128}',request['approval_id']):
            raise ValueError('Exact revocation ID required')
        with self.lock:
            digest=self.journal.append({'kind':'revocation','approval':request['approval_id']})
            self.controller.revoke(request['approval_id'])
        return {'execution':'denied','revocation_sha256':digest}


class Server(http.server.ThreadingHTTPServer):
    daemon_threads=True
    request_queue_size=16
    def __init__(self,address,boundary,context):
        self.boundary=boundary;self.slots=threading.BoundedSemaphore(16)
        super().__init__(address,Handler)
        # Wrap each accepted socket in get_request; handshake has a five-second bound.
        self.context=context
    def get_request(self):
        sock,address=super().get_request();sock.settimeout(5)
        try:return self.context.wrap_socket(sock,server_side=True),address
        except Exception:
            sock.close();raise
    def process_request(self,request,client_address):
        if not self.slots.acquire(blocking=False):request.close();return
        try:super().process_request(request,client_address)
        except Exception:
            self.slots.release();raise
    def process_request_thread(self,request,client_address):
        try:super().process_request_thread(request,client_address)
        finally:self.slots.release()


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_POST(self):
        status=403;body=b'{"execution":"denied"}'
        try:
            if self.path not in {'/v1/approval-reservations','/v1/approval-revocations'} or self.headers.get_all('Transfer-Encoding'):
                raise ValueError('Unsupported request')
            lengths=self.headers.get_all('Content-Length',[])
            if len(lengths)!=1 or not lengths[0].isdigit() or not 0<int(lengths[0])<=65536:
                raise ValueError('Bounded single body required')
            names={v for k,v in self.connection.getpeercert().get('subjectAltName',[]) if k=='DNS'}
            role='operator_peer_names' if self.path=='/v1/approval-revocations' else 'submitter_peer_names'
            allowed=names.intersection(self.server.boundary.policy.get(role,[]))
            if len(allowed)!=1:raise ValueError('Peer identity required')
            raw=self.rfile.read(int(lengths[0]))
            operation=self.server.boundary.revoke if self.path=='/v1/approval-revocations' else self.server.boundary.submit
            result=operation(allowed.pop(),json.loads(raw));status=200;body=canonical(result)
        except (ValueError,TypeError,KeyError,AttributeError,OSError,TimeoutError,subprocess.SubprocessError):pass
        self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.send_header('Connection','close');self.end_headers();self.wfile.write(body)


def protected_input(value, roots, *, directory=False):
    denied = ValueError('Input outside protected filesystem boundary')

    try:
        path = Path(value)
        if not path.is_absolute() or '..' in path.parts:
            raise denied

        for root in map(Path, roots):
            if not root.is_absolute() or root == Path('/'):
                continue
            if '..' in root.parts or not path.is_relative_to(root):
                continue

            trusted = root.resolve(strict=True)
            if trusted != root:
                continue

            info = trusted.stat()
            if (not stat.S_ISDIR(info.st_mode)
                    or info.st_uid not in (0, os.getuid())
                    or info.st_mode & 0o022):
                continue

            resolved = path.resolve(strict=True)
            if not resolved.is_relative_to(trusted):
                continue

            # Every resolved intermediate directory must
            # remain inside the protected, trusted boundary.
            parent = resolved.parent
            while parent != trusted and parent.is_relative_to(trusted):
                ancestor = parent.stat()
                if (not stat.S_ISDIR(ancestor.st_mode)
                        or ancestor.st_uid not in (0, os.getuid())
                        or ancestor.st_mode & 0o022):
                    raise denied
                parent = parent.parent

            info = resolved.stat()
            if (info.st_uid not in (0, os.getuid())
                    or info.st_mode & 0o022):
                continue

            if directory and stat.S_ISDIR(info.st_mode):
                return resolved

            if (not directory
                    and stat.S_ISREG(info.st_mode)
                    and info.st_nlink == 1):
                return resolved

    except (OSError, RuntimeError, TypeError, ValueError):
        raise denied from None

    raise denied



def controller_input(value):
    return protected_input(value, (
        '/etc/controller',
        '/etc/public-trust',
    ))


def build_service(config,credentials):
    """Only protected operator files configure enrollment, gates and expected source."""
    policy=config['policy']
    if (policy.get('production_execution_enabled') is not False or not policy.get('required_gates')
            or policy['expected_release']['scope_sha256']!=policy['scope_sha256']
            or not policy.get('submitter_peer_names') or not policy.get('operator_peer_names')
            or set(policy['submitter_peer_names']) & set(policy['operator_peer_names'])):
        raise ValueError('Complete protected policy required; execution remains disabled')
    keys={};enrollments={}
    for entry in config['enrollments']:
        enrollment=json.loads(controller_input(entry['contract']).read_bytes())
        signature=controller_input(entry['signature']).read_bytes()
        reviewer=verify_enrollment(enrollment,signature,controller_input(config['enrollment_authority_public_key']),controller_input(entry['public_key']),policy)
        if reviewer in keys:raise ValueError('Duplicate reviewer enrollment')
        keys[reviewer]=str(controller_input(entry['public_key']));enrollments[reviewer]=enrollment
    if not keys:raise ValueError('Actual independent reviewer enrollment missing')
    expected=policy['expected_release']
    controller=AUTH['DurableApprovalController'](config['approval_database'],keys,{
        'repository':expected['repository'],'workflow':expected['workflow'],
        'protected_scopes':{(expected['scope_sha256'],expected['purpose'])}})
    witness=HTTPSWitness(config['witness_url'],credentials)
    journal=WitnessedJournal(config['journal_database'],witness)
    gates=GateVerifier(policy)
    evidence_verifier=None
    if 'raw_security_root' in config and 'raw_security_envelope' in config:
        module=runpy.run_path(str(ROOT/'services/security-runtime/raw_security_evidence.py'))
        dispositions=None
        if 'credential_dispositions' in config:
            spec=config['credential_dispositions']
            adapters=runpy.run_path(str(ROOT/'services/security-runtime/reconciliation_adapters.py'))
            review=runpy.run_path(str(ROOT/'scripts/review-scanner-dispositions.py'))
            trust=module['STRICT'](controller_input(spec['trust_file']).read_bytes())
            if (trust['source_sha']!=expected['source'] or trust['policy']['scope_sha256']!=expected['scope_sha256']
                    or trust['requester_id']!=expected['requester']):
                raise ValueError('Protected credential disposition context mismatch')
            revocations=adapters['SignedRevocations'](journal,spec['revocation_authority_key'],
                spec['revocation_authority_sha256'],spec['revocation_issuer'],expected['scope_sha256'],expected['source'])
            dispositions=review['HistoricalDispositionGate'](spec['catalog_file'],
                module['STRICT'](controller_input(spec['policy_file']).read_bytes()),module['STRICT'](controller_input(spec['closure_file']).read_bytes()),
                trust,revocations.read,module['STRICT'](controller_input(spec['source_evidence_file']).read_bytes()))
        raw=module['RawSecurityEvidence'](config['raw_security_root'],gates,expected,dispositions)
        context={**expected,'release_contract_sha256':policy['release_contract_sha256']}
        def evidence_verifier():
            envelope=module['STRICT'](controller_input(config['raw_security_envelope']).read_bytes())
            envelope['bundle']=base64.b64decode(envelope['bundle'],validate=True)
            return raw.verify(envelope,context)
    boundary=Boundary(controller,journal,gates,policy,enrollments,evidence_verifier)
    return boundary


if __name__=='__main__':
    import os
    os.umask(0o077)
    import argparse
    from workload_tls import Credentials
    p=argparse.ArgumentParser();p.add_argument('--config',required=True);a=p.parse_args()
    with protected_input(a.config,('/etc/controller',)).open() as stream:config=json.load(stream)
    credentials=Credentials(config['credentials'])
    boundary=build_service(config,credentials)
    server=Server(('0.0.0.0',8443),boundary,credentials.context(server=True))
    # Reuse the verified per-handshake generation reload without plaintext fallback.
    context=server.context
    def select(sock,name,initial):
        try:sock.context=credentials.context(server=True)
        except (OSError,ssl.SSLError):return ssl.ALERT_DESCRIPTION_INTERNAL_ERROR
    context.sni_callback=select
    server.serve_forever()
