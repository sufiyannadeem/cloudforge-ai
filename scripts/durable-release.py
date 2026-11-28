#!/usr/bin/env python3
"""Offline OCI image-layout evidence store. No publication or execution authority.
Trust anchors must be provisioned outside the artifact and protected from writers.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

KINDS = {'contract', 'semantic', 'provenance', 'sbom', 'scanner', 'signature'}
MEDIA = 'application/vnd.oci.image.manifest.v1+json'


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def digest(data):
    return 'sha256:' + hashlib.sha256(data).hexdigest()


def manifest_document(data):
    if len(data)>1024*1024:raise ValueError('Bounded OCI manifest required')
    document=json.loads(data)
    if document.get('schemaVersion')!=2 or document.get('mediaType')!=MEDIA or not isinstance(document.get('config'),dict):
        raise ValueError('OCI manifest required')
    layers=document.get('layers',[])
    if not isinstance(layers,list) or len(layers)!=len(KINDS):raise ValueError('Complete bounded inventory required')
    seen=set()
    for descriptor in [document['config'],*layers]:
        if (not isinstance(descriptor,dict) or not re.fullmatch(r'sha256:[0-9a-f]{64}',descriptor.get('digest',''))
                or type(descriptor.get('size')) is not int or not 0<=descriptor['size']<=512*1024*1024):
            raise ValueError('Bounded digest descriptor required')
    for layer in layers:
        kind=layer.get('annotations',{}).get('org.cloudforge.kind')
        if kind not in KINDS or kind in seen:raise ValueError('Exact unique evidence inventory required')
        seen.add(kind)
    return document


def verify_signature(data, signature, key):
    # Detached signatures bind canonical bytes; keys are operator-pinned, never bundle supplied.
    with tempfile.TemporaryDirectory() as directory:
        p = Path(directory)
        (p/'data').write_bytes(data)
        (p/'sig').write_bytes(signature)
        result = subprocess.run(['openssl', 'dgst', '-sha256', '-verify', str(key),
                                 '-signature', str(p/'sig'), str(p/'data')], capture_output=True)
        if result.returncode:
            raise ValueError('Untrusted signature')


def atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(name):
            os.unlink(name)


class Layout:
    def __init__(self, root):
        self.root = Path(root)

    def put(self, data, media='application/octet-stream'):
        identity = digest(data)
        path = self.root/'blobs/sha256'/identity[7:]
        if path.exists() and path.read_bytes() != data:
            raise ValueError('Corrupt existing immutable blob')
        atomic(path, data)
        return dict(mediaType=media, digest=identity, size=len(data))

    def get(self, descriptor):
        identity = descriptor['digest']
        if not re.fullmatch(r'sha256:[0-9a-f]{64}', identity):
            raise ValueError('Exact digest required')
        path = self.root/'blobs/sha256'/identity[7:]
        if path.is_symlink():
            raise ValueError('Symlink blob rejected')
        data = path.read_bytes()
        if digest(data) != identity or len(data) != descriptor['size']:
            raise ValueError('Wrong digest or size')
        return data

    def package(self, binding, artifacts):
        required = {'repository', 'source', 'workflow', 'run_id', 'run_attempt', 'signer'}
        if (set(binding) != required
                or not isinstance(binding['source'], str)
                or not re.fullmatch('[0-9a-f]{40}', binding['source'])
                or any(type(binding[k]) is not int or binding[k] <= 0 for k in ['run_id', 'run_attempt'])
                or any(not isinstance(binding[k], str) or not binding[k].strip() for k in ['repository', 'workflow', 'signer'])):
            raise ValueError('Exact source/run/signer binding required')
        if set(artifacts) != KINDS:
            raise ValueError('All evidence classes required')
        config = self.put(canonical(binding), 'application/vnd.cloudforge.release.v1+json')
        layers = []
        for kind in sorted(KINDS):
            item = self.put(artifacts[kind])
            item['annotations'] = {'org.cloudforge.kind': kind}
            layers.append(item)
        manifest = canonical(dict(schemaVersion=2, mediaType=MEDIA, config=config, layers=layers))
        result = self.put(manifest, MEDIA)
        atomic(self.root/'oci-layout', canonical({'imageLayoutVersion': '1.0.0'}))
        atomic(self.root/'index.json', canonical(dict(schemaVersion=2, manifests=[result])))
        return result

    def restore(self, descriptor, expected, signature, public_key, destination):
        manifest = self.get(descriptor)
        verify_signature(manifest, signature, public_key)
        parsed = manifest_document(manifest)
        if parsed['schemaVersion'] != 2 or parsed['mediaType'] != MEDIA:
            raise ValueError('Invalid OCI manifest')
        if json.loads(self.get(parsed['config'])) != expected:
            raise ValueError('Repository/source/run/signer mismatch')
        verified = {}
        for layer in parsed['layers']:
            kind = layer['annotations']['org.cloudforge.kind']
            if kind not in KINDS or kind in verified:
                raise ValueError('Invalid evidence inventory')
            verified[kind] = self.get(layer)
        if set(verified) != KINDS:
            raise ValueError('Missing evidence')
        # No extraction of attacker-controlled archives. Verify everything before creating output.
        destination = Path(destination)
        if destination.exists():
            raise ValueError('Restore requires a new destination')
        temporary = Path(tempfile.mkdtemp(dir=destination.parent))
        try:
            for kind, data in verified.items():
                atomic(temporary/kind, data)
            atomic(temporary/'manifest.json', manifest)
            os.rename(temporary, destination)
        finally:
            if temporary.exists():
                import shutil
                shutil.rmtree(temporary)
        return descriptor['digest']


class RegistryReader:
    """Read-only OCI distribution transport with pinned HTTPS origin and repository.

    A credential supplied by a secret broker must have pull-only repository access.
    Redirects are rejected to prevent credential forwarding. No tags are resolved.
    """
    def __init__(self, origin, repository, token=None):
        from urllib.parse import urlsplit
        url = urlsplit(origin)
        if (url.scheme != 'https' or not url.hostname or url.username or url.password
                or url.path not in {'', '/'} or url.query or url.fragment
                or not re.fullmatch(r'[a-z0-9]+(?:[._-][a-z0-9]+)*(?:/[a-z0-9]+(?:[._-][a-z0-9]+)*)+', repository)):
            raise ValueError('Pinned HTTPS registry/repository required')
        self.origin, self.repository, self.token = origin.rstrip('/'), repository, token

    def fetch(self, descriptor, manifest=False):
        from urllib.request import Request, build_opener, HTTPRedirectHandler
        identity = descriptor['digest']
        if not re.fullmatch(r'sha256:[0-9a-f]{64}', identity):
            raise ValueError('Digest-only retrieval required')
        size = descriptor['size']
        if manifest and (type(size) is not int or size>1024*1024):
            raise ValueError('Bounded OCI manifest required')
        if type(size) is not int or not 0 <= size <= 512*1024*1024:
            raise ValueError('Bounded artifact size required')
        class NoRedirect(HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                return None
        headers = {'Accept': MEDIA if manifest else 'application/octet-stream'}
        if self.token:
            headers['Authorization'] = 'Bearer ' + self.token
        request = Request(f'{self.origin}/v2/{self.repository}/{"manifests" if manifest else "blobs"}/{identity}', headers=headers)
        with build_opener(NoRedirect).open(request, timeout=30) as response:
            data = response.read(size+1)
        if len(data) != size or digest(data) != identity:
            raise ValueError('Registry digest mismatch')
        return data

    def cache(self, descriptor, layout):
        manifest = self.fetch(descriptor, manifest=True)
        parsed = manifest_document(manifest)
        # Every transitive object is pinned by the externally supplied manifest digest.
        for item in [parsed['config'], *parsed['layers']]:
            layout.put(self.fetch(item), item['mediaType'])
        layout.put(manifest, MEDIA)
        return descriptor


class RegistryPublisher(RegistryReader):
    """Protected controller adapter; never called by default or from package().

    Requires independently verified protected invocation and approval evidence.
    HTTP redirects/upload URLs may never cross the pinned registry origin.
    """
    def request(self, method, path, data=b'', content_type='application/octet-stream'):
        from urllib.request import Request, build_opener, HTTPRedirectHandler
        from urllib.parse import urlsplit
        if not self.token:
            raise ValueError('Repository-scoped publisher credential required')
        class NoRedirect(HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                return None
        url = self.origin+path if path.startswith('/') else path
        parsed, pinned = urlsplit(url), urlsplit(self.origin)
        if (parsed.scheme,parsed.netloc) != (pinned.scheme,pinned.netloc) or parsed.fragment or parsed.username or parsed.password:
            raise ValueError('Upload origin changed')
        prefix='/v2/'+self.repository+'/'
        valid=(method=='POST' and parsed.path==prefix+'blobs/uploads/'
               or method=='PUT' and (re.fullmatch(re.escape(prefix)+r'blobs/uploads/[A-Za-z0-9._-]+/?',parsed.path)
                                     or re.fullmatch(re.escape(prefix)+r'manifests/sha256:[0-9a-f]{64}',parsed.path)))
        if not valid:
            raise ValueError('Upload repository, operation or path changed')
        request=Request(url,data=data,method=method,headers={'Authorization':'Bearer '+self.token,'Content-Type':content_type})
        with build_opener(NoRedirect).open(request,timeout=30) as response:
            return response.status,dict(response.headers),response.read(1024*1024+1)

    def publish(self, descriptor, layout, invocation, verify_invocation):
        # Verifier is a trusted controller dependency, not caller-supplied HTTP code.
        verify_invocation(invocation, descriptor['digest'])
        manifest=layout.get(descriptor);parsed=manifest_document(manifest)
        for item in [parsed['config'],*parsed['layers']]:
            data=layout.get(item)
            status,headers,_=self.request('POST',f'/v2/{self.repository}/blobs/uploads/')
            if status!=202:
                raise ValueError('Registry upload was not accepted')
            location=next((v for k,v in headers.items() if k.lower()=='location'),None)
            if not location:
                raise ValueError('Registry upload location missing')
            from urllib.parse import quote
            location += ('&' if '?' in location else '?')+'digest='+quote(item['digest'],safe=':')
            status,_,_=self.request('PUT',location,data)
            if status!=201:
                raise ValueError('Registry blob persistence failed')
        status,_,_=self.request('PUT',f'/v2/{self.repository}/manifests/{descriptor["digest"]}',manifest,MEDIA)
        if status!=201 or self.fetch(descriptor,manifest=True)!=manifest:
            raise ValueError('Registry manifest persistence failed')
        return descriptor


def restore_keyless_contract(layout, descriptor, expected, contract_sha256, repository, source, destination):
    """Reuse the existing strict cosign contract verifier, never convert it to RSA.

    The OCI digest/expected binding must arrive through independent review policy.
    Keyless contract verification uses the existing required online trust path;
    no offline/insecure/transparency-log skip fallback is introduced.
    """
    import runpy
    manifest=manifest_document(layout.get(descriptor))
    if json.loads(layout.get(manifest['config']))!=expected:
        raise ValueError('Restore invocation mismatch')
    artifacts={}
    for layer in manifest['layers']:
        kind=layer['annotations']['org.cloudforge.kind']
        if kind in artifacts or kind not in KINDS:raise ValueError('Invalid inventory')
        artifacts[kind]=layout.get(layer)
    if set(artifacts)!=KINDS:raise ValueError('Incomplete evidence')
    verifier=runpy.run_path(str(Path(__file__).with_name('release-images.py')))
    with tempfile.TemporaryDirectory() as temporary:
        root=Path(temporary);(root/'contract').write_bytes(artifacts['contract']);(root/'bundle').write_bytes(artifacts['signature'])
        contract=verifier['verify_contract'](root/'contract',root/'bundle',contract_sha256,repository,source)
        if any(str(contract.get(k))!=str(expected[k]) for k in ['run_id','run_attempt']):
            raise ValueError('Keyless contract run/attempt mismatch')
        verifier['verify_manifest'](contract,repository,source,str(expected['run_id']),str(expected['run_attempt']))
        # Every other evidence digest remains bound by the independently pinned OCI
        # root. verify_contract authenticates existing release-image contract bytes.
        if Path(destination).exists():raise ValueError('New clean destination required')
        output=Path(destination);staging=Path(tempfile.mkdtemp(dir=output.parent))
        try:
            for kind,data in artifacts.items():atomic(staging/kind,data)
            atomic(staging/'manifest.json',layout.get(descriptor));os.rename(staging,output)
        finally:
            if staging.exists():
                import shutil
                shutil.rmtree(staging)
    return descriptor['digest']
