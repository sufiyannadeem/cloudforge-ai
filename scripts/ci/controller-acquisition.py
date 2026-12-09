"""Bounded supplement for existing hosted acquisition. Quarantine only; never run assets.

A checksum receipt is not publisher authentication, scanner success or permission
activation. Existing release/image/gate verification remains mandatory afterward.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import time
import urllib.parse
import urllib.request

ROOT=Path(__file__).resolve().parents[2]
LOCK=ROOT/'ci/controller-acquisition.json'
ORIGINS = {
    "github.com": "https://github.com",
    "release-assets.githubusercontent.com": "https://release-assets.githubusercontent.com",
    "objects.githubusercontent.com": "https://objects.githubusercontent.com",
    "raw.githubusercontent.com": "https://raw.githubusercontent.com",
    "quay.io": "https://quay.io",
    "registry-1.docker.io": "https://registry-1.docker.io",
    "dl.k8s.io": "https://dl.k8s.io",
    "cdn.dl.k8s.io": "https://cdn.dl.k8s.io",
    "get.helm.sh": "https://get.helm.sh",
}
HOSTS = frozenset(ORIGINS)
DOCKER_TOKEN_URLS = {
    "kindest/node": "https://auth.docker.io/token?service=registry.docker.io&scope=repository%3Akindest%2Fnode%3Apull",
    "library/redis": "https://auth.docker.io/token?service=registry.docker.io&scope=repository%3Alibrary%2Fredis%3Apull",
    "library/alpine": "https://auth.docker.io/token?service=registry.docker.io&scope=repository%3Alibrary%2Falpine%3Apull",
    "library/python": "https://auth.docker.io/token?service=registry.docker.io&scope=repository%3Alibrary%2Fpython%3Apull",
}
DOCKER_REPOS = frozenset(DOCKER_TOKEN_URLS)


class DenyTokenRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        raise ValueError("Registry token redirect denied")


def registry_token_url(repo):
    if repo not in DOCKER_TOKEN_URLS:
        raise ValueError("Public registry repository not approved")
    return DOCKER_TOKEN_URLS[repo]
MAX_OBJECT=300*1024*1024
MAX_TOTAL=2*1024*1024*1024
MAX_RECORDS=256


def strict_json(raw):
    def unique(pairs):
        result={}
        for key,value in pairs:
            if key in result:raise ValueError('Duplicate JSON key')
            result[key]=value
        return result
    return json.loads(raw,object_pairs_hook=unique)


def checked_url(value,redirect=False):
    if not isinstance(value,str) or any(ord(c)<33 or ord(c)>=127 or c=='\\' for c in value):raise ValueError('Invalid URL')
    p=urllib.parse.urlsplit(value)
    if (p.scheme!='https' or p.hostname not in HOSTS or p.username is not None or p.password is not None
            or p.port not in (None,443) or p.fragment or p.query and not redirect):
        raise ValueError('Unapproved artifact URL')
    decoded = urllib.parse.unquote(p.path)
    if (not p.path.startswith("/")
            or "//" in decoded
            or "\\" in decoded
            or "%" in decoded
            or any(ord(c)<32 or ord(c)==127 for c in decoded)
            or any(part in (".", "..") for part in decoded.split("/"))):
        raise ValueError("Ambiguous artifact path")
    if not redirect:
        if p.hostname in {'quay.io','registry-1.docker.io'}:
            if not re.fullmatch(r'/v2/[a-z0-9_./-]+/(manifests|blobs)/sha256:[0-9a-f]{64}',p.path):
                raise ValueError('Only digest-addressed registry objects')
        elif p.hostname=='get.helm.sh':
            if not re.fullmatch(r'/helm-v[0-9]+\.[0-9]+\.[0-9]+-linux-amd64\.tar\.gz',p.path):
                raise ValueError('Only pinned Helm amd64 release archive')
        elif p.hostname=='dl.k8s.io':
            if not re.fullmatch(r'/release/v[0-9]+\.[0-9]+\.[0-9]+/bin/linux/amd64/(kubectl|kube-apiserver|kube-controller-manager|kube-scheduler|kube-proxy|kubelet)',p.path):
                raise ValueError('Only pinned Kubernetes amd64 release binaries')
        elif p.hostname=='raw.githubusercontent.com':
            if not re.fullmatch(r'/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/[0-9a-f]{40}/[^?#]+',p.path):
                raise ValueError('Immutable source commit required')
        elif p.hostname!='github.com' or '/releases/download/' not in p.path:
            raise ValueError('Only exact release assets or committed sources')
    if not redirect and p.hostname == "registry-1.docker.io":
        repo = p.path[4:].rsplit("/", 2)[0]
        if repo not in DOCKER_REPOS:
            raise ValueError("Public registry repository not approved")

    return ORIGINS[p.hostname] + p.path + (
        "?" + p.query if p.query else ""
    )


def checked_redirect(source, destination):
    source = urllib.parse.urlsplit(
        checked_url(source, redirect=True)
    )
    target_url = checked_url(destination, redirect=True)
    target = urllib.parse.urlsplit(target_url)

    # Kubernetes CDN must preserve the exact pinned binary path.
    if (source.hostname == "dl.k8s.io"
            and target.hostname == "cdn.dl.k8s.io"
            and source.path == target.path
            and not source.query and not target.query):
        checked_url(source.geturl())
        return target_url

    # GitHub release delivery may use signed asset URLs.
    if (source.hostname == "github.com"
            and target.hostname in {
                "release-assets.githubusercontent.com",
                "objects.githubusercontent.com",
            }
            and not source.query
            and target.path.startswith(
                ("/github-production-release-asset-",
                 "/github-production-release-asset/")
            )):
        checked_url(source.geturl())
        return target_url

    raise ValueError("Unapproved artifact redirect transition")


class Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self, request, fp, code, msg, headers, newurl
    ):
        target = checked_redirect(request.full_url, newurl)
        redirected = super().redirect_request(
            request, fp, code, msg, headers, target
        )
        if redirected is not None:
            sensitive = {
                "authorization", "proxy-authorization", "cookie"
            }
            for mapping in (
                redirected.headers,
                redirected.unredirected_hdrs,
            ):
                for name in tuple(mapping):
                    if name.lower() in sensitive:
                        del mapping[name]
        return redirected



ALLOWED_VERIFICATION_METHODS = frozenset({
    'helm-provenance',
    'cosign-keyless',
    'cosign-keyless+tarball-sha256',
    'upstream-source-bound',
    'official-release-digest',
})
TARBALL_COSIGN_MATERIALS = frozenset({
    'kubernetes_src_certificate',
    'kubernetes_src_sha256_file',
    'kubernetes_src_signature',
    'kubernetes_src_tar_gz',
    'release_metadata',
    'source_release_binding',
    'swagger_json_sha256',
    'verified_trusted_root',
})


def validate(lock):
    if (lock.get('schema_version')!=1 or lock.get('activation_enabled') is not False
            or lock.get('status')!='COMPLETE_FOR_QUARANTINE_REVIEW' or lock.get('blockers')!=[]):
        raise ValueError('Controller lock incomplete; no acquisition allowed')
    records=lock['objects']
    if not isinstance(records,list) or not 1<=len(records)<=MAX_RECORDS:raise ValueError('Bounded inventory required')
    ids=set();sizes={}
    for record in records:
        if (set(record)!={'id','version','url','sha256','bytes','license','publisher_verification'}
                or not isinstance(record['id'],str) or not re.fullmatch('[a-z0-9-]{1,96}',record['id'])
                or record['id'] in ids or not record['version'] or not record['license']
                or type(record['bytes']) is not int or not 0<record['bytes']<=MAX_OBJECT
                or not isinstance(record['sha256'],str) or not re.fullmatch('[0-9a-f]{64}',record['sha256'])
                or record['sha256']=='0'*64):
            raise ValueError('Missing or ambiguous artifact pin/license/size')
        checked_url(record['url'])
        verification=record['publisher_verification']
        if (set(verification)!={'method','identity','materials'}
                or verification['method'] not in ALLOWED_VERIFICATION_METHODS
                or not verification['identity'] or not verification['materials']):
            raise ValueError('Explicit publisher verification inputs required')
        for value in verification['materials'].values():
            if not isinstance(value,str) or not re.fullmatch('[0-9a-f]{64}',value) or value=='0'*64:
                raise ValueError('Verification material hash missing')
        if verification['method'] == 'cosign-keyless+tarball-sha256':
            mats = verification['materials']
            if not TARBALL_COSIGN_MATERIALS.issubset(mats) or mats['swagger_json_sha256'] != record['sha256']:
                raise ValueError('Cosign tarball binding inputs incomplete or swagger_json_sha256 mismatch')
        if record['sha256'] in sizes and sizes[record['sha256']]!=record['bytes']:
            raise ValueError('Conflicting duplicate object size')
        ids.add(record['id']);sizes[record['sha256']]=record['bytes']
    if sum(sizes.values())>MAX_TOTAL:raise ValueError('Total quarantine byte budget exceeded')
    return sum(sizes.values())


def load(path=LOCK):
    if Path(path).absolute()!=LOCK or LOCK.is_symlink():raise ValueError('Only checked-in controller lock')
    if os.getenv('GITHUB_ACTIONS')!='true' or os.getenv('RUNNER_ENVIRONMENT')!='github-hosted':
        raise ValueError('Hosted CI only')
    if os.getenv('CI_CONTROLLER_ACQUISITION_APPROVED')!='true':raise ValueError('Protected controller acquisition approval required')
    raw=LOCK.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=os.getenv('CI_CONTROLLER_ACQUISITION_LOCK_SHA256'):
        raise ValueError('Controller lock differs from environment-approved hash')
    lock=strict_json(raw);validate(lock)
    return lock,hashlib.sha256(raw).hexdigest()


def download(record,target):
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),Redirect())
    source=checked_url(record['url'])
    headers={'User-Agent':'CloudForge-approved-quarantine','Accept':'application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json'}
    parsed=urllib.parse.urlsplit(source)
    if parsed.hostname=='registry-1.docker.io':
        repo=parsed.path[4:].rsplit('/',2)[0]
        if repo not in {'kindest/node','library/redis','library/alpine','library/python'}:raise ValueError('Public registry repository not approved')
        token_url = registry_token_url(repo)
        token_opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            DenyTokenRedirect()
        )
        # Fixed anonymous pull-token endpoint, no ambient Docker/cloud credentials.
        with token_opener.open(token_url,timeout=30) as response:
            raw=response.read(16385)
        if len(raw)>16384:raise ValueError('Public token metadata limit')
        token=strict_json(raw)['token']
        if not isinstance(token,str) or not 1<=len(token)<=8192:raise ValueError('Invalid anonymous registry token')
        headers['Authorization']='Bearer '+token
    request=urllib.request.Request(source,headers=headers)
    digest=hashlib.sha256();count=0;deadline=time.monotonic()+120
    with opener.open(request,timeout=30) as response,target.open('xb') as output:
        while True:
            if time.monotonic()>deadline:raise ValueError('Object acquisition deadline exceeded')
            chunk=response.read(min(65536,record['bytes']-count+1))
            if not chunk:break
            count+=len(chunk)
            if count>record['bytes']:raise ValueError('Exact object byte budget exceeded')
            digest.update(chunk);output.write(chunk)
        output.flush();os.fsync(output.fileno())
    if count!=record['bytes'] or digest.hexdigest()!=record['sha256']:
        raise ValueError('Object size/hash mismatch')
    target.chmod(0o400)


def quarantine(lock,lock_hash,dest):
    validate(lock)
    # Temporary isolated CI storage only. No checkout paths, symlink traversal,
    # extraction, registry credentials, Docker daemon, execution or GITHUB_ENV export.
    dest=Path(os.path.abspath(dest));temp=Path(os.environ['RUNNER_TEMP']).resolve(strict=True)
    if any(p.is_symlink() for p in (dest,*dest.parents)) or not dest.resolve().is_relative_to(temp) or dest==temp:
        raise ValueError('New nonsymlink quarantine under RUNNER_TEMP required')
    dest.mkdir(mode=0o700,exist_ok=False)
    seen=set()
    previous=os.umask(0o077)
    try:
        deadline=time.monotonic()+600
        for record in lock['objects']:
            if time.monotonic()>deadline:raise ValueError('Quarantine acquisition deadline exceeded')
            if record['sha256'] in seen:continue
            download(record,dest/record['sha256']);seen.add(record['sha256'])
        receipt={'lock_sha256':lock_hash,'object_sha256':sorted(seen),'status':'CHECKSUM_VERIFIED_QUARANTINE_ONLY',
                 'publisher_authenticated':False,'execution_allowed':False,'permission_activation_allowed':False}
        with (dest/'receipt.json').open('x') as stream:
            json.dump(receipt,stream,sort_keys=True);stream.flush();os.fsync(stream.fileno())
    finally:os.umask(previous)
    return receipt


def main(mode,output):
    lock,lock_hash=load()
    if mode=='controllers-plan':
        print(json.dumps({'lock_sha256':lock_hash,'unique_download_bytes':validate(lock),'execution_allowed':False}))
    else:
        if output is None:raise ValueError('Quarantine output required')
        quarantine(lock,lock_hash,output)
        print('Checksum-verified quarantine only; publisher verification and all mandatory gates remain required.')
