#!/usr/bin/env python3
"""Exact finding review and opt-in protected verification; no deployment authority."""
import argparse
import hashlib
import json
from pathlib import Path
import runpy
import re
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = runpy.run_path(str(ROOT/'scripts/review_workspace.py'))
checked_path = WORKSPACE['checked_path']
read_review_bytes = WORKSPACE['read_review_bytes']
ALLOWED_FP = {'GL-5', 'GL-6', 'PF-1', 'PF-2'}

def strict_json(data):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate JSON field")
            result[key] = value
        return result
    return json.loads(data, object_pairs_hook=unique)

def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':')).encode()

def digest(data):
    return hashlib.sha256(data).hexdigest()

def verify_closure(bundle, trust, catalog_sha, now):
    # Trust is protected operator input, never obtained from a scan or bundle.
    if not trust or trust.get('revocation_checked_at', 0) > now or now-trust.get('revocation_checked_at', 0) > 300:
        raise ValueError('Fresh protected enrollment/revocation state required')
    key = checked_path(trust['authority_key'])
    if digest(read_review_bytes(key)) != trust['authority_key_sha256']:
        raise ValueError('Authority pin mismatch')
    approval = runpy.run_path(str(ROOT / 'services/security-runtime/approval_service.py'))
    enrollment = bundle['enrollment']
    reviewer = approval['verify_enrollment'](enrollment, bytes.fromhex(bundle['enrollment_signature']), key,
        checked_path(trust['reviewer_key']), trust['policy'], now=now)
    if reviewer in trust['revoked_reviewers'] or reviewer == trust['requester_id']:
        raise ValueError('Revoked or non-independent reviewer')
    receipt = bundle['receipt']
    approval['DURABLE']['verify_signature'](approval['canonical'](receipt), bytes.fromhex(bundle['signature']), checked_path(trust['reviewer_key']))
    if (receipt['purpose'] != 'historical-credential-remediation' or receipt['reviewer_id'] != reviewer
            or receipt['requester_id'] != trust['requester_id'] or receipt['catalog_sha256'] != catalog_sha
            or receipt['source_sha'] != trust['source_sha'] or receipt['scope_sha256'] != trust['policy']['scope_sha256']
            or not receipt['issued_at'] <= now < receipt['expires_at']
            or not 0 < receipt['expires_at']-receipt['issued_at'] <= 86400
            or receipt['receipt_id'] in trust['revoked_receipts']):
        raise ValueError('Invalid remediation receipt binding')
    needed = {'rotation', 'revocation', 'session_invalidation', 'all_consumer_inventory', 'legacy_rejection', 'replacement_positive'}
    artifacts = receipt['evidence']
    if set(artifacts) != needed:
        raise ValueError('Incomplete actual remediation evidence')
    for artifact in artifacts.values():
        if digest(read_review_bytes(artifact['path'])) != artifact['sha256']:
            raise ValueError('Evidence changed')
    if not set(receipt['finding_ids']) <= {'GL-1', 'GL-2', 'GL-3', 'GL-4'}:
        raise ValueError('Invalid credential scope')
    return set(receipt['finding_ids'])

def evaluate(reports, catalog_path, closure=None, trust=None, now=None, source_evidence=None):
    now = int(time.time()) if now is None else now
    catalog_bytes = read_review_bytes(catalog_path)
    catalog = strict_json(catalog_bytes)
    known = {}
    for record in catalog['records']:
        if 'raw_record_sha256' not in record:
            continue
        for fingerprint in (record['raw_record_sha256'], *record.get('hosted_record_sha256', [])):
            if fingerprint in known:
                raise ValueError('Duplicate record identity')
            known[fingerprint] = record
    closed = verify_closure(closure, trust, digest(catalog_bytes), now) if closure else set()
    decisions, seen = [], set()
    # No type/severity filtering. Trivy and all unknown report shapes deny.
    for path in reports:
        raw = read_review_bytes(path)
        report = strict_json(raw)
        if not isinstance(report, list):
            raise ValueError('Unsupported report: undispositioned findings denied')
        for finding in report:
            record = known.get(digest(canonical(finding)))
            if not record or record['id'] in seen:
                decisions.append({'id': 'UNKNOWN_OR_DUPLICATE', 'status': 'DENIED'})
                continue
            rid = record['id']; seen.add(rid)
            status = 'DENIED'
            if rid in ALLOWED_FP:
                evidence = catalog['verified_nonsecret_evidence'][rid]
                evidence_key=(evidence.get('commit') or 'worktree')+':'+evidence['path']
                if source_evidence is not None:
                    content=read_review_bytes(source_evidence[evidence_key])
                elif evidence.get('commit'):
                    commit = re.fullmatch(r'[a-f0-9]{40}', evidence['commit'])
                    relative = re.fullmatch(r'[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*', evidence['path'])
                    if not commit or not relative or {'.', '..'} & set(relative[0].split('/')):
                        raise ValueError('Invalid historical Git evidence reference')
                    content = subprocess.check_output(['git', 'show', commit[0]+':'+relative[0], '--'], cwd=ROOT, stderr=subprocess.DEVNULL)
                else:
                    content = read_review_bytes(ROOT / evidence['path'])
                if digest(content) == evidence['sha256']:
                    status = 'VERIFIED_NONSECRET_REVIEW_ONLY'
            elif rid in closed:
                status = 'AUTHENTICATED_REMEDIATION_REVIEW_ONLY'
            decisions.append({'id': rid, 'status': status})
    required = {r['id'] for r in catalog['records'] if r.get('scanner') == 'gitleaks'}
    missing = sorted(required-seen)
    return {'execution_allowed': False, 'gate_integration_enabled': False,
            'review_complete': not missing and all(x['status'] != 'DENIED' for x in decisions),
            'missing_findings': missing, 'raw_report_sha256': {str(p): digest(read_review_bytes(p)) for p in reports},
            'findings': decisions, 'ksv_status': 'BLOCKED_GENUINE_LEAST_PRIVILEGE_REMEDIATION_REQUIRED'}

class HistoricalDispositionGate:
    """Explicit protected enrollment only; default raw gate remains unchanged.

    No category for genuine vulnerabilities/KSV. Scanner status/bytes are retained.
    Historical source blobs must be separately authenticated/exported for clean hosts.
    """
    def __init__(self,catalog,policy_envelope,closure,trust,revocations,source_evidence):
        self.catalog=Path(catalog);self.envelope=policy_envelope;self.closure=closure
        self.trust=trust;self.revocations=revocations;self.source_evidence=source_evidence

    @property
    def policy_sha256(self):return digest(canonical(self.envelope['statement']))

    @property
    def closure_sha256(self):return digest(canonical(self.closure))

    def verify(self,reports,intent):
        now=int(time.time());t=self.trust;p=self.envelope['statement'];rev=self.revocations()
        fields={'id','purpose','reviewer_id','requester_id','source','repository','workflow','run_id','run_attempt',
                'scope_sha256','catalog_sha256','raw_report_sha256','allowed_ids','issued_at','expires_at'}
        if (set(p)!=fields or p['purpose']!='historical-credential-dispositions'
                or p['requester_id']!=t['requester_id'] or p['reviewer_id']==p['requester_id']
                or any(p[k]!=intent[k] for k in ['source','repository','workflow','run_id','run_attempt','scope_sha256'])
                or p['source']!=t['source_sha'] or p['scope_sha256']!=t['policy']['scope_sha256']
                or p['catalog_sha256']!=t['catalog_sha256'] or digest(read_review_bytes(self.catalog))!=p['catalog_sha256']
                or any(type(p[k]) is not int for k in ['issued_at','expires_at','reviewer_id','requester_id','run_id','run_attempt'])
                or not p['issued_at']<=now<p['expires_at'] or not 0<p['expires_at']-p['issued_at']<=86400
                or set(p['allowed_ids'])!={'GL-1','GL-2','GL-3','GL-4','GL-5','GL-6','PF-1','PF-2'}
                or len(p['allowed_ids'])!=8 or set(reports)!={'history_gitleaks','working_gitleaks'}
                or p['raw_report_sha256']!={k:digest(read_review_bytes(v)) for k,v in reports.items()}):
            raise ValueError('Exact independently approved disposition scope required')
        if (not 0<=now-rev['checked_at']<=30 or rev['source']!=p['source'] or rev['scope_sha256']!=p['scope_sha256']
                or p['id'] in rev['approval_ids'] or p['reviewer_id'] in rev['reviewers']):
            raise ValueError('Stale or revoked disposition policy')
        if digest(read_review_bytes(t['authority_key']))!=t['authority_key_sha256']:
            raise ValueError('Disposition authority pin mismatch')
        approval=runpy.run_path(str(ROOT/'services/security-runtime/approval_service.py'))
        reviewer=approval['verify_enrollment'](self.envelope['enrollment'],bytes.fromhex(self.envelope['enrollment_signature']),
            t['authority_key'],t['reviewer_key'],t['policy'],now=now)
        if reviewer!=p['reviewer_id']:raise ValueError('Disposition reviewer mismatch')
        approval['DURABLE']['verify_signature'](approval['canonical'](p),bytes.fromhex(self.envelope['signature']),t['reviewer_key'])
        current={**t,'revocation_checked_at':rev['checked_at'],'revoked_reviewers':rev['reviewers'],
                 'revoked_receipts':rev['approval_ids']}
        result=evaluate(list(reports.values()),self.catalog,self.closure,current,now=now,source_evidence=self.source_evidence)
        if not result['review_complete']:raise ValueError('New, changed or unremediated credential findings')
        # Check closure freshness/revocation again after file validation. No ledger
        # consumption or scanner-exit normalization occurs in this read-only check.
        fresh=self.revocations();end=int(time.time())
        if (not 0<=end-fresh['checked_at']<=30 or fresh['source']!=p['source'] or fresh['scope_sha256']!=p['scope_sha256']
                or p['id'] in fresh['approval_ids'] or reviewer in fresh['reviewers'] or end>=p['expires_at']
                or self.closure['receipt']['receipt_id'] in fresh['approval_ids']):
            raise ValueError('Disposition expired or revoked during verification')
        verify_closure(self.closure,{**current,'revocation_checked_at':fresh['checked_at'],
            'revoked_reviewers':fresh['reviewers'],'revoked_receipts':fresh['approval_ids']},p['catalog_sha256'],end)
        return self.policy_sha256


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', action='append', required=True)
    parser.add_argument('--catalog', default=str(ROOT/'deploy/readiness/phase3a/finding-dispositions.PROPOSED.json'))
    parser.add_argument('--closure'); parser.add_argument('--trust')
    args = parser.parse_args()
    try:
        result = evaluate(args.report, args.catalog,
            strict_json(read_review_bytes(args.closure)) if args.closure else None,
            strict_json(read_review_bytes(args.trust)) if args.trust else None)
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError):
        parser.exit(1, 'Disposition review denied: invalid, missing or unauthenticated evidence.\n')
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['review_complete'] else 1)
