"""Verify raw gate evidence without filtering/suppression or execution authority."""
import hashlib
from pathlib import Path
import runpy
import time

ROOT=Path(__file__).resolve().parents[2]
D=runpy.run_path(str(ROOT/'scripts/durable-release.py'))
STRICT=runpy.run_path(str(ROOT/'services/security-runtime/reconciliation_adapters.py'))['strict_json']


class RawSecurityEvidence:
    # A zero-result report alone is insufficient. The existing hosted verifier
    # authenticates the source/run/scope and these exact evidence-index bytes.
    def __init__(self,root,hosted_verifier,expected_release,credential_dispositions=None):
        self.root=Path(root).resolve(strict=True);self.hosted=hosted_verifier;self.expected=expected_release
        self.dispositions=credential_dispositions

    def verify(self,envelope,intent):
        index=envelope['index']
        fields={'source','repository','workflow','run_id','run_attempt','scope_sha256','release_contract_sha256','reports'}
        if self.dispositions is not None:
            fields|={'credential_disposition_policy_sha256','credential_closure_sha256'}
        if (set(index)!=fields
                or any(index[k]!=intent[k] for k in ['source','repository','workflow','run_id','run_attempt','scope_sha256','release_contract_sha256'])):
            raise ValueError('Exact raw security evidence binding required')
        if set(index['reports'])!={'history_gitleaks','working_gitleaks','iac_trivy','rendered_trivy','image_trivy','sbom','signatures','provenance','release_contract','hosted_verification'}:
            raise ValueError('Mandatory complete raw evidence inventory required')
        expected=dict(self.expected);expected['artifact_sha256']=hashlib.sha256(D['canonical'](index)).hexdigest()
        if any(expected[k]!=intent[k] for k in ['source','repository','workflow','run_id','run_attempt','scope_sha256']):raise ValueError('Protected evidence source mismatch')
        self.hosted.verify(envelope['statement'],envelope['bundle'],expected)
        credential_reports={}
        for name,record in index['reports'].items():
            allowed_exit={0,1} if name.endswith('gitleaks') and self.dispositions is not None else {0}
            if set(record)!={'path','sha256','exit_code'} or type(record['exit_code']) is not int or record['exit_code'] not in allowed_exit:
                raise ValueError('Mandatory raw gate failed; dispositions do not override exit codes')
            relative=Path(record['path'])
            if relative.is_absolute() or '..' in relative.parts:raise ValueError('Evidence path escape')
            path=self.root/relative
            if any(p.is_symlink() for p in [path,*path.parents] if p.is_relative_to(self.root)):
                raise ValueError('Evidence symlink')
            path=path.resolve(strict=True)
            if not path.is_relative_to(self.root) or not path.is_file() or path.stat().st_size>64*1024*1024:raise ValueError('Bounded quarantined raw evidence required')
            raw=path.read_bytes()
            if hashlib.sha256(raw).hexdigest()!=record['sha256']:raise ValueError('Raw evidence digest changed')
            if name=='release_contract' and record['sha256']!=intent['release_contract_sha256']:
                raise ValueError('Raw release contract does not match immutable intent')
            obj=STRICT(raw)
            if name.endswith('gitleaks'):
                if not isinstance(obj,list) or (not obj and record['exit_code']!=0) or (obj and record['exit_code']!=1):
                    raise ValueError('Inconsistent raw credential scanner status')
                if obj and self.dispositions is None:raise ValueError('Undispositioned raw credential findings block release')
                credential_reports[name]=path
            elif name.endswith('trivy'):
                if (not isinstance(obj,dict) or type(obj.get('SchemaVersion')) is not int or obj['SchemaVersion']!=2
                        or not obj.get('ArtifactName') or not obj.get('ArtifactType') or not isinstance(obj.get('Results'),list)):
                    raise ValueError('Malformed raw image/IaC report')
                if any(not r.get('Target') or not r.get('Class') or r.get('MisconfSummary',{}).get('Failures') or r.get('MisconfSummary',{}).get('Exceptions') for r in obj['Results']):
                    raise ValueError('Incomplete or suppressed scanner findings')
                if any(result.get(k) for result in obj['Results'] for k in ['Vulnerabilities','Misconfigurations','Secrets','Licenses']):
                    raise ValueError('Raw all-severity scanner findings block release')
                if obj.get('failed') or obj.get('errors'):raise ValueError('Scanner failure')
            elif not isinstance(obj,dict) or not obj:
                raise ValueError('Structured signed evidence required')
        # Actual SBOM/signature/provenance semantics remain the existing immutable
        # contract and publisher verifier's responsibility; no JSON flag suffices.
        if self.dispositions is not None:
            if (index['credential_disposition_policy_sha256']!=self.dispositions.policy_sha256
                    or index['credential_closure_sha256']!=self.dispositions.closure_sha256):
                raise ValueError('Hosted evidence must bind disposition policy and actual closure')
            self.dispositions.verify(credential_reports,intent)
        if int(time.time())>=envelope['statement']['expires_at']:
            raise ValueError('Raw evidence attestation expired during validation')
        return hashlib.sha256(D['canonical'](index)).hexdigest()
