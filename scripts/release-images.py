#!/usr/bin/env python3
"""Validate exact scanned image artifacts; publish only from a protected manual main run."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import tempfile

# Load the trusted sibling, independent of caller cwd/PYTHONPATH.
_review = runpy.run_path(str(Path(__file__).with_name('review_workspace.py')))
read_review_json = _review['read_review_json']
read_review_bytes = _review['read_review_bytes']
checked_path = _review['checked_path']
write_review_text = _review['write_review_text']



CONTROLLER_IMAGES = {'valkey-core', 'argocd'}
CONTROLLER_EVIDENCE = {'image_id','archive_sha256','gates_index_sha256'}
ARGO_EVIDENCE = CONTROLLER_EVIDENCE | {'sbom_sha256','inputs_sha256'}
SERVICE_BASE_EVIDENCE = {'image_id','archive_sha256','sbom_sha256','scan_sha256','semantic_sha256'}
SERVICE_EVIDENCE = SERVICE_BASE_EVIDENCE | {'config_sha256','layers_sha256'}
ARGO_DIR = Path(__file__).resolve().parents[1]/'deploy/release/argocd'
SERVICES = {'project-service','infrastructure-service','deployment-service','aiops-service','finops-service','frontend','postgres','aiops-rag','inference-worker'}
DIGEST = re.compile(r'[a-z0-9][a-z0-9.:/_-]*@sha256:[0-9a-f]{64}')
PREDICATE = 'https://github.com/sufiyannadeem/cloudforge-ai/attestations/scanned-image-release/v1'
ISSUER = 'https://token.actions.githubusercontent.com'


def validate_provenance_artifact(service, artifact, *, expected_fields=None):
    """Validate an exact supported provenance artifact field set and field formats."""
    if not isinstance(artifact, dict):
        raise ValueError('Invalid artifact evidence')
    if service == 'valkey-core':
        allowed = (CONTROLLER_EVIDENCE,)
    elif service == 'argocd':
        allowed = (ARGO_EVIDENCE,)
    elif service in SERVICES:
        allowed = (SERVICE_BASE_EVIDENCE, SERVICE_EVIDENCE)
    else:
        raise ValueError('Unknown service in provenance')
    actual_fields = set(artifact)
    if expected_fields is not None:
        if not isinstance(expected_fields, (set, frozenset)) or actual_fields != set(expected_fields):
            raise ValueError('Unexpected provenance fields')
    if not any(actual_fields == fields for fields in allowed):
        raise ValueError('Unexpected provenance fields')
    image_id = artifact.get('image_id')
    if not isinstance(image_id, str) or not re.fullmatch(r'sha256:[0-9a-f]{64}', image_id):
        raise ValueError('Invalid artifact evidence')
    for key in actual_fields - {'image_id', 'semantic_sha256'}:
        value = artifact.get(key)
        if not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{64}', value):
            raise ValueError('Invalid artifact evidence')
    if service in SERVICES:
        semantic = artifact.get('semantic_sha256')
        if service == 'aiops-rag':
            if not isinstance(semantic, str) or not re.fullmatch(r'[0-9a-f]{64}', semantic):
                raise ValueError('Semantic binding required only for isolated RAG runtime')
        elif semantic is not None:
            raise ValueError('Semantic binding required only for isolated RAG runtime')


def image_config_sha256(config):
    for entry in config.get('Env') or []:
        name, _, value = entry.partition('=')
        if value and (
            (name.startswith('CLOUDFORGE_') and name.endswith(('_KEY', '_SECRET')))
            or name.endswith(('_DATABASE_URL', '_SMTP_PASSWORD'))
            or name in {'DATABASE_URL', 'POSTGRES_PASSWORD', 'AWS_ACCESS_KEY_ID',
                        'AWS_SECRET_ACCESS_KEY', 'AWS_SESSION_TOKEN'}
        ):
            raise ValueError('Runtime credential must not be embedded in image configuration')
    return hashlib.sha256(json.dumps(config, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


ALLOWED_WORKFLOWS = frozenset({'release-images.yml', 'release-controllers.yml'})


def workflow_identity(repository, workflow_file='release-images.yml'):
    if not re.fullmatch(r'[a-z0-9_.-]+/[a-z0-9_.-]+', repository):
        raise ValueError('Invalid trusted repository')
    if workflow_file not in ALLOWED_WORKFLOWS:
        raise ValueError('Unsupported release workflow identity')
    return f'https://github.com/{repository}/.github/workflows/{workflow_file}@refs/heads/main'


def provenance(meta, repository, revision, run_id, run_attempt):
    if (not isinstance(meta, dict) or meta.get('service') not in SERVICES
            or not re.fullmatch(r'[0-9a-f]{40}', revision) or not re.fullmatch(r'[1-9][0-9]*', run_id)
            or not re.fullmatch(r'[1-9][0-9]*', run_attempt)):
        raise ValueError('Exact revision and hosted run/attempt required')
    if not all(key in meta for key in SERVICE_BASE_EVIDENCE):
        raise ValueError('Invalid artifact evidence')
    artifact = {key: meta[key] for key in ['image_id','archive_sha256','sbom_sha256','scan_sha256','semantic_sha256']}
    has_config = 'config_sha256' in meta
    has_layers = 'layers_sha256' in meta or 'layers' in meta
    if has_config != has_layers:
        raise ValueError('Incomplete image configuration or layers evidence')
    if has_config:
        if not isinstance(meta['config_sha256'], str) or not re.fullmatch(r'[0-9a-f]{64}', meta['config_sha256']):
            raise ValueError('Invalid image configuration digest')
        artifact['config_sha256'] = meta['config_sha256']
    if 'layers' in meta:
        layers = meta['layers']
        if not isinstance(layers, list) or not layers or any(not isinstance(layer, str) or not re.fullmatch(r'sha256:[0-9a-f]{64}', layer) for layer in layers):
            raise ValueError('Invalid image layers list')
        layers_digest = hashlib.sha256(json.dumps(layers, separators=(',',':')).encode()).hexdigest()
        if 'layers_sha256' in meta and meta['layers_sha256'] != layers_digest:
            raise ValueError('Invalid image layers digest')
        artifact['layers_sha256'] = layers_digest
    elif 'layers_sha256' in meta:
        if not isinstance(meta['layers_sha256'], str) or not re.fullmatch(r'[0-9a-f]{64}', meta['layers_sha256']):
            raise ValueError('Invalid image layers digest')
        artifact['layers_sha256'] = meta['layers_sha256']
    validate_provenance_artifact(meta['service'], artifact)
    return {'service':meta['service'], 'source':{'repository':repository,'revision':revision},
            'workflow':{'identity':workflow_identity(repository),'run_id':run_id,'run_attempt':run_attempt},
            'artifact':artifact}


def run(*args):
    return subprocess.check_output(list(args), stderr=subprocess.DEVNULL, text=True, timeout=180).strip()


def validate_semantic_binding(binding, revision=None, expected_candidate=None):
    expected = (expected_candidate or os.getenv('SEMANTIC_CANDIDATE_SHA256') or '').strip()
    allowed_sources = set()
    if revision:
        allowed_sources.add(revision)
    prep_sha = (os.getenv('SEMANTIC_PREPARATION_SHA') or '').strip()
    if re.fullmatch(r'[0-9a-f]{40}', prep_sha):
        allowed_sources.add(prep_sha)
    if (set(binding) != {'candidate_sha256','preparation_source','acquisition_sha256',
                         'configuration_sha256','provenance_sha256','runtime_sha256'}
            or not isinstance(binding['candidate_sha256'], str)
            or not re.fullmatch(r'[0-9a-f]{64}', binding['candidate_sha256'])
            or binding['candidate_sha256'] == '0' * 64
            or (expected and binding['candidate_sha256'] != expected)
            or not isinstance(binding['preparation_source'], str)
            or not re.fullmatch(r'[0-9a-f]{40}', binding['preparation_source'])
            or (allowed_sources and binding['preparation_source'] not in allowed_sources)
            or binding['acquisition_sha256'] != hashlib.sha256((Path(__file__).resolve().parents[1]/'ci/integration-acquisition.json').read_bytes()).hexdigest()
            or any(not isinstance(binding[key],str) or not re.fullmatch(r'[0-9a-f]{64}',binding[key])
                   for key in ['configuration_sha256','provenance_sha256','runtime_sha256'])):
        raise ValueError('Semantic acquisition contract mismatch')


def _validate_publication_claim(manifest, portfolio):
    if 'publication' not in manifest:
        return
    approval = manifest['publication']
    if (not portfolio or set(approval) != {'scope', 'independent_review', 'approval_sha256'}
            or approval['scope'] != 'synthetic-portfolio-only' or approval['independent_review'] is not False
            or not re.fullmatch(r'[0-9a-f]{64}', approval['approval_sha256'])):
        raise ValueError('Portfolio contract is ineligible for enterprise image selection')


def _verify_controller_images(manifest, repository, revision, run_id, run_attempt, options, workflow_file='release-images.yml'):
    controller = manifest.get('controller_images')
    if not isinstance(controller, dict) or set(controller) != CONTROLLER_IMAGES:
        raise ValueError('Incomplete historical controller binding')
    if any(not isinstance(ref, str) or not DIGEST.fullmatch(ref) for ref in controller.values()):
        raise ValueError('Registry digest references required; tags/local IDs forbidden')
    for service, key in (('valkey-core', 'controller_provenance'), ('argocd', 'argocd_provenance')):
        evidence = manifest.get(key)
        fields = ARGO_EVIDENCE if service == 'argocd' else CONTROLLER_EVIDENCE
        if not isinstance(evidence, dict) or set(evidence) != fields:
            raise ValueError('Controller provenance required for ' + service)
        verify_signed_image(
            manifest['controller_images'][service],
            f'ghcr.io/{repository}/{service}',
            controller_provenance(evidence, repository, revision, run_id, run_attempt, service, workflow_file=workflow_file),
            options,
            fields,
        )


def verify_manifest(manifest, repository, revision, run_id, run_attempt, *, portfolio=False):
    """Verify registry signatures, then only inspect cryptographically verified claims.

    Expected repository/revision/run come from operator policy, never the manifest.
    No offline/insecure/log-skipping flags are permitted on this production path.
    """
    select_images({}, manifest, portfolio=portfolio)
    if (manifest['revision'] != revision or manifest.get('run_id') != run_id
            or manifest.get('run_attempt') != run_attempt or set(manifest.get('provenance', {})) != SERVICES):
        raise ValueError('Release invocation mismatch')
    semantic = base64.b64decode(manifest.get('semantic_binding', ''), validate=True)
    if hashlib.sha256(semantic).hexdigest() != manifest['provenance']['aiops-rag']['semantic_sha256']:
        raise ValueError('Semantic contract differs from signed image binding')
    binding = json.loads(semantic)
    validate_semantic_binding(binding, revision)
    identity = workflow_identity(repository)
    options = ['--certificate-identity',identity,'--certificate-oidc-issuer',ISSUER,
               '--certificate-github-workflow-sha',revision,
               '--certificate-github-workflow-repository',repository,
               '--certificate-github-workflow-ref','refs/heads/main',
               '--certificate-github-workflow-trigger','workflow_dispatch']
    for service in sorted(SERVICES):
        evidence = manifest['provenance'][service]
        validate_provenance_artifact(service, evidence)
        verify_signed_image(manifest['images'][service],f'ghcr.io/{repository}/{service}',
            provenance({'service':service, **evidence},repository,revision,run_id,run_attempt),options,set(evidence))
    historical = ('controller_images','controller_provenance','argocd_provenance')
    if not any(key in manifest for key in historical):
        return
    _verify_controller_images(manifest, repository, revision, run_id, run_attempt, options)


def verify_controller_contract(manifest, repository, revision, run_id, run_attempt, *,
                               workflow_file='release-controllers.yml', portfolio=False):
    """Verify a controller-only signed release contract (valkey-core + argocd) bound to release-controllers.yml."""
    _validate_publication_claim(manifest, portfolio)
    if 'images' in manifest or 'provenance' in manifest:
        raise ValueError('Controller-only contract must not carry application image mappings')
    if (not isinstance(manifest, dict) or not re.fullmatch(r'[0-9a-f]{40}', revision)
            or manifest.get('revision') != revision or manifest.get('run_id') != run_id
            or manifest.get('run_attempt') != run_attempt):
        raise ValueError('Controller release invocation mismatch')
    identity = workflow_identity(repository, workflow_file)
    options = ['--certificate-identity', identity, '--certificate-oidc-issuer', ISSUER,
               '--certificate-github-workflow-sha', revision,
               '--certificate-github-workflow-repository', repository,
               '--certificate-github-workflow-ref', 'refs/heads/main',
               '--certificate-github-workflow-trigger', 'workflow_dispatch']
    _verify_controller_images(manifest, repository, revision, run_id, run_attempt, options, workflow_file=workflow_file)


def controller_provenance(evidence, repository, revision, run_id, run_attempt, service='valkey-core', workflow_file='release-images.yml'):
    fields = ARGO_EVIDENCE if service == 'argocd' else CONTROLLER_EVIDENCE
    if (set(evidence) != fields or not re.fullmatch(r'sha256:[0-9a-f]{64}',evidence['image_id'])
            or any(not re.fullmatch(r'[0-9a-f]{64}',evidence[key]) for key in fields-{'image_id'})):
        raise ValueError('Invalid controller evidence')
    return {'service':service,'source':{'repository':repository,'revision':revision},
            'workflow':{'identity':workflow_identity(repository, workflow_file),'run_id':run_id,'run_attempt':run_attempt},'artifact':evidence}


def verify_signed_image(image, expected_name, expected, options, fields):
    name, digest = image.split('@sha256:')
    if name != expected_name: raise ValueError('Image is outside the trusted repository')
    if not isinstance(expected, dict):
        raise ValueError('Invalid provenance predicate')
    validate_provenance_artifact(expected.get('service'), expected.get('artifact'), expected_fields=fields)
    run('cosign','verify',*options,image)
    # Cosign emits a JSON stream of DSSE envelopes, not necessarily an array.
    remaining = run('cosign','verify-attestation',*options,'--type',PREDICATE,image).strip()
    envelopes = []
    while remaining:
        value, end = json.JSONDecoder().raw_decode(remaining)
        envelopes.extend(value if isinstance(value,list) else [value])
        remaining = remaining[end:].lstrip()
    matched = False
    for envelope in envelopes:
        statement = json.loads(base64.b64decode(envelope['payload'],validate=True))
        if (statement.get('_type') in ['https://in-toto.io/Statement/v1','https://in-toto.io/Statement/v0.1']
                and statement.get('predicateType') == PREDICATE and statement.get('predicate') == expected
                and isinstance(statement.get('predicate', {}).get('artifact'), dict)
                and set(statement['predicate']['artifact']) == set(fields)
                and statement.get('subject') == [{'name':name,'digest':{'sha256':digest}}]):
            matched = True
    if not matched: raise ValueError('Signed provenance does not match the release')


def verify_contract(contract, bundle, expected_sha256, repository, revision, *, workflow_file='release-images.yml'):
    """Authenticate exact persisted contract bytes before consuming any mapping."""
    revision_argument(revision)
    identity = workflow_identity(repository, workflow_file)
    if not isinstance(expected_sha256, str) or not re.fullmatch(r'[0-9a-f]{64}', expected_sha256):
        raise ValueError('Independently approved contract SHA256 required')
    raw = read_review_bytes(contract)
    if hashlib.sha256(raw).hexdigest()!=expected_sha256:
        raise ValueError('Exact release contract hash mismatch')
    manifest = json.loads(raw)
    if not isinstance(manifest,dict) or manifest.get('revision')!=revision:
        raise ValueError('Release contract source mismatch')
    # Verify a private snapshot of the hashed bytes, not a path that can change
    # between hashing and the Cosign subprocess. Never execute artifact contents.
    with tempfile.TemporaryDirectory(prefix='cloudforge-contract-') as folder:
        snapshot = Path(folder)/'release-contract.json'
        snapshot.write_bytes(raw)
        run('cosign','verify-blob','--certificate-identity',identity,
            '--certificate-oidc-issuer',ISSUER,'--certificate-github-workflow-sha',revision,
            '--certificate-github-workflow-repository',repository,
            '--certificate-github-workflow-ref','refs/heads/main',
            '--certificate-github-workflow-trigger','workflow_dispatch',
            '--bundle',str(checked_path(bundle)),str(snapshot))
    return manifest


def verify_release_environment(environment, *, portfolio=False):
    """Require independent review configuration; this is not a deployment approval."""
    if environment.get('can_admins_bypass') is not False:
        raise ValueError('Release environment must explicitly disable administrator bypass')
    policy = environment.get('deployment_branch_policy') or {}
    reviews = [rule for rule in environment.get('protection_rules', [])
               if rule.get('type') == 'required_reviewers']
    if (environment.get('name') != ('release-portfolio' if portfolio else 'release') or policy.get('protected_branches') is not True
            or policy.get('custom_branch_policies') is not False):
        raise ValueError('Release requires a protected-branches-only environment')
    if portfolio:
        if reviews:
            raise ValueError('Portfolio approval must use the signed owner receipt')
        return
    if len(reviews) != 1 or reviews[0].get('prevent_self_review') is not True:
        raise ValueError('Independent required reviewers and prevention of self-review required')
    reviewers = reviews[0].get('reviewers')
    if not isinstance(reviewers, list) or not reviewers:
        raise ValueError('Independent required reviewers required')
    for entry in reviewers:
        reviewer = entry.get('reviewer', {}) if isinstance(entry, dict) else {}
        if (not isinstance(entry, dict) or entry.get('type') not in {'User', 'Team'} or type(reviewer.get('id')) is not int
                or reviewer['id'] <= 0):
            raise ValueError('Malformed required reviewer')


def artifacts(root, revision):
    if not re.fullmatch(r'[0-9a-f]{40}', revision): raise ValueError('Expected exact Git revision')
    result = []
    for service in sorted(SERVICES):
        folder = root / ('image-' + service)
        archive = folder/'image.tar'
        sbom = folder/'sbom.json'
        if any(path.is_symlink() for path in [archive,sbom,folder,folder/'metadata.json',folder/'scan.json',folder/'semantic.json']): raise ValueError('Symlink artifact forbidden')
        meta = json.loads((folder/'metadata.json').read_text())
        with archive.open('rb') as stream: checksum = hashlib.file_digest(stream, 'sha256').hexdigest()
        if (meta['service'] != service or meta['revision'] != revision or meta['archive_sha256'] != checksum
                or meta.get('sbom_sha256') != hashlib.sha256(sbom.read_bytes()).hexdigest()
                or meta['local_image'] != 'cloudforge-' + service + ':release'
                or not re.fullmatch(r'sha256:[0-9a-f]{64}',meta['image_id'])):
            raise ValueError('Artifact binding mismatch')
        if meta.get('scan_sha256') != hashlib.sha256((folder/'scan.json').read_bytes()).hexdigest():
            raise ValueError('Scan evidence mismatch')
        scan = json.loads((folder/'scan.json').read_bytes())
        if not isinstance(scan.get('Results'), list) or scan.get('Metadata',{}).get('ImageID') != meta['image_id']:
            raise ValueError('Scan is not bound to exact image')
        if 'config_sha256' in meta and not re.fullmatch(r'[0-9a-f]{64}', str(meta['config_sha256'])):
            raise ValueError('Invalid image configuration digest')
        if 'layers' in meta:
            layers = meta['layers']
            if not isinstance(layers, list) or not layers or any(not isinstance(layer, str) or not re.fullmatch(r'sha256:[0-9a-f]{64}', layer) for layer in layers):
                raise ValueError('Invalid image layers list')
            scan_meta = scan.get('Metadata',{})
            scanned_layers = scan_meta.get('DiffIDs') or scan_meta.get('ImageConfig',{}).get('rootfs',{}).get('diff_ids')
            if scanned_layers is not None and layers != scanned_layers:
                raise ValueError('Metadata layers differ from scanned image layers')
        if any(result.get('Secrets') for result in scan['Results']) or any(item.get('Severity') in {'HIGH','CRITICAL'}
               for result in scan.get('Results',[]) for category in ['Vulnerabilities','Misconfigurations','Secrets']
               for item in result.get(category,[]) or []):
            raise ValueError('Unresolved mandatory image scanner findings')
        if service == 'aiops-rag':
            binding = json.loads((folder/'semantic.json').read_bytes())
            validate_semantic_binding(binding, revision)
            if meta.get('semantic_sha256') != hashlib.sha256((folder/'semantic.json').read_bytes()).hexdigest():
                raise ValueError('Approved semantic artifact binding required')
        elif meta.get('semantic_sha256') is not None:
            raise ValueError('Semantic artifacts forbidden in other images')
        result.append((archive,meta))
    return result


def select_images(config, manifest, *, portfolio=False):
    if 'publication' in manifest:
        approval = manifest['publication']
        if (not portfolio or set(approval) != {'scope', 'independent_review', 'approval_sha256'}
                or approval['scope'] != 'synthetic-portfolio-only' or approval['independent_review'] is not False
                or not re.fullmatch(r'[0-9a-f]{64}', approval['approval_sha256'])):
            raise ValueError('Portfolio contract is ineligible for enterprise image selection')
    if set(manifest['images']) != SERVICES or not re.fullmatch(r'[0-9a-f]{40}',manifest['revision']):
        raise ValueError('Incomplete release image manifest')
    if any(not isinstance(value,str) or not DIGEST.fullmatch(value) for value in manifest['images'].values()):
        raise ValueError('Registry digest references required; tags/local IDs forbidden')
    config['images'] = {name:manifest['images'][name] for name in sorted(SERVICES-{'postgres','aiops-rag','inference-worker'})}
    config['images']['aiops-service'] = manifest['images']['aiops-rag']
    config['inference_image'] = manifest['images']['inference-worker']
    config['migration_images'] = {name:manifest['images'][name] for name in
        ['project-service','infrastructure-service','deployment-service','aiops-service']}
    config['database_client_image'] = manifest['images']['postgres']
    return config


def workspace_path(value):
    """CLI inputs and outputs must stay inside the caller's working directory."""
    path = Path(value)
    resolved = path.resolve()
    if path.is_symlink() or not resolved.is_relative_to(Path.cwd().resolve()) or resolved == Path.cwd().resolve():
        raise argparse.ArgumentTypeError('Path must stay within the current workspace, without symlinks')
    return resolved


def revision_argument(value):
    if not re.fullmatch(r'[0-9a-f]{40}', value):
        raise argparse.ArgumentTypeError('Expected exact Git revision')
    return value


REQUIRED_GATES = ('input_acquisition','license_compliance','valkey_image_scan','valkey_runtime_and_revocation','argocd_image_provenance','argocd_v3_6_3_compatibility','argocd_manifests_reviewed','argocd_image_scan','vulnerability_intelligence')
IMAGE_BOUND_GATES = {'license_compliance','valkey_image_scan','valkey_runtime_and_revocation','argocd_v3_6_3_compatibility'}
RAW_EVIDENCE = {'input_acquisition':{'fetch-inputs.json'},'license_compliance':{'license-gate.json','valkey-core-license-scan.json'},'valkey_image_scan':{'valkey-core-scan.json'},
    'valkey_runtime_and_revocation':{'junit.xml'},'argocd_image_provenance':{'argocd-compat.json'},'argocd_v3_6_3_compatibility':{'argocd-k8s-integration.json'},
    'argocd_manifests_reviewed':{'argocd-manifests-verification.json','argocd-rbac-audit.json'},
    'argocd_image_scan':{'argocd-image-scan.json','argocd-license-scan.json','argocd-sbom.json','argocd-build.json'},'vulnerability_intelligence':{'trivy-db-metadata.json','vulnerability-intelligence.json'}}
K8S_REQUIRED = ('valkey_ready','argo_components_ready','app_synced_healthy','second_commit_reconciled','positive_control_handshake','cache_ops:argocd-server','cache_ops:argocd-repo-server','cache_ops:argocd-application-controller','neg:no_client_cert','neg:rogue_ca_client_cert','neg:wrong_server_ca','neg:hostname_mismatch','neg:plaintext','authorized_project_rbac','second_project_synced','cross_project_destination_denied','node_version_verified','positive_control_after_negatives')
GATE_BUNDLE = 'release-gates.sigstore.json'


def _sha256_file(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def _trivy_ts(v):
    from datetime import datetime
    v = v.replace('Z','+00:00'); head, _, rest = v.partition('.')
    if rest:
        frac, _, tz = rest.partition('+'); v = head+'.'+frac[:6]+('+'+tz if tz else '+00:00')
    return datetime.fromisoformat(v)


def verify_release_gates(root, revision, repository=None, run_id=None, run_attempt=None, controller_image_id=None, argo_image_id=None, *, workflow_file='release-images.yml'):
    """Publication is impossible unless the gate index is SIGNED by this repository's release workflow (keyless, pinned identity/ref/sha/trigger) and every gate is
    bound to the exact repository, workflow, run, attempt, revision and image id, with raw evidence present, re-hashed and re-evaluated here (self-reported PASS is not trusted)."""
    repository = repository or os.environ['GITHUB_REPOSITORY'].lower()
    run_id = run_id or os.environ['GITHUB_RUN_ID']; run_attempt = run_attempt or os.environ['GITHUB_RUN_ATTEMPT']
    base = Path(root)/'release-gates'
    identity = workflow_identity(repository, workflow_file)
    try:
        index_file = base/'release-gates.json'; index = json.loads(index_file.read_bytes())
        run('cosign','verify-blob','--certificate-identity',identity,'--certificate-oidc-issuer',ISSUER,
            '--certificate-github-workflow-sha',revision,'--certificate-github-workflow-repository',repository,
            '--certificate-github-workflow-ref','refs/heads/main','--certificate-github-workflow-trigger','workflow_dispatch',
            '--bundle',str(base/GATE_BUNDLE),str(index_file))
    except Exception: raise ValueError('Release gate evidence missing or not authenticated')
    gates = index.get('gates')
    if index.get('revision') != revision or not isinstance(gates,dict) or set(gates) != set(REQUIRED_GATES):
        raise ValueError('Release gate set incomplete or for another revision')
    for name in REQUIRED_GATES:
        entry = gates[name]; evidence = base/str(entry.get('file',''))
        if '/' in str(entry.get('file','')) or not evidence.is_file() or hashlib.sha256(evidence.read_bytes()).hexdigest() != entry.get('sha256'):
            raise ValueError('Release gate evidence missing or altered: '+name)
        body = json.loads(evidence.read_bytes())
        bound = {'gate':name,'status':'PASS','revision':revision,'repository':repository,'workflow':identity,'run_id':run_id,'run_attempt':run_attempt}
        if any(body.get(k) != v for k,v in bound.items()): raise ValueError('Release gate not passed or not bound to this run: '+name)
        if name in IMAGE_BOUND_GATES and (not controller_image_id or body.get('image_id') != controller_image_id):
            raise ValueError('Release gate bound to a different image: '+name)
        raw = body.get('raw')
        if not isinstance(raw,dict) or not RAW_EVIDENCE[name] <= set(raw): raise ValueError('Raw evidence missing: '+name)
        for fname, digest in raw.items():
            path = base/'raw'/fname
            if '/' in fname or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest: raise ValueError('Raw evidence missing or altered: '+name+'/'+fname)
        rawjson = lambda f: json.loads((base/'raw'/f).read_bytes())
        if name == 'valkey_image_scan':
            scan = rawjson('valkey-core-scan.json')
            if not scan.get('Results') or any(r.get(k) for r in scan['Results'] for k in ('Vulnerabilities','Secrets','Misconfigurations')) or scan.get('Metadata',{}).get('ImageID') != controller_image_id:
                raise ValueError('Valkey scan raw evidence has findings or is for another image')
        if name == 'license_compliance':
            if rawjson('license-gate.json').get('violations') != [] or not any(r.get('Class') == 'license' for r in rawjson('valkey-core-license-scan.json').get('Results',[])):
                raise ValueError('Licence gate violations or raw licence scan missing')
        if name == 'argocd_image_provenance':
            prov = rawjson('argocd-compat.json')
            if prov.get('status') != 'PASS' or not prov.get('results') or not all(prov['results'].values()) or not {'index_digest_reconciled','publisher_signature'} <= set(prov['results']):
                raise ValueError('Argo CD provenance raw evidence failed')
        if name == 'argocd_manifests_reviewed' and rawjson('argocd-manifests-verification.json').get('violations') != []:
            raise ValueError('Argo CD manifest content verification failed')
        if name == 'argocd_manifests_reviewed' and (rawjson('argocd-rbac-audit.json').get('gate') != 'argocd_rbac_least_privilege' or rawjson('argocd-rbac-audit.json').get('violations') != []):
            raise ValueError('Argo CD least-privilege RBAC audit failed')
        if name == 'argocd_v3_6_3_compatibility':
            k = rawjson('argocd-k8s-integration.json'); checks = k.get('checks') or {}
            if k.get('status') != 'PASS' or k.get('failed') or k.get('missing') or any(checks.get(c) is not True for c in K8S_REQUIRED) or any(v is not True for v in checks.values()):
                raise ValueError('Argo CD Kubernetes integration evidence failed or incomplete')
            node = json.loads((ARGO_DIR/'kind-node.lock.json').read_text())
            version = re.fullmatch(r'1\.35\.(\d+)',node['version'])
            if (not version or int(version[1]) < 11 or k.get('node_image') != node['image'] or k.get('node_version') != node['version']
                    or k.get('node_lock_sha256') != _sha256_file(ARGO_DIR/'kind-node.lock.json')
                    or (k.get('evidence') or {}).get('server_version') != 'v'+node['version']
                    or (k.get('evidence') or {}).get('argocd_image_id') != argo_image_id):
                raise ValueError('Argo CD integration is for a different image or Kubernetes node')
            if (k.get('evidence') or {}).get('valkey_image_id') != controller_image_id or not all((k['evidence'].get('cache_operations_redacted') or {}).get(c) for c in ('argocd-server','argocd-repo-server','argocd-application-controller')):
                raise ValueError('Argo CD integration not bound to the final Valkey image or lacks cache-operation evidence')
        if name == 'argocd_image_scan':
            scan = rawjson('argocd-image-scan.json')
            if not argo_image_id or body.get('image_id') != argo_image_id or scan.get('Metadata',{}).get('ImageID') != argo_image_id or not scan.get('Results') or any(r.get(k) for r in scan['Results'] for k in ('Vulnerabilities','Secrets','Misconfigurations')):
                raise ValueError('Argo CD image scan has unresolved findings, is for another image, or is missing')
            build = rawjson('argocd-build.json')
            if build != {'image_id':argo_image_id,'reproduced_image_id':argo_image_id,
                         'inputs_sha256':_sha256_file(ARGO_DIR/'image-inputs.lock.json')}:
                raise ValueError('Argo CD reproducibility or reviewed build inputs failed')
            review = runpy.run_path(str(ARGO_DIR/'review_inputs.py'))
            lic = rawjson('argocd-license-scan.json')
            if (lic.get('Metadata',{}).get('ImageID') != argo_image_id
                    or review['license_inventory'](base/'raw'/'argocd-license-scan.json') != review['load_lock'](ARGO_DIR/'image-inputs.lock.json')['license_inventory_sha256']):
                raise ValueError('Argo CD license evidence differs from the reviewed inventory')
            sbom = rawjson('argocd-sbom.json')
            if sbom.get('bomFormat') != 'CycloneDX' or not sbom.get('components'):
                raise ValueError('Argo CD SBOM missing or incomplete')
        if name == 'vulnerability_intelligence':
            from datetime import datetime, timedelta
            meta = rawjson('trivy-db-metadata.json'); vi = rawjson('vulnerability-intelligence.json'); ts = _trivy_ts
            if vi.get('violations') != [] or ts(meta['DownloadedAt']) - ts(meta['UpdatedAt']) > timedelta(hours=48) or abs(ts(vi['checked_at']) - ts(meta['DownloadedAt'])) > timedelta(hours=2):
                raise ValueError('Vulnerability intelligence is stale or not refreshed for this run')
        if name == 'valkey_runtime_and_revocation':
            import xml.etree.ElementTree as ET
            suite = ET.fromstring((base/'raw'/'junit.xml').read_bytes()); suite = suite if suite.tag == 'testsuite' else suite.find('testsuite')
            if suite is None or int(suite.get('tests','0')) < 40 or any(int(suite.get(k,'0')) for k in ('failures','errors','skipped')):
                raise ValueError('Mandatory runtime tests failed, were skipped, or are too few')


def verify_portfolio_approval(revision, repository, *, now=None):
    """Verify an owner-signed, narrowly scoped approval before any registry write."""
    import time
    now = int(time.time()) if now is None else now
    owner = os.environ.get('GITHUB_REPOSITORY_OWNER_ID')
    if (repository != 'sufiyannadeem/cloudforge-ai' or not owner or not owner.isdecimal()
            or os.environ.get('GITHUB_ACTOR_ID') != owner
            or os.environ.get('GITHUB_ACTOR') != repository.split('/')[0]
            or os.environ.get('GITHUB_TRIGGERING_ACTOR') != os.environ.get('GITHUB_ACTOR')):
        raise ValueError('Portfolio publication requires the repository owner')
    envelope = json.loads(os.environ['PORTFOLIO_PUBLICATION_APPROVAL'])
    statement = envelope['statement']
    run_id = os.environ.get('GITHUB_RUN_ID', '')
    run_attempt = os.environ.get('GITHUB_RUN_ATTEMPT', '')
    if not all(re.fullmatch(r'[1-9][0-9]*', value) for value in (run_id, run_attempt)):
        raise ValueError('Exact portfolio workflow run and attempt required')
    expected = {'repository':repository, 'revision':revision, 'owner_id':owner,
                'run_id':run_id, 'run_attempt':run_attempt,
                'scope':'synthetic-portfolio-only', 'independent_review':False,
                'customer_data':False, 'external_ai':False}
    issued, expires = statement['issued_at'], statement['expires_at']
    if (set(statement) != set(expected) | {'issued_at','expires_at'}
            or any(statement[k] != v for k,v in expected.items())
            or any(statement[k] is not False for k in ('independent_review','customer_data','external_ai'))
            or type(issued) is not int or type(expires) is not int
            or not issued <= now < expires <= issued + 3600):
        raise ValueError('Invalid, expired or out-of-scope portfolio approval')
    key = os.environ['PORTFOLIO_PUBLICATION_PUBLIC_KEY'].strip().encode()
    pin = os.environ['PORTFOLIO_PUBLICATION_KEY_SHA256']
    if hashlib.sha256(key).hexdigest() != pin:
        raise ValueError('Portfolio approver public-key pin mismatch')
    durable = runpy.run_path(str(Path(__file__).with_name('durable-release.py')))
    with tempfile.TemporaryDirectory(prefix='cloudforge-portfolio-key-') as directory:
        public = Path(directory)/'owner.pem'
        public.write_bytes(key)
        durable['verify_signature'](durable['canonical'](statement), bytes.fromhex(envelope['signature']), public)
    return hashlib.sha256(durable['canonical'](envelope)).hexdigest()


def verify_portfolio_branch(repository):
    rules = json.loads(run('gh', 'api', f'repos/{repository}/rules/branches/main'))
    checks = {check['context'] for rule in rules if rule['type']=='required_status_checks'
              for check in rule['parameters']['required_status_checks']}
    if not {'Security Gate','All CI Checks Passed'} <= checks or not any(
            rule['type']=='pull_request' for rule in rules):
        raise ValueError('Portfolio publication requires the protected PR and security checks')


def publish(root, revision, output):
    if (os.getenv('GITHUB_ACTIONS') != 'true' or os.getenv('GITHUB_EVENT_NAME') != 'workflow_dispatch'
            or os.getenv('GITHUB_REF') != 'refs/heads/main' or os.getenv('RELEASE_PUBLISH_APPROVED') != 'true'):
        raise ValueError('Publishing requires the protected manual main release job')
    repository = os.environ['GITHUB_REPOSITORY'].lower()
    if not re.fullmatch(r'[a-z0-9_.-]+/[a-z0-9_.-]+',repository): raise ValueError('Invalid repository')
    revision = revision_argument(revision)
    if os.getenv('GITHUB_SHA') != revision:
        raise ValueError('Publication source differs from hosted source')
    profile = os.getenv('RELEASE_PUBLICATION_PROFILE', 'enterprise')
    if profile not in {'enterprise','portfolio'}:
        raise ValueError('Unknown publication profile')
    portfolio = profile == 'portfolio'
    environment = 'release-portfolio' if portfolio else 'release'
    if portfolio:
        verify_portfolio_approval(revision, repository)
        verify_portfolio_branch(repository)
        verify_release_environment(json.loads(run('gh','api',f'repos/{repository}/environments/{environment}')), portfolio=True)
    else:
        verify_release_environment(json.loads(run('gh','api',f'repos/{repository}/environments/{environment}')))
    root = checked_path(root)
    output = checked_path(output)
    run_id, run_attempt = os.environ['GITHUB_RUN_ID'], os.environ['GITHUB_RUN_ATTEMPT']
    checked = artifacts(root,revision)
    images = {}
    evidence = {}
    def docker(*args): return subprocess.check_output(['docker',*args],stderr=subprocess.DEVNULL,text=True).strip()
    for archive, meta in checked:
        docker('load','--input',str(archive))
        if docker('image','inspect',meta['local_image'],'--format','{{.Id}}') != meta['image_id']:
            raise ValueError('Loaded image differs from scanned image')
        if 'config_sha256' in meta:
            loaded_config = docker('image','inspect',meta['image_id'],'--format','{{json .Config}}')
            loaded_config_sha = image_config_sha256(json.loads(loaded_config))
            if loaded_config_sha != meta['config_sha256']:
                raise ValueError('Loaded image configuration differs from scanned image')
        loaded_layers = None
        if 'layers' in meta:
            loaded_layers = json.loads(docker('image','inspect',meta['image_id'],'--format','{{json .RootFS.Layers}}'))
            if loaded_layers != meta['layers']:
                raise ValueError('Loaded image layers differ from scanned image metadata')
        scan_meta = json.loads((archive.parent/'scan.json').read_bytes()).get('Metadata',{})
        scanned_layers = scan_meta.get('DiffIDs') or scan_meta.get('ImageConfig',{}).get('rootfs',{}).get('diff_ids')
        if scanned_layers is not None:
            if loaded_layers is None:
                loaded_layers = json.loads(docker('image','inspect',meta['image_id'],'--format','{{json .RootFS.Layers}}'))
            if loaded_layers != scanned_layers:
                raise ValueError('Loaded image layer content differs from scanned image')
    for archive, meta in checked:
        predicate = provenance(meta,repository,revision,run_id,run_attempt)
        repo = 'ghcr.io/' + repository + '/' + meta['service']
        tag = repo + ':candidate-' + revision + '-' + run_id + '-' + run_attempt
        docker('tag',meta['image_id'],tag)
        push_output = docker('push',tag)
        pushed = set(re.findall(r'digest:\s*(sha256:[0-9a-f]{64})', push_output))
        if len(pushed) != 1: raise ValueError('Published registry digest unavailable')
        published_ref = repo + '@' + next(iter(pushed))
        refs = json.loads(docker('image','inspect',tag,'--format','{{json .RepoDigests}}'))
        if not DIGEST.fullmatch(published_ref) or published_ref not in refs:
            raise ValueError('Published registry digest unavailable')
        images[meta['service']] = published_ref
        predicate_file = archive.parent/'provenance.json'
        predicate_file.write_text(json.dumps(predicate))
        run('cosign','sign','--yes',published_ref)
        run('cosign','attest','--yes','--type',PREDICATE,'--predicate',str(predicate_file),published_ref)
        evidence[meta['service']] = predicate['artifact']
    manifest = {'revision':revision,'run_id':run_id,
                'run_attempt':run_attempt,'images':images,'provenance':evidence,
                'semantic_binding':base64.b64encode(read_review_bytes(root/'image-aiops-rag/semantic.json')).decode()}
    if portfolio:
        approval_hash = verify_portfolio_approval(revision, repository)
        manifest['publication'] = {'scope':'synthetic-portfolio-only', 'independent_review':False,
                                   'approval_sha256':approval_hash}
        verify_manifest(manifest,repository,revision,run_id,run_attempt,portfolio=True)
    else:
        verify_manifest(manifest,repository,revision,run_id,run_attempt)
    # One exact contract binds source, all nine images, raw scans/SBOMs and semantic inputs.
    # A detached keyless bundle permits independent offline persistence and verification.
    contract = root/'release-contract.json'
    contract_text = json.dumps(manifest,sort_keys=True,separators=(',',':'))+'\n'
    write_review_text(contract, contract_text)
    bundle = root/'release-contract.sigstore.json'
    run('cosign','sign-blob','--yes','--bundle',str(bundle),str(contract))
    run('cosign','verify-blob','--certificate-identity',workflow_identity(repository),
        '--certificate-oidc-issuer',ISSUER,'--certificate-github-workflow-sha',revision,
        '--certificate-github-workflow-repository',repository,
        '--certificate-github-workflow-ref','refs/heads/main',
        '--certificate-github-workflow-trigger','workflow_dispatch',
        '--bundle',str(bundle),str(contract))
    # No consumable release manifest until every signature and claim verifies.
    write_review_text(output, contract_text)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--artifacts',type=workspace_path)
    parser.add_argument('--revision',type=revision_argument)
    parser.add_argument('--repository')
    parser.add_argument('--run-id')
    parser.add_argument('--run-attempt')
    parser.add_argument('--publish',action='store_true')
    parser.add_argument('--config',type=read_review_json)
    parser.add_argument('--manifest',type=read_review_json,help='Optional compatibility view; must equal the authenticated contract')
    parser.add_argument('--contract-file',type=workspace_path)
    parser.add_argument('--contract-bundle',type=workspace_path)
    parser.add_argument('--contract-sha256')
    parser.add_argument('--output',type=workspace_path,required=True)
    args=parser.parse_args()
    if args.output.exists(): parser.error('Refusing to overwrite an existing output')
    if args.publish: publish(args.artifacts,args.revision,args.output)
    else:
        if not all([args.repository,args.revision,args.run_id,args.run_attempt]):
            parser.error('Trusted --repository, --revision, --run-id and --run-attempt are required')
        if not all([args.contract_file,args.contract_bundle,args.contract_sha256]):
            parser.error('Exact --contract-file, --contract-bundle and independently approved --contract-sha256 required')
        manifest=verify_contract(args.contract_file,args.contract_bundle,args.contract_sha256,args.repository,args.revision)
        if args.manifest is not None and args.manifest != manifest:
            parser.error('Compatibility manifest differs from authenticated contract')
        verify_manifest(manifest,args.repository,args.revision,args.run_id,args.run_attempt)
        config=select_images(args.config,manifest)
        write_review_text(args.output, json.dumps(config,indent=2)+'\n')
