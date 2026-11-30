"""Protected offline-testable adapters; not exposed by any HTTP route.

No API call, token read, enrollment or background task occurs at construction.
Refresh revocation state separately from read-only admission. API observation uses
exact GETs only; transport and cluster evidence are operator-pinned trust inputs.
"""
import hashlib
import json
from pathlib import Path
import re
import runpy
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT=Path(__file__).resolve().parents[2]
DURABLE=runpy.run_path(str(ROOT/'scripts/durable-release.py'))
canonical=DURABLE['canonical']


def strict_json(raw):
    def unique(pairs):
        result={}
        for key,value in pairs:
            if key in result:raise ValueError('Duplicate JSON field')
            result[key]=value
        return result
    return json.loads(raw,object_pairs_hook=unique,parse_constant=lambda _:(_ for _ in ()).throw(ValueError('Non-finite JSON')))


class SignedRevocations:
    def __init__(self,journal,key,key_sha256,issuer,scope,source,clock=time.time):
        self.journal,self.key,self.key_sha256=journal,Path(key),key_sha256
        self.issuer,self.scope,self.source,self.clock=issuer,scope,source,clock

    def verify(self,envelope):
        if set(envelope)!={'statement','signature'}:raise ValueError('Exact revocation envelope')
        statement=envelope['statement'];now=int(self.clock())
        fields={'purpose','issuer','sequence','previous_sha256','scope_sha256','source','checked_at','expires_at','intent_ids','approval_ids','reviewers'}
        if (set(statement)!=fields or statement['purpose']!='release-revocations' or statement['issuer']!=self.issuer
                or statement['scope_sha256']!=self.scope or statement['source']!=self.source
                or type(statement['sequence']) is not int or statement['sequence']<1
                or any(type(statement[k]) is not int for k in ['checked_at','expires_at'])
                or not 0<=now-statement['checked_at']<=30 or not now<statement['expires_at']<=statement['checked_at']+30):
            raise ValueError('Stale or unbound revocation statement')
        for name in ['intent_ids','approval_ids','reviewers']:
            values=statement[name]
            if not isinstance(values,list) or len(values)>4096 or len(set(values))!=len(values):raise ValueError('Bounded unique revocations')
            if name=='reviewers':
                if any(type(v) is not int or v<=0 for v in values):raise ValueError('Invalid reviewer')
            elif any(not isinstance(v,str) or not re.fullmatch('[A-Za-z0-9-]{1,128}',v) for v in values):raise ValueError('Invalid ID')
        if hashlib.sha256(self.key.read_bytes()).hexdigest()!=self.key_sha256:raise ValueError('Revocation authority pin mismatch')
        DURABLE['verify_signature'](canonical(statement),bytes.fromhex(envelope['signature']),self.key)
        return statement

    def latest(self):
        head,events=self.journal.snapshot()
        previous=[e['envelope'] for e in events if e.get('kind')=='revocation-checkpoint'
                  and e.get('scope')==self.scope and e.get('source')==self.source]
        return head,previous[-1] if previous else None

    def refresh(self,envelope):
        # Protected control-plane call only, NEVER called inside admission.
        envelope=strict_json(canonical(envelope));statement=self.verify(envelope)
        head,previous=self.latest()
        if previous:
            old=previous['statement']
            if statement==old:return 'unchanged'
            if (statement['sequence']!=old['sequence']+1
                    or statement['previous_sha256']!=hashlib.sha256(canonical(old)).hexdigest()
                    or any(not set(old[k])<=set(statement[k]) for k in ['intent_ids','approval_ids','reviewers'])):
                raise ValueError('Revocation rollback/fork or removed revocations')
        elif statement['sequence']!=1 or statement['previous_sha256'] is not None:
            raise ValueError('Initial revocation checkpoint required')
        self.journal.append({'kind':'revocation-checkpoint','scope':self.scope,'source':self.source,'envelope':envelope},expected_head=head)
        return 'refreshed'

    def read(self):
        _,envelope=self.latest()
        if envelope is None:raise ValueError('Authenticated revocation state unavailable')
        statement=self.verify(envelope)
        return {key:statement[key] for key in ['checked_at','scope_sha256','source','intent_ids','approval_ids','reviewers']}


class HTTPSAPITransport:
    def __init__(self,endpoint,ca_file,projected_token_file):
        p=urllib.parse.urlsplit(endpoint)
        if (p.scheme!='https' or not p.hostname or p.username or p.password or p.query or p.fragment
                or p.path not in ('','/') or p.port not in (None,443,6443)):
            raise ValueError('Exact HTTPS API endpoint required')
        self.endpoint=endpoint.rstrip('/');self.ca_file=ca_file;self.token_file=Path(projected_token_file)

    def __call__(self,path):
        if not path.startswith(('/api/','/apis/')) or any(x in path for x in ['..','?','#','\\']):raise ValueError('Exact API GET path')
        # Protected token mount must contain a short-lived audience-scoped API token;
        # API server validates it. No ambient AWS/kubeconfig/exec/IMDS credentials.
        with self.token_file.open('rb') as stream:token=stream.read(8193)
        if not 1<=len(token)<=8192 or any(c in token for c in [b'\n',b'\r',b'\x00']):raise ValueError('Invalid projected token')
        context=ssl.create_default_context(cafile=self.ca_file);context.minimum_version=ssl.TLSVersion.TLSv1_2
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self,*args,**kwargs):return None
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect(),urllib.request.HTTPSHandler(context=context))
        request=urllib.request.Request(self.endpoint+path,method='GET',headers={'Authorization':'Bearer '+token.decode('ascii'),'Accept':'application/json'})
        try:
            with opener.open(request,timeout=5) as response:
                if response.status!=200:raise ValueError('Unexpected API response')
                data=response.read(2*1024*1024+1)
        except urllib.error.HTTPError as error:
            # An authenticated API Status404 is required; proxy/cache generic404
            # or forbidden/timeout never establishes deletion.
            if error.code!=404:raise ValueError('API observation unavailable') from None
            raw=error.read(8193)
            if len(raw)>8192:raise ValueError('API Status limit')
            status=strict_json(raw)
            if status.get('kind')!='Status' or status.get('reason')!='NotFound' or status.get('code')!=404:
                raise ValueError('Not an authoritative API404')
            return None
        if len(data)>2*1024*1024:raise ValueError('Observation limit')
        return strict_json(data)


class IndependentAPIReader:
    def __init__(self,transport,cluster_uid,resources):
        # resources keyed by(namespace,group,version,resource,name); values bind
        # kind, apiVersion, known UID or None for first-create, exact owner UIDs.
        self.transport,self.cluster_uid,self.resources=transport,cluster_uid,resources

    def __call__(self,namespace,resource,subresource):
        identity=(namespace,resource['group'],resource['version'],resource['resource'],resource['name'])
        if identity not in self.resources or subresource not in {'','status','scale'}:raise ValueError('Unapproved observation scope')
        root=self.transport('/api/v1/namespaces/kube-system')
        if (not root or root.get('kind')!='Namespace' or root.get('metadata',{}).get('name')!='kube-system'
                or root['metadata'].get('uid')!=self.cluster_uid):raise ValueError('Wrong API cluster')
        for value in identity:
            if not isinstance(value,str) or '/' in value or not re.fullmatch('[A-Za-z0-9.-]*',value):raise ValueError('Invalid resource identity')
        prefix='/apis/'+resource['group']+'/'+resource['version'] if resource['group'] else '/api/'+resource['version']
        path=prefix+'/namespaces/'+namespace+'/'+resource['resource']+'/'+resource['name']
        expected=self.resources[identity]
        def validate(obj,scale=False):
            if obj is None:return
            metadata=obj['metadata']
            owners={o['uid'] for o in metadata.get('ownerReferences',[])}
            if (metadata.get('name')!=resource['name'] or metadata.get('namespace')!=namespace
                    or not isinstance(metadata.get('uid'),str) or not metadata['uid']
                    or not isinstance(metadata.get('resourceVersion'),str) or not metadata['resourceVersion']
                    or expected['uid'] is not None and metadata['uid']!=expected['uid']
                    or not scale and (obj.get('kind')!=expected['kind'] or obj.get('apiVersion')!=expected['apiVersion'] or owners!=set(expected['owner_uids']))
                    or scale and (obj.get('kind')!='Scale' or obj.get('apiVersion')!='autoscaling/v1')):
                raise ValueError('Observed identity/ownership mismatch')
        first=self.transport(path);validate(first)
        if not subresource:return first
        if first is None:raise ValueError('Parent missing during subresource observation')
        obj=self.transport(path+'/'+subresource);validate(obj,subresource=='scale')
        last=self.transport(path);validate(last)
        if (obj is None or last is None or any(first['metadata'][key]!=last['metadata'][key] or obj['metadata'][key]!=last['metadata'][key] for key in ['uid','resourceVersion'])):
            raise ValueError('Inconsistent subresource snapshot')
        return obj


class AuthenticatedAdmission:
    """No network listener. peer_names MUST come from verified TLS, never headers."""
    def __init__(self,reconciler,api_server_peer_names,namespace_projects):
        if (not api_server_peer_names or not namespace_projects
                or any(ns!='cf-'+project for ns,project in namespace_projects.items())):
            raise ValueError('Protected API-server enrollment and exact tenant registry required')
        self.reconciler,self.peers,self.targets=reconciler,frozenset(api_server_peer_names),dict(namespace_projects)

    def handle(self,peer_names,raw):
        uid=''
        try:
            if not peer_names or not set(peer_names)<=self.peers or len(raw)>1024*1024:
                raise ValueError('Unauthenticated or oversized admission')
            review=strict_json(raw);request=review['request'];uid=request['uid']
            if (review['apiVersion']!='admission.k8s.io/v1' or review['kind']!='AdmissionReview'
                    or not isinstance(uid,str) or not 1<=len(uid)<=128):raise ValueError('Invalid AdmissionReview')
            project=self.targets[request['namespace']]
            _,states=self.reconciler.snapshot();entry=states[project]
            matches=[]
            for transition in entry['intent']['transitions']:
                if transition['id'] in entry['done']:continue
                try:self.reconciler.check(project,transition['id'],request)
                except (ValueError,KeyError,TypeError):continue
                matches.append(transition['id'])
            if len(matches)!=1:raise ValueError('No unique approved transition')
            allowed=True
        except Exception:
            allowed=False
        return {'apiVersion':'admission.k8s.io/v1','kind':'AdmissionReview','response':{'uid':uid,'allowed':allowed}}
