#!/usr/bin/env python3
"""Transform an already reviewed platform render into an opt-in mTLS render.

No secret material is generated. Distinct pre-enrolled cert Secrets are mandatory.
Bind applications to loopback, update exact in-pod connectors, Service targets and
existing CNI ports together; never add a broad policy or plaintext fallback.
"""
import copy,json,re,yaml
from pathlib import Path
PORTS={'project-service':8080,'infrastructure-service':8081,'deployment-service':8082,'aiops-service':8090,'finops-service':8091,'frontend':3000}
ENV={'project-service':'PROJECT_SERVICE_URL','infrastructure-service':'INFRASTRUCTURE_SERVICE_URL','deployment-service':'DEPLOYMENT_SERVICE_URL','aiops-service':'AIOPS_SERVICE_URL','finops-service':'FINOPS_SERVICE_URL'}
PEERS={'frontend':set(ENV),'aiops-service':{'deployment-service'},'deployment-service':set(),'project-service':set(),'infrastructure-service':set(),'finops-service':set()}


def integrate(documents,config):
    if set(config) not in ({'image','certificate_secrets','namespace'},{'image','certificate_secrets','namespace','monitoring'}) or config['namespace']!='cloudforge':raise ValueError('Exact platform TLS configuration required')
    if not re.fullmatch(r'ghcr\.io/sufiyannadeem/cloudforge-ai/security-runtime@sha256:[0-9a-f]{64}',config['image']):raise ValueError('Acquired runtime image digest required')
    secrets=config['certificate_secrets']
    if set(secrets)!=set(PORTS) or len(set(secrets.values()))!=len(PORTS) or any(not isinstance(s,str) or not re.fullmatch('[a-z0-9][a-z0-9-]*',s) for s in secrets.values()):raise ValueError('Distinct per-workload certificates required')
    monitor=config.get('monitoring')
    if monitor:
        monitoring_bindings(monitor)
        if monitor['certificate_secret'] in secrets.values():raise ValueError('Monitoring needs its own leaf key')
    docs=copy.deepcopy(documents);seen=set()
    for doc in docs:
        name=doc.get('metadata',{}).get('name')
        if doc['kind']=='Deployment' and name in PORTS:
            seen.add(name);pod=doc['spec']['template']['spec'];app=pod['containers'][0]
            env={e['name']:e for e in app.get('env',[])}
            env['CLOUDFORGE_INTERNAL_TLS']={'name':'CLOUDFORGE_INTERNAL_TLS','value':'required'}
            if name in {'aiops-service','finops-service'}:
                app['command']=['python','-m','uvicorn'];app['args']=['app.main:app','--host','127.0.0.1','--port',str(PORTS[name]),'--limit-concurrency','4' if name=='finops-service' else '16','--timeout-keep-alive','5','--timeout-graceful-shutdown','20']
            targets=[]
            for index,target in enumerate(sorted(PEERS[name])):
                port=18080+index
                env[ENV[target]]={'name':ENV[target],'value':f'http://127.0.0.1:{port}'}
                targets.append({'host':target+'.cloudforge.svc.cluster.local','identity':target+'.cloudforge.svc.cluster.local','local_port':port})
            app['env']=list(env.values())
            for probe in ['readinessProbe','livenessProbe','startupProbe']:
                if probe not in app or name=='frontend':continue
                old=app[probe].get('httpGet')
                if old:
                    # Probe the unchanged native HTTP health path within the pod.
                    path=old['path'];port=PORTS[name]
                    app[probe].pop('httpGet')
                    app[probe]['exec']={'command':['python','-c',f"import urllib.request;urllib.request.urlopen('http://127.0.0.1:{port}{path}',timeout=3).read(1024)"]} if name in {'aiops-service','finops-service'} else {'command':['/usr/local/bin/cloudforge-health',str(port),path]}
            # Go health executable must be acquired/built before this render can run;
            # it is not replaced by a TLS-skipping node probe.
            runtime={'credentials':'/etc/workload/current','backend_port':PORTS[name],
                     'allowed_peers':sorted(p+'.cloudforge.svc.cluster.local' for p,targets_for_peer in PEERS.items() if name in targets_for_peer),
                     'outbound':targets}
            if monitor and name=='deployment-service':runtime['allowed_peers'].append(monitor['client_identity'])
            if name=='aiops-service':
                runtime['allowed_peers'].append('alertmanager.monitoring.svc.cluster.local')
            cmname=name+'-tls-runtime'
            docs.append({'apiVersion':'v1','kind':'ConfigMap','metadata':{'name':cmname,'namespace':'cloudforge'},'data':{'config.json':json.dumps(runtime,sort_keys=True)}})
            pod.setdefault('volumes',[]).extend([{'name':'workload-credentials','secret':{'secretName':secrets[name],'defaultMode':288}},{'name':'workload-runtime','configMap':{'name':cmname}}])
            pod['containers'].append({'name':'workload-tls','image':config['image'],'command':['python','/opt/cloudforge/services/security-runtime/workload_tls.py','--config','/etc/runtime/config.json'],
                'ports':[{'name':'mtls','containerPort':8443}],
                'resources':{'requests':{'cpu':'50m','memory':'64Mi','ephemeral-storage':'16Mi'},'limits':{'cpu':'250m','memory':'128Mi','ephemeral-storage':'64Mi'}},
                'securityContext':{'runAsNonRoot':True,'runAsUser':10001,'runAsGroup':pod.get('securityContext',{}).get('fsGroup',1000),'allowPrivilegeEscalation':False,'readOnlyRootFilesystem':True,'capabilities':{'drop':['ALL']},'seccompProfile':{'type':'RuntimeDefault'}},
                'volumeMounts':[{'name':'workload-credentials','mountPath':'/etc/workload/current','readOnly':True},{'name':'workload-runtime','mountPath':'/etc/runtime','readOnly':True}]})
        if doc['kind']=='Service' and name in PORTS and name!='frontend':
            for port in doc['spec']['ports']:port.update(port=8443,targetPort=8443)
        if doc['kind']=='NetworkPolicy':
            # Only existing application peer edges change transport port; no new peer.
            for direction in ['ingress','egress']:
                for rule in doc['spec'].get(direction,[]):
                    peers=rule.get('from' if direction=='ingress' else 'to',[])
                    app_edge=any(p.get('podSelector',{}).get('matchLabels',{}).get('app') in PORTS for p in peers)
                    if app_edge:
                        for port in rule.get('ports',[]):
                            if port.get('port') in PORTS.values():port['port']=8443
    if monitor:
        bindings=monitoring_bindings(monitor)
        monpeer={'namespaceSelector':{'matchLabels':{'kubernetes.io/metadata.name':monitor['namespace']}},'podSelector':{'matchLabels':{'app':'prometheus'}}}
        for item in docs:
            if item['kind']=='NetworkPolicy' and item['metadata']['name']=='deployment-service-ingress':
                item['spec']['ingress'].append({'from':[monpeer],'ports':[{'protocol':'TCP','port':8443}]})
            if item['kind']=='Deployment' and item.get('metadata',{}).get('name')==monitor['deployment_name'] and item.get('metadata',{}).get('namespace')==monitor['namespace']:
                item['spec']=merge_monitoring_patch(item,bindings['pod_patch'])['spec']
            if item['kind']=='ConfigMap' and item.get('metadata',{}).get('name')=='preview-prometheus' and item.get('metadata',{}).get('namespace')==monitor['namespace']:
                if 'prometheus.yml' in item.get('data',{}):
                    prom=yaml.safe_load(item['data']['prometheus.yml'])
                    prom['scrape_configs']=[c for c in prom.get('scrape_configs',[]) if c.get('job_name')!='deployment-service']+bindings['scrape_configs']
                    item['data']['prometheus.yml']=yaml.safe_dump(prom)
        docs.append({'apiVersion':'networking.k8s.io/v1','kind':'NetworkPolicy','metadata':{'name':'deployment-mtls-scrape','namespace':monitor['namespace']},'spec':{'podSelector':{'matchLabels':{'app':'prometheus'}},'policyTypes':['Egress'],'egress':[{'to':[{'namespaceSelector':{'matchLabels':{'kubernetes.io/metadata.name':'cloudforge'}},'podSelector':{'matchLabels':{'app':'deployment-service'}}}],'ports':[{'protocol':'TCP','port':8443}]}]}})
    if seen!=set(PORTS):raise ValueError('Complete six-workload platform required')
    return docs


def monitoring_bindings(config):
    """Existing deployment metrics only; no new monitoring service or identity issuer."""
    required={'namespace','deployment_name','client_identity','certificate_secret','bearer_token_secret'}
    if set(config)!=required or config['client_identity']!='prometheus.'+config['namespace']+'.svc.cluster.local':
        raise ValueError('Exact monitoring workload identity required')
    for key in required-{'client_identity'}:
        if not isinstance(config[key],str) or not re.fullmatch('[a-z0-9][a-z0-9-]*',config[key]):raise ValueError('Enrolled monitoring reference required')
    path='/etc/cloudforge/workload-scrape-tls'
    return {'scrape_configs':[{'job_name':'deployment-service','metrics_path':'/metrics','scheme':'https','honor_labels':False,
        'static_configs':[{'targets':['deployment-service.cloudforge.svc.cluster.local:8443'],'labels':{'service':'deployment-service','environment':'portfolio'}}],
        'tls_config':{'ca_file':path+'/ca.crt','cert_file':path+'/tls.crt','key_file':path+'/tls.key','server_name':'deployment-service.cloudforge.svc.cluster.local','min_version':'TLS12'},
        'authorization':{'type':'Bearer','credentials_file':'/etc/cloudforge/project-evidence/authorization-token'}}],
        'pod_patch':{'apiVersion':'apps/v1','kind':'Deployment','metadata':{'name':config['deployment_name'],'namespace':config['namespace']},'spec':{'template':{'spec':{
            'volumes':[{'name':'workload-scrape-tls','secret':{'secretName':config['certificate_secret'],'defaultMode':288}},{'name':'project-evidence-token','secret':{'secretName':config['bearer_token_secret'],'defaultMode':288}}],
            'containers':[{'name':'prometheus','volumeMounts':[{'name':'workload-scrape-tls','mountPath':path,'readOnly':True},{'name':'project-evidence-token','mountPath':'/etc/cloudforge/project-evidence','readOnly':True}]}]}}}}}


def merge_monitoring_patch(deployment, patch):
    """Merge monitoring scrape pod patch into full Prometheus Deployment, preserving hardened security contexts."""
    doc = copy.deepcopy(deployment)
    spec = doc.setdefault('spec', {}).setdefault('template', {}).setdefault('spec', {})
    spec.setdefault('volumes', []).extend(copy.deepcopy(patch['spec']['template']['spec']['volumes']))
    container = next(c for c in spec.get('containers', []) if c['name'] == 'prometheus')
    patch_container = next(c for c in patch['spec']['template']['spec']['containers'] if c['name'] == 'prometheus')
    container.setdefault('volumeMounts', []).extend(copy.deepcopy(patch_container['volumeMounts']))
    return doc
