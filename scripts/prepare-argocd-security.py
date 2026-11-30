#!/usr/bin/env python3
"""Offline Argo acquisition/security binding, never install or activate a chart.

The exact chart, CRDs and image evidence must first be acquired and reviewed.
No latest tags, chart-default cluster-admin, generated certificate fallback or
fabricated SSO configuration may turn this into an installation authorization.
"""
import hashlib,json,re
from pathlib import Path


def validate(config,directory):
    if config.get('activation_enabled') is not False or config.get('schema_version')!=1:raise ValueError('Review-only contract required')
    root=Path(directory).resolve()
    for name in ['chart','crds']:
        entry=config[name]
        if not isinstance(entry.get('file'),str) or not re.fullmatch('[A-Za-z0-9._-]+',entry['file']):raise ValueError('Acquisition unavailable')
        path=root/entry['file']
        if path.is_symlink() or not path.is_file() or path.stat().st_size>32*1024*1024:raise ValueError('Bounded regular acquisition required')
        if not isinstance(entry.get('sha256'),str) or not re.fullmatch('[0-9a-f]{64}',entry['sha256']) or hashlib.sha256(path.read_bytes()).hexdigest()!=entry['sha256']:raise ValueError('Acquisition digest mismatch')
    signed=config.get('signed_release_controller_image')
    if config['images']['redis']!=signed:raise ValueError('Valkey image must equal the digest from the verified signed release contract (controller_images.valkey-core)')
    if not isinstance(config['chart'].get('version'),str) or not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+',config['chart']['version']):raise ValueError('Exact chart version required')
    if set(config['images'])!={'argocd','redis'} or any(not isinstance(image,str) or not re.fullmatch(r'[a-z0-9][a-z0-9./:_-]+@sha256:[0-9a-f]{64}',image) for image in config['images'].values()):raise ValueError('Immutable images required')
    if not re.fullmatch(r'[a-z0-9][a-z0-9./_-]*/valkey-core@sha256:[0-9a-f]{64}',config['images']['redis']) or config['images']['redis']==config['images']['argocd']:raise ValueError('Reviewed Valkey core image required (no Redis/stunnel/chart-default image)')
    if set(config['evidence'])!={'provenance_sha256','sbom_sha256','scanner_sha256','signature_sha256'} or any(not isinstance(value,str) or not re.fullmatch('[0-9a-f]{64}',value) for value in config['evidence'].values()):raise ValueError('Acquisition evidence incomplete')
    sso=config['sso']
    from urllib.parse import urlsplit
    issuer=urlsplit(sso['issuer'] or '')
    if issuer.scheme!='https' or not issuer.hostname or issuer.username or issuer.password or issuer.query or issuer.fragment:raise ValueError('Actual HTTPS SSO issuer required')
    if any(not isinstance(sso.get(k),str) or not sso[k] or '\n' in sso[k] or ',' in sso[k] for k in ['client_id','secret_reference','observer_group']):raise ValueError('Actual SSO bindings required')
    tls=config['tls']
    name=lambda v:isinstance(v,str) and re.fullmatch('[a-z0-9][a-z0-9-]*',v)
    clients=tls.get('redis_client_secrets')
    if set(tls)!={'server_secret','repo_secret','redis_secret','trust_configmap','redis_client_secrets','redis_probe_secret'} or not isinstance(clients,dict) or set(clients)!={'server','repo-server','application-controller'}:raise ValueError('Separate native TLS identities required')
    flat=[tls['server_secret'],tls['repo_secret'],tls['redis_secret'],tls['trust_configmap'],tls['redis_probe_secret'],*clients.values()]
    if any(not name(v) for v in flat) or len(set(flat))!=len(flat):raise ValueError('Separate native TLS identities required: every Secret/identity (3 Redis clients, probe, server, repo, redis) must be distinct')
    return config


def security_documents(config,namespace,tenant_namespace,alb_cidrs):
    import ipaddress
    if not re.fullmatch('cf-[0-9a-f-]{36}',tenant_namespace) or namespace!='argocd':raise ValueError('Exact namespaces required')
    if not alb_cidrs or any(not ipaddress.ip_network(c).is_private or ipaddress.ip_network(c).prefixlen<24 for c in alb_cidrs):raise ValueError('Reviewed ALB subnet CIDRs required')
    def doc(kind,name,spec,api='v1'):
        return {'apiVersion':api,'kind':kind,'metadata':{'name':name,'namespace':namespace},'spec':spec}
    labels=lambda component:{'podSelector':{'matchLabels':{'app.kubernetes.io/name':'argocd-'+component}}}
    def rule(components,ports):return {'to':[labels(c) for c in components],'ports':[{'protocol':'TCP','port':p} for p in ports]}
    docs=[doc('NetworkPolicy','default-deny',{'podSelector':{},'policyTypes':['Ingress','Egress']},'networking.k8s.io/v1')]
    # Explicit component matrix; no namespace-wide allow. DNS remains bounded to CoreDNS.
    for component in ['server','repo-server','application-controller','redis']:
        egress=[];ingress=[]
        if component in ['server','application-controller']:
            egress += [rule(['repo-server'],[8081]),rule(['redis'],[6380])]
        if component=='repo-server':egress += [rule(['redis'],[6380])]
        if component=='server':ingress=[{'from':[{'ipBlock':{'cidr':c}} for c in alb_cidrs],'ports':[{'protocol':'TCP','port':30444}]}]
        if component=='repo-server':ingress=[{'from':[labels('server'),labels('application-controller')],'ports':[{'protocol':'TCP','port':8081}]}]
        if component=='redis':ingress=[{'from':[labels('server'),labels('repo-server'),labels('application-controller')],'ports':[{'protocol':'TCP','port':6380}]}]
        # API server, SSO issuer and Git/registry proxy endpoints are intentionally NOT
        # guessed. Append only after concrete endpoint/port and principal review.
        docs.append(doc('NetworkPolicy',component,{'podSelector':labels(component)['podSelector'],'policyTypes':['Ingress','Egress'],'ingress':ingress,'egress':egress},'networking.k8s.io/v1'))
    role={'apiVersion':'rbac.authorization.k8s.io/v1','kind':'Role','metadata':{'name':'argocd-project-observer','namespace':tenant_namespace},'rules':[
        {'apiGroups':[''],'resources':['pods','services','events'],'verbs':['get','list','watch']},
        {'apiGroups':['apps'],'resources':['deployments','replicasets'],'verbs':['get','list','watch']},
        {'apiGroups':['argoproj.io'],'resources':['rollouts'],'verbs':['get','list','watch']}]}
    docs += [role,{'apiVersion':'rbac.authorization.k8s.io/v1','kind':'RoleBinding','metadata':{'name':'argocd-project-observer','namespace':tenant_namespace},'subjects':[{'kind':'ServiceAccount','name':'argocd-application-controller','namespace':namespace}],'roleRef':{'apiGroup':'rbac.authorization.k8s.io','kind':'Role','name':'argocd-project-observer'}}]
    return docs


def bound_values(config):
    import yaml
    root=Path(__file__).resolve().parents[1]
    values=yaml.safe_load((root/'deploy/portfolio/argocd-values.REVIEW-ONLY.yaml').read_text())
    sso=config['sso'];tls=config['tls']
    values['configs']['cm']['oidc.config']=yaml.safe_dump({'name':'Approved SSO','issuer':sso['issuer'],'clientID':sso['client_id'],'clientSecret':sso['secret_reference'],'requestedScopes':['openid','profile','email','groups']})
    values['configs']['rbac']['policy.csv']+='\ng, '+sso['observer_group']+', role:portfolio-observer\n'
    # This contract describes required mounts/flags. Applying chart-specific values
    # requires inspection/rendering of the acquired chart; do not guess its schema.
    return {'values':values,'required_native_tls':tls,'required_repo_flags':['--repo-server-ca-cert-path=/app/config/repo-ca/ca.crt'],
            'required_redis':{'port':6380,'tls_only':True,'password_secret_required':True,'verify_peer':True,'mutual_tls':True,'shared_private_key':False,'image':config['images']['redis'],'post_renderer':'deploy/release/valkey-core/argocd-postrender.py','manifest_audit':'deploy/release/valkey-core/manifest_audit.py','pki_lifecycle':'deploy/release/valkey-core/pki.py','revocation':'CA-generation rotation (Valkey has no CRL support)'},
            'status':'BLOCKED_PENDING_ACQUIRED_CHART_RENDER_AND_PROTOCOL_TESTS'}
