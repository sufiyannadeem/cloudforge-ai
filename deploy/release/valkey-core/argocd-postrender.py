#!/usr/bin/env python3
"""Mandatory Helm post-renderer: stdin rendered chart -> stdout hardened manifests. Fails closed (exit 1, nothing on stdout)."""
import sys,yaml
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from controller_resources import apply_resources

CA='/app/config/redis-tls/ca.crt';PORT='6380'
CLIENT={'argocd-server':('server','argocd-redis-client-server'),'argocd-repo-server':('repo-server','argocd-redis-client-repo-server'),'argocd-application-controller':('application-controller','argocd-redis-client-application-controller')}
REDIS_ARGS=['--loadmodule','/usr/lib/valkey/modules/tls.so','--port','0','--tls-port',PORT,'--tls-cert-file','/app/config/redis-tls/tls.crt','--tls-key-file','/app/config/redis-tls/tls.key','--tls-ca-cert-file',CA,'--tls-protocols','TLSv1.2 TLSv1.3','--tls-auth-clients','yes','--requirepass','$(REDIS_PASSWORD)','--save','','--appendonly','no','--enable-debug-command','no','--enable-module-command','no','--enable-protected-configs','no','--maxmemory-clients','0']
def fail(m):sys.stderr.write('postrender FAIL: '+m+'\n');sys.exit(1)
def probe():
    cmd=('test "$(/usr/bin/valkey-cli --tls --cacert %s --cert /app/config/redis-probe/tls.crt --key /app/config/redis-probe/tls.key -h 127.0.0.1 -p %s ping)" = PONG'%(CA,PORT))
    return {'exec':{'command':['/bin/sh','-c',cmd]},'timeoutSeconds':5}
def comp(d):return d.get('metadata',{}).get('labels',{}).get('app.kubernetes.io/component')
def main():
    docs=[d for d in yaml.safe_load_all(sys.stdin.read()) if d];out=[];seen=set()
    for d in docs:
        k,n=d['kind'],d['metadata']['name']
        if k=='ConfigMap' and (n=='argocd-cm' or n.endswith('-argocd-cm')):d.setdefault('data',{})['resource.respectRBAC']='strict'
        if k=='ConfigMap' and n.endswith('-redis-health-configmap'):seen.add('hc');continue
        if k in('Deployment','StatefulSet'):
            spec=d['spec']['template']['spec'];c0=spec['containers'][0]
            if comp(d)=='redis':
                seen.add('redis')
                if '--tls-port' not in c0['args']:fail('chart redis TLS not enabled')
                c0['args']=list(REDIS_ARGS)
                c0['env'].append({'name':'REDISCLI_AUTH','valueFrom':c0['env'][0]['valueFrom']})
                for p in('startupProbe','readinessProbe','livenessProbe'):c0[p]=probe()
                c0['startupProbe'].update(periodSeconds=2,failureThreshold=30);c0['readinessProbe'].update(periodSeconds=10,failureThreshold=3);c0['livenessProbe'].update(periodSeconds=15,failureThreshold=5,initialDelaySeconds=30)
                spec['volumes']=[v for v in spec['volumes'] if v['name']!='health']+[{'name':'redis-probe-tls','secret':{'secretName':'argocd-redis-probe-tls','defaultMode':0o440}}]
                c0['volumeMounts']=[m for m in c0['volumeMounts'] if m['name']!='health']+[{'name':'redis-probe-tls','mountPath':'/app/config/redis-probe','readOnly':True}]
                c0['ports']=[{'name':'redis','containerPort':int(PORT),'protocol':'TCP'}]
                c0['securityContext'].update(allowPrivilegeEscalation=False,readOnlyRootFilesystem=True,runAsNonRoot=True,runAsUser=999,runAsGroup=999,capabilities={'drop':['ALL']},seccompProfile={'type':'RuntimeDefault'})
                c0['resources']={'requests':{'cpu':'25m','memory':'128Mi'},'limits':{'cpu':'250m','memory':'256Mi'}}
                spec['automountServiceAccountToken']=False
                spec.setdefault('securityContext',{})['fsGroup']=999
            for key,(short,secret) in CLIENT.items():
                if d['metadata'].get('labels',{}).get('app.kubernetes.io/name')==key:
                    seen.add(short)
                    spec.setdefault('securityContext',{})['fsGroup']=999
                    for c in spec['containers']:
                        a=c.get('args') or []
                        if any('redis-insecure-skip-tls-verify' in x for x in a):fail('insecure skip verify in '+n)
                        if '--redis-use-tls' not in a or '--redis-ca-certificate='+CA not in a:fail('client TLS/CA flags missing in '+n)
                        c['args']=a+['--redis-client-certificate=/app/config/redis-client/tls.crt','--redis-client-key=/app/config/redis-client/tls.key']
                        c.setdefault('volumeMounts',[]).append({'name':'redis-client-tls','mountPath':'/app/config/redis-client','readOnly':True})
                        break
                    spec.setdefault('volumes',[]).append({'name':'redis-client-tls','secret':{'secretName':secret,'defaultMode':0o440}})
        out.append(apply_resources(d))
    if not {'hc','redis','server','repo-server','application-controller'}<=seen:fail('expected components missing: '+str(seen))
    sys.stdout.write(yaml.safe_dump_all(out,sort_keys=True))
main()
