"""Fail-closed audit of the post-rendered Argo CD manifests for the Valkey mTLS design. Returns list of violations."""
import re,yaml
from itertools import chain
CLIENTS={'argocd-server':'argocd-redis-client-server','argocd-repo-server':'argocd-redis-client-repo-server','argocd-application-controller':'argocd-redis-client-application-controller'}
def audit(text):
    v=[];docs=[d for d in yaml.safe_load_all(text) if d]
    if not any(d['kind']=='ConfigMap' and (d['metadata']['name']=='argocd-cm' or d['metadata']['name'].endswith('-argocd-cm')) and d.get('data',{}).get('resource.respectRBAC')=='strict' for d in docs):v.append('strict cache RBAC required')
    if re.search(r'redis-cli(?![a-z])',text):v.append('redis-cli present')
    if re.search(r'redis-insecure-skip-tls-verify',text):v.append('client skip-verify flag')
    if re.search(r'valkey-cli[^\n]*(--insecure|--no-auth-warning)',text) or '--tls --insecure' in text:v.append('insecure probe')
    if any(d['kind']=='ConfigMap' and d['metadata']['name'].endswith('-redis-health-configmap') for d in docs):v.append('health configmap kept')
    reds=[d for d in docs if d['kind']=='Deployment' and d['metadata'].get('labels',{}).get('app.kubernetes.io/component')=='redis']
    if len(reds)!=1:return v+['redis deployment count']
    spec=reds[0]['spec']['template']['spec'];c=spec['containers'][0];a=c['args']
    pairs={a[i]:a[i+1] for i in range(len(a)-1) if a[i].startswith('--')}
    if not re.search(r'@sha256:[0-9a-f]{64}$',c['image']):v.append('image not digest-pinned')
    if 'valkey-core' not in c['image']:v.append('not the valkey image')
    for k,exp in (('--port','0'),('--tls-port','6380'),('--tls-auth-clients','yes'),('--appendonly','no'),('--enable-module-command','no'),('--enable-debug-command','no'),('--tls-protocols','TLSv1.2 TLSv1.3'),('--maxmemory-clients','0')):
        if pairs.get(k)!=exp:v.append(f'{k} != {exp}')
    if len([x for x in a if x=='--tls-auth-clients'])!=1:v.append('tls-auth-clients duplicated')
    if [a[i+1] for i,x in enumerate(a) if x=='--loadmodule']!=['/usr/lib/valkey/modules/tls.so']:v.append('unauthorized or missing module')
    if pairs.get('--requirepass')!='$(REDIS_PASSWORD)':v.append('password auth missing')
    if '--tls-ca-cert-file' not in pairs:v.append('no CA for client verification')
    if c['ports']!=[{'name':'redis','containerPort':6380,'protocol':'TCP'}]:v.append('ports')
    for p in('startupProbe','readinessProbe','livenessProbe'):
        cmd=' '.join(c.get(p,{}).get('exec',{}).get('command',[]))
        if not all(x in cmd for x in('valkey-cli --tls','--cacert','--cert','--key','= PONG')) or 'insecure' in cmd:v.append(p+' not authenticated mTLS exec')
    if not any(e['name']=='REDISCLI_AUTH' and 'secretKeyRef' in e['valueFrom'] for e in c['env']):v.append('probe password not from secret')
    sc=c['securityContext']
    if not(sc.get('readOnlyRootFilesystem') and sc.get('runAsNonRoot') and sc.get('allowPrivilegeEscalation') is False and sc['capabilities']['drop']==['ALL'] and sc['seccompProfile']['type']=='RuntimeDefault' and sc.get('runAsUser')==999):v.append('container securityContext')
    if spec.get('automountServiceAccountToken') is not False:v.append('SA token mounted')
    if spec.get('securityContext',{}).get('fsGroup')!=999:v.append('redis TLS filesystem group')
    if not any(v.get('name')=='redis-probe-tls' and v.get('secret',{}).get('defaultMode')==0o440 for v in spec.get('volumes',[])):v.append('redis probe TLS mode')
    if not c.get('resources',{}).get('limits'):v.append('no limits')
    secrets=[]
    for d in docs:
        if d['kind'] in('Deployment','StatefulSet'):
            n=d['metadata'].get('labels',{}).get('app.kubernetes.io/name')
            if n in CLIENTS:
                s=d['spec']['template']['spec'];cargs=list(chain.from_iterable(x.get('args') or [] for x in s['containers']))
                for f in('--redis-use-tls','--redis-ca-certificate=/app/config/redis-tls/ca.crt','--redis-client-certificate=/app/config/redis-client/tls.crt','--redis-client-key=/app/config/redis-client/tls.key'):
                    if f not in cargs:v.append(f'{n} missing {f}')
                sn=[x['secret']['secretName'] for x in s['volumes'] if x['name']=='redis-client-tls']
                if sn!=[CLIENTS[n]]:v.append(f'{n} client cert secret {sn}')
                secrets+=sn
                if s.get('securityContext',{}).get('fsGroup')!=999:v.append(f'{n} TLS filesystem group')
                if not any(v.get('name')=='redis-client-tls' and v.get('secret',{}).get('defaultMode')==0o440 for v in s.get('volumes',[])):v.append(f'{n} TLS mode')
    if len(set(secrets))!=3:v.append('client certificates not distinct')
    return v
