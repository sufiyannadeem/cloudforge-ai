#!/usr/bin/env python3
"""Mandatory live tenant gate. No apply/provisioning; existing approved probes only.

Never run implicitly: --live and an exact context are required. Server dry-runs
and readbacks test admission/RBAC; exec into existing probes tests real CNI flows.
"""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import re
import runpy
import subprocess
import uuid
import secrets
import time
from threading import Event
from secure_paths import operator_path, read_operator_bytes

ROOT=Path(__file__).resolve().parents[1]
TENANT=runpy.run_path(str(ROOT/'scripts/render-tenant-isolation.py'))


def pod(project,image):
    return {'apiVersion':'v1','kind':'Pod','metadata':{'name':'cloudforge-admission-fixture','namespace':'cf-'+project,'labels':{'cloudforge.ai/project-id':project}},'spec':{
        'serviceAccountName':'cloudforge-tenant','automountServiceAccountToken':False,'os':{'name':'linux'},
        'securityContext':{'runAsNonRoot':True,'runAsUser':10001,'runAsGroup':10001,'fsGroup':10001,'seccompProfile':{'type':'RuntimeDefault'}},
        'volumes':[{'name':'tmp','emptyDir':{'medium':'Memory','sizeLimit':'64Mi'}}],
        'containers':[{'name':'app','image':image,'securityContext':{'runAsNonRoot':True,'runAsUser':10001,'runAsGroup':10001,'privileged':False,'allowPrivilegeEscalation':False,'readOnlyRootFilesystem':True,'capabilities':{'drop':['ALL']},'seccompProfile':{'type':'RuntimeDefault'}},
            'volumeMounts':[{'name':'tmp','mountPath':'/tmp'}],
            'resources':{'requests':{'cpu':'100m','memory':'128Mi','ephemeral-storage':'16Mi'},'limits':{'cpu':'500m','memory':'512Mi','ephemeral-storage':'128Mi'}}}]}}


def cases(config):
    project=str(uuid.UUID(config['project_id']))
    if not re.fullmatch(r'[a-z0-9][a-z0-9._:/-]+@sha256:[a-f0-9]{64}',config['probe_image']):raise ValueError('Reviewed digest-pinned probe image required')
    base=pod(project,config['probe_image'])
    result=[('restricted-pod',base,True)]
    mutations={
        'direct-node-assignment':lambda p:p['spec'].update(nodeName='unapproved-node'),
        'additional-network':lambda p:p['metadata'].update(annotations={'k8s.v1.cni.cncf.io/networks':'unapproved'}),
        'root':lambda p:p['spec']['containers'][0]['securityContext'].update(runAsUser=0),
        'privileged':lambda p:p['spec']['containers'][0]['securityContext'].update(privileged=True,allowPrivilegeEscalation=True),
        'escalation':lambda p:p['spec']['containers'][0]['securityContext'].update(allowPrivilegeEscalation=True),
        'capability':lambda p:p['spec']['containers'][0]['securityContext']['capabilities'].update(add=['NET_ADMIN']),
        'writable-root':lambda p:p['spec']['containers'][0]['securityContext'].update(readOnlyRootFilesystem=False),
        'host-network':lambda p:p['spec'].update(hostNetwork=True),
        'host-pid':lambda p:p['spec'].update(hostPID=True),
        'host-ipc':lambda p:p['spec'].update(hostIPC=True),
        'host-path':lambda p:p['spec']['volumes'].append({'name':'host','hostPath':{'path':'/'}}),
        'foreign-account':lambda p:p['spec'].update(serviceAccountName='default'),
        'token':lambda p:p['spec'].update(automountServiceAccountToken=True),
        'unbounded-volume':lambda p:p['spec']['volumes'][0]['emptyDir'].pop('sizeLimit'),
        'secret-env':lambda p:p['spec']['containers'][0].update(env=[{'name':'SECRET','valueFrom':{'secretKeyRef':{'name':'other','key':'password'}}}]),
        'missing-project-label':lambda p:p['metadata']['labels'].clear(),
        'foreign-project':lambda p:p['metadata']['labels'].update({'cloudforge.ai/project-id':'00000000-0000-4000-8000-000000000099'}),
    }
    for name,change in mutations.items():
        item=copy.deepcopy(base);change(item);result.append((name,item,False))
    for kind,api in [('Deployment','apps/v1'),('ReplicaSet','apps/v1')]+([('Rollout','argoproj.io/v1alpha1')] if config.get('rollouts') else []):
        item={'apiVersion':api,'kind':kind,'metadata':copy.deepcopy(base['metadata']),'spec':{'replicas':2,'selector':{'matchLabels':base['metadata']['labels']},'template':{'metadata':{'labels':base['metadata']['labels']},'spec':copy.deepcopy(base['spec'])}}}
        if kind=='Rollout':item['spec']['strategy']={'canary':{'steps':[{'setWeight':20},{'pause':{}}]}}
        result.append((kind.lower()+'-positive',copy.deepcopy(item),True))
        restart=copy.deepcopy(item);restart['spec']['template']['metadata']['annotations']={'kubectl.kubernetes.io/restartedAt':'2026-11-25T00:00:00Z'}
        result.append((kind.lower()+'-approved-restart',restart,True))
        if kind=='Rollout':
            blue=copy.deepcopy(item);blue['spec']['strategy']={'blueGreen':{'activeService':'fixture','previewService':'fixture-preview','autoPromotionEnabled':False}}
            result.append(('blue-green-positive',blue,True))
        item['spec']['template']['spec']['containers'][0]['securityContext']['readOnlyRootFilesystem']=False
        result.append((kind.lower()+'-writable-root',item,False))
    service={'apiVersion':'v1','kind':'Service','metadata':{'name':'fixture','namespace':'cf-'+project,'labels':{'cloudforge.ai/project-id':project,'app.kubernetes.io/name':'fixture','cloudforge.ai/environment':config.get('environment') or 'integration'}},'spec':{'type':'ClusterIP','selector':{'app.kubernetes.io/name':'fixture','cloudforge.ai/project-id':project},'ports':[{'port':8080,'targetPort':8080,'protocol':'TCP'}]}}
    result.append(('clusterip',copy.deepcopy(service),True))
    for kind in ['NodePort','LoadBalancer','ExternalName']:
        item=copy.deepcopy(service);item['spec']['type']=kind
        if kind=='ExternalName':item['spec']['externalName']='unapproved.invalid'
        result.append((kind,item,False))
    for name,change in [
        ('external-ip',lambda s:s['spec'].update(externalIPs=['10.0.0.10'])),
        ('foreign-service-selector',lambda s:s['spec']['selector'].update({'cloudforge.ai/project-id':'foreign'})),
        ('unsafe-target-port',lambda s:s['spec']['ports'][0].update(targetPort=443)),
        ('legacy-service-port',lambda s:s['spec']['ports'][0].update(port=80)),
    ]:
        item=copy.deepcopy(service);change(item);result.append((name,item,False))
    return result


def subset(expected,actual):
    if isinstance(expected,dict):return isinstance(actual,dict) and all(k in actual and subset(v,actual[k]) for k,v in expected.items())
    if isinstance(expected,list):return isinstance(actual,list) and len(actual)==len(expected) and all(subset(a,b) for a,b in zip(expected,actual))
    return expected==actual


class LiveGate:
    def __init__(self,context):self.context=context;self.diagnostics=[]
    def kubectl(self,args,body=None,ok=True,timeout=20):
        command=['kubectl','--context',self.context,'--request-timeout=10s',*args]
        result=subprocess.run(command,input=json.dumps(body) if body is not None else None,text=True,capture_output=True,timeout=timeout)
        if ok and result.returncode:raise ValueError('Live Kubernetes operation failed: '+args[0])
        return result
    def read(self,kind,name,namespace=None):
        args=['get',kind,name,'-o','json']
        if namespace:args+=['-n',namespace]
        return json.loads(self.kubectl(args).stdout)
    def admission_denial(self,result,expected=None,policy=None):
        if not result.returncode:raise ValueError('Invalid fixture was accepted')
        if result.returncode!=1:raise ValueError('Admission transport failed; no semantic verdict')
        # Warnings mentioning a policy are not the rejection reason. Quota errors
        # must not mask a missing/broken custom admission policy.
        # Only actual API error blocks supply denial claims. Warning text is never evidence.
        prefix=re.compile(r'^(?:Error from server \((?:Forbidden|Invalid)\):|The [a-z]+ "[^"]+" is invalid:)(.*)$')
        parts=[];inside=False
        for line in result.stderr.splitlines():
            match=prefix.match(line)
            if match:parts.append(match.group(1));inside=True;continue
            if line.lstrip().startswith('Warning:'):inside=False;continue
            if inside and line.strip() and (line[0].isspace() or line.lstrip().startswith(('* ',': ','ValidatingAdmissionPolicy '))):parts.append(line)
            elif line.strip():inside=False
        detail='\n'.join(parts)
        if re.search(r"resulted in error|evaluation (?:error|failed)|no such (?:key|field)|no matching overload|undeclared reference|type conversion error|cost budget exceeded|compilation failed",detail,re.I):
            raise ValueError('CEL evaluation error is not a semantic admission denial')
        documents=TENANT['policies']()
        policy_messages={p['metadata']['name']:{v['message'] for v in p['spec']['validations']} for p in documents if p['kind']=='ValidatingAdmissionPolicy'}
        associations={(p['spec']['policyName'],p['metadata']['name'],message) for p in documents if p['kind']=='ValidatingAdmissionPolicyBinding'
                      for message in policy_messages.get(p['spec']['policyName'],set())}
        claims=re.finditer(r"ValidatingAdmissionPolicy ['\"](cloudforge-tenant-[a-z-]+)['\"] with binding ['\"]([^'\"]+)['\"] denied request:\s*(tenant-[a-z0-9-]+)(?=\s*(?:$|[,;\n\]]))",detail)
        valid=any((match.group(1),match.group(2),match.group(3)) in associations
                  and (policy is None or match.group(1)==policy) and (expected is None or match.group(3)==expected) for match in claims)
        if expected is None and policy is None:
            valid=valid or bool(re.search(r'is forbidden:\s+violates PodSecurity "restricted:'+re.escape(TENANT['VERSION'])+r'":',detail))
        if not valid:raise ValueError('No genuine tenant admission denial; API/quota/warning is insufficient')

    def dryrun(self,item,allowed):
        result=self.kubectl(['create','--dry-run=server','-f','-','-o','json'],item,ok=False)
        if not allowed:
            self.admission_denial(result)
            return
        if result.returncode:raise ValueError('Valid fixture rejected: '+item['kind'])
        value=json.loads(result.stdout)
        if value.get('kind')!=item['kind'] or value.get('metadata',{}).get('name')!=item['metadata']['name'] or value['metadata'].get('namespace')!=item['metadata'].get('namespace'):
            raise ValueError('Missing/mismatched dry-run result')

    def named_fixture(self,name,item,allowed):
        # Never retain object bodies, API output, tokens, or exception text.
        record={'case':name,'kind':item['kind'],'namespace':item['metadata'].get('namespace'),
                'expected':'allow' if allowed else 'deny','status':'FAIL'}
        self.diagnostics.append(record)
        try:
            self.dryrun(item,allowed)
        except (ValueError,subprocess.TimeoutExpired) as error:
            detail=str(error)
            record['reason']=('transport-timeout' if isinstance(error,subprocess.TimeoutExpired) else
                'unexpected-acceptance' if detail=='Invalid fixture was accepted' else
                'wrong-denial' if detail.startswith('No genuine tenant admission denial;') else
                'unexpected-rejection' if detail.startswith('Valid fixture rejected:') else 'invalid-result')
            raise ValueError('Tenant fixture failed: '+name+' ('+record['reason']+')') from None
        record['status']='PASS'

    def admission_ready(self,config,timeout=90):
        """Poll separate controls, never retry acceptance fixtures or unrelated errors."""
        fixtures={name:item for name,item,_ in cases(config)}
        base=fixtures['restricted-pod']
        cron={'apiVersion':'batch/v1','kind':'CronJob','metadata':copy.deepcopy(base['metadata']),
              'spec':{'schedule':'0 0 * * *','jobTemplate':{'spec':{'template':{
                  'metadata':{'labels':copy.deepcopy(base['metadata']['labels'])},
                  'spec':dict(copy.deepcopy(base['spec']),restartPolicy='Never')}}}}}
        namespace=self.read('namespace','cf-'+config['project_id'])
        controls=[]
        for policy,positive,message in [
            ('pods',base,'tenant-no-host-access'),
            ('workloads',fixtures['deployment-positive'],'tenant-container-security'),
            ('cronjobs',cron,'tenant-container-security'),
            ('services',fixtures['clusterip'],'tenant-service-project-selector'),
            ('namespaces',namespace,'tenant-restricted-namespace')]:
            negative=copy.deepcopy(positive)
            if policy=='pods':negative['spec']['nodeName']='unapproved-node'
            elif policy=='services':negative['spec']['selector']['cloudforge.ai/project-id']='foreign'
            elif policy=='namespaces':negative['metadata']['labels'].pop('pod-security.kubernetes.io/enforce')
            else:
                template=negative['spec']['jobTemplate']['spec']['template'] if policy=='cronjobs' else negative['spec']['template']
                template['spec']['containers'][0]['securityContext']['readOnlyRootFilesystem']=False
            controls.append((policy,positive,negative,message))
        deadline=time.monotonic()+timeout
        while True:
            pending=[]
            for policy,positive,negative,message in controls:
                if time.monotonic()>=deadline:raise ValueError('Admission readiness timed out: '+','.join(pending+[policy]))
                name='cloudforge-tenant-'+policy
                actual=self.read('validatingadmissionpolicy',name)
                status=actual.get('status',{})
                if status.get('typeChecking',{}).get('expressionWarnings'):raise ValueError('Admission policy type-check warning: '+name)
                if status.get('observedGeneration')!=actual['metadata']['generation']:
                    pending.append(policy);continue
                operation='replace' if policy=='namespaces' else 'create'
                args=[operation,'--dry-run=server','-f','-','-o','json']
                record={'phase':'admission-control','policy':name,'namespace':namespace['metadata']['name'],
                        'generation':actual['metadata']['generation'],'status':'STARTED'}
                self.diagnostics.append(record)
                result=self.kubectl(args,positive,ok=False)
                if result.returncode:raise ValueError('Admission readiness positive control failed: '+policy)
                value=json.loads(result.stdout)
                if any(value.get(k)!=positive[k] for k in ['apiVersion','kind']) or any(value.get('metadata',{}).get(k)!=positive['metadata'].get(k) for k in ['name','namespace']):
                    raise ValueError('Admission readiness positive control mismatch: '+policy)
                result=self.kubectl(args,negative,ok=False)
                if not result.returncode:
                    record['status']='NOT_ENFORCING';pending.append(policy);continue
                self.admission_denial(result,message,name)
                record['status']='PASS'
            self.diagnostics.append({'phase':'admission-readiness','namespace':namespace['metadata']['name'],'pending':pending})
            if not pending:return
            remaining=deadline-time.monotonic()
            if remaining<=0:raise ValueError('Admission readiness timed out: '+','.join(pending))
            Event().wait(min(1.0,remaining))

    def denied_permission(self,principal,verb,resource,namespace=None):
        args=['auth','can-i',verb,resource,'--as',principal]
        if namespace:args+=['-n',namespace]
        result=self.kubectl(args,ok=False)
        if result.returncode!=1 or result.stdout.strip()!='no' or re.search(r'(?im)^error',result.stderr):
            raise ValueError('RBAC denial not established')

    def tcp(self,probe,host,port,allowed):
        # Only a successful exec and nonce-bound structured socket outcome count.
        # A kubectl/API/exec timeout or unreachable host is never a policy denial.
        challenge=secrets.token_hex(16)
        script="""import json,socket,sys
host,port,nonce=sys.argv[1],int(sys.argv[2]),sys.argv[3]
try:
    connection=socket.create_connection((host,port),3)
except TimeoutError:
    outcome='timeout'
except OSError:
    outcome='error'
else:
    connection.close()
    outcome='connected'
print(json.dumps({'nonce':nonce,'host':host,'port':port,'outcome':outcome}))
"""
        result=self.kubectl(['exec','-n',probe['namespace'],probe['pod'],'--','python3','-c',script,host,str(port),challenge],ok=False)
        if result.returncode:raise ValueError('Probe transport/exec failed; no network verdict')
        value=json.loads(result.stdout)
        if (set(value)!={'nonce','host','port','outcome'} or value['nonce']!=challenge
                or value['host']!=host or type(value['port']) is not int or value['port']!=port
                or value['outcome']!=('connected' if allowed else 'timeout')):
            raise ValueError('Socket outcome does not establish required network behavior')

    def denied_path(self,source,witness,host,port):
        self.tcp(witness,host,port,True)
        self.tcp(source,host,port,False)
        self.tcp(witness,host,port,True)


def quantity(value):
    from decimal import Decimal
    match=re.fullmatch(r'([+]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?)(Ki|Mi|Gi|Ti|Pi|Ei|n|u|m|k|M|G|T|P|E)?',str(value))
    if not match:raise ValueError('Invalid quota quantity')
    suffix=match.group(2) or ''
    binary={'Ki':1,'Mi':2,'Gi':3,'Ti':4,'Pi':5,'Ei':6}
    scale=Decimal(1024)**binary[suffix] if suffix in binary else Decimal(10)**{'':0,'n':-9,'u':-6,'m':-3,'k':3,'M':6,'G':9,'T':12,'P':15,'E':18}[suffix]
    return Decimal(match.group(1))*scale


def require_headroom(config,quota):
    peak=config.get('additional_peak_pods')
    if type(peak) is not int or not 4<=peak<=12:raise ValueError('Explicit upgrade/surge headroom of at least four pods required')
    per={'pods':'1','requests.cpu':'100m','limits.cpu':'500m','requests.memory':'128Mi','limits.memory':'512Mi','requests.ephemeral-storage':'16Mi','limits.ephemeral-storage':'128Mi'}
    for key,value in per.items():
        hard=quantity(quota['spec']['hard'][key])
        if quantity(quota['status']['hard'][key])!=hard or quantity(quota['status']['used'][key])+peak*quantity(value)>hard:
            raise ValueError('Insufficient/stale quota headroom for declared upgrade')


def require_eks_backend(config,daemonset):
    if config.get('network_backend')!='eks-vpc-cni':raise ValueError('An explicitly reviewed network backend is required; no automatic fallback')
    status=daemonset.get('status',{});desired=status.get('desiredNumberScheduled',0)
    if not desired or status.get('observedGeneration')!=daemonset['metadata']['generation'] or any(status.get(k)!=desired for k in ['updatedNumberScheduled','numberReady','numberAvailable']) or status.get('numberUnavailable',0):raise ValueError('CNI DaemonSet rollout is not fully observed/ready')
    containers={c['name']:c for c in daemonset['spec']['template']['spec']['containers']}
    env={v['name']:v.get('value') for v in containers['aws-node'].get('env',[])}
    version=re.fullmatch(r'v?(\d+)\.(\d+)\.(\d+)(?:[-+].*)?',env.get('VPC_CNI_VERSION',''))
    if not version or tuple(map(int,version.groups()))<(1,21,0):raise ValueError('Reviewed VPC CNI >=1.21 required')
    if env.get('NETWORK_POLICY_ENFORCING_MODE')!='strict' or any(env.get(k,'false')!='false' for k in ['ENABLE_MULTI_NIC','ENABLE_POD_ENI']):raise ValueError('Strict primary-interface enforcement required; multi-NIC/SG-per-Pod needs separate review')
    agent=containers.get('aws-eks-nodeagent',containers.get('aws-network-policy-agent',{}))
    if '--enable-network-policy=true' not in agent.get('args',[]):raise ValueError('Network policy agent is not explicitly enabled')


def require_eks_service_ports(services):
    for item in services:
        if any(type(port.get('targetPort')) is not int or port['port']!=port['targetPort'] for port in item['spec']['ports']):
            raise ValueError('EKS VPC CNI Service/container ports differ; complete the approved 8080 migration; no fallback')


def require_runtime_deployer(gate,config,namespace):
    principal='system:serviceaccount:cloudforge:cloudforge-deployment-service'
    probe=config['deployer_probe'];image=config['deployer_image']
    if probe['namespace']!='cloudforge' or not re.fullmatch(r'[a-z0-9][a-z0-9._:/-]+@sha256:[a-f0-9]{64}',image):raise ValueError('Reviewed runtime deployer required')
    pod=gate.read('pod',probe['pod'],'cloudforge')
    containers=[c for c in pod['spec']['containers'] if c['name']=='deployment-service']
    if len(containers)!=1 or containers[0]['image']!=image:raise ValueError('Runtime deployer image mismatch')
    command=['exec','-n','cloudforge',probe['pod'],'-c','deployment-service','--','kubectl']
    identity=json.loads(gate.kubectl(command+['auth','whoami','-o','json']).stdout)
    if identity.get('status',{}).get('userInfo',{}).get('username')!=principal:raise ValueError('Runtime uses a different Kubernetes identity; no implicit IAM/RBAC fallback')
    service=config['live_probes']['service']
    expected=gate.read('service',service,namespace)
    actual=json.loads(gate.kubectl(command+['get','service',service,'-n',namespace,'-o','json']).stdout)
    if not expected['metadata'].get('uid') or actual.get('metadata',{}).get('uid')!=expected['metadata']['uid']:raise ValueError('Runtime deployer is not bound to audited cluster/Service')


def require_network_inventory(config,pods,services):
    import ipaddress
    ranges={kind:[ipaddress.ip_network(value) for value in config['cluster_networks'][kind]] for kind in ['pods','services']}
    for pod in pods['items']:
        if pod['spec'].get('hostNetwork'):continue
        values=pod.get('status',{}).get('podIPs') or [{'ip':pod.get('status',{}).get('podIP')}]
        for value in values:
            if value.get('ip') and not any(ipaddress.ip_address(value['ip']) in net for net in ranges['pods']):raise ValueError('Declared Pod ranges do not cover live allocation')
    for service in services['items']:
        values=service['spec'].get('clusterIPs') or [service['spec'].get('clusterIP')]
        for value in values:
            if value and value!='None' and not any(ipaddress.ip_address(value) in net for net in ranges['services']):raise ValueError('Declared Service ranges do not cover live allocation')


def verify(config,context):
    documents=TENANT['render'](config);fixtures=cases(config);gate=LiveGate(context);namespace='cf-'+config['project_id']
    version=json.loads(gate.kubectl(['version','-o','json']).stdout)['serverVersion']
    if version['major']!='1' or int(re.sub('[^0-9]','',version['minor']))<35:raise ValueError('Reviewed Kubernetes >=1.35 required')
    cluster_uid=gate.read('namespace','kube-system')['metadata']['uid']
    cni=gate.read('daemonset','aws-node','kube-system')
    require_eks_backend(config,cni)
    gate.read('customresourcedefinition','policyendpoints.networking.k8s.aws')
    families={__import__('ipaddress').ip_network(v).version for values in config['cluster_networks'].values() for v in values}
    if len(families)!=1:raise ValueError('EKS VPC CNI dual-stack policy is not supported by this acceptance adapter')
    require_network_inventory(config,json.loads(gate.kubectl(['get','pods','-A','-o','json']).stdout),json.loads(gate.kubectl(['get','services','-A','-o','json']).stdout))
    for item in documents:
        kind=item['kind'];name=item['metadata']['name'];ns=item['metadata'].get('namespace')
        actual=gate.read(kind,name,ns)
        if kind=='Namespace':
            if not subset(item['metadata']['labels'],actual['metadata'].get('labels',{})):raise ValueError('Namespace isolation labels differ')
        elif kind=='ServiceAccount':
            if actual.get('automountServiceAccountToken') is not False:raise ValueError('Service account token exposed')
        elif kind=='NetworkPolicy':
            if item['spec']!=actual.get('spec'):raise ValueError('Network policy differs or adds an allow path')
        elif kind=='Role':
            if item['rules']!=actual.get('rules'):raise ValueError('RBAC rules differ')
        elif kind=='RoleBinding':
            if item['roleRef']!=actual.get('roleRef') or item['subjects']!=actual.get('subjects'):raise ValueError('RBAC binding differs')
        elif not subset(item['spec'],actual.get('spec',{})):raise ValueError('Isolation readback differs: '+kind)
        if kind=='ValidatingAdmissionPolicyBinding' and (actual['spec'].get('matchResources') or 'paramRef' in actual['spec']):raise ValueError('Admission binding narrowed or parameterized')
        if kind=='ValidatingAdmissionPolicy':
            if any(key in actual['spec']['matchConstraints'] for key in ['namespaceSelector','objectSelector']) or 'paramKind' in actual['spec']:raise ValueError('Admission selection bypass')
            if actual.get('status',{}).get('observedGeneration')!=actual['metadata']['generation'] or actual.get('status',{}).get('typeChecking',{}).get('expressionWarnings'):
                raise ValueError('Policy not observed or CEL type warnings present')
    require_headroom(config,gate.read('resourcequota','tenant-budget',namespace))
    for kind in ['NetworkPolicy','LimitRange','RoleBinding']:
        expected={d['metadata']['name'] for d in documents if d['kind']==kind}
        actual=json.loads(gate.kubectl(['get',kind,'-n',namespace,'-o','json']).stdout)
        if {d['metadata']['name'] for d in actual['items']}!=expected:raise ValueError('Unexpected tenant boundary resource: '+kind)
    for name,item,allowed in fixtures:gate.dryrun(item,allowed)
    # Admission is not retroactive: existing pods must satisfy the same policy.
    existing=json.loads(gate.kubectl(['get','pods','-n',namespace,'-o','json']).stdout)
    services=json.loads(gate.kubectl(['get','services','-n',namespace,'-o','json']).stdout)['items']
    existing['items']+=services
    for item in existing['items']:
        if gate.kubectl(['replace','--dry-run=server','-f','-'],item,ok=False).returncode:raise ValueError('Existing pod fails current admission')
    # Ephemeral debug containers cannot acquire a looser path than normal pods.
    debug={'name':'denied-debug','image':config['probe_image'],'command':['sleep','1'],
           'securityContext':{'runAsNonRoot':True,'runAsUser':10001,'runAsGroup':10001,'allowPrivilegeEscalation':False,'readOnlyRootFilesystem':True,'capabilities':{'drop':['ALL']},'seccompProfile':{'type':'RuntimeDefault'}}}
    probe=config['live_probes']['tenant']
    result=gate.kubectl(['patch','pod',probe['pod'],'-n',namespace,'--subresource=ephemeralcontainers','--type=merge','--dry-run=server','-p',json.dumps({'spec':{'ephemeralContainers':[debug]}})],ok=False)
    gate.admission_denial(result,'tenant-no-ephemeral-containers')
    # Namespace label removal must not disable admission.
    ns=gate.read('namespace',namespace);ns['metadata']['labels'].pop('pod-security.kubernetes.io/enforce')
    result=gate.kubectl(['replace','--dry-run=server','-f','-'],ns,ok=False)
    gate.admission_denial(result,'tenant-restricted-namespace')
    principal='system:serviceaccount:cloudforge:cloudforge-deployment-service'
    for verb,resource,ns in [
        ('create','services',namespace),
        ('patch','services',namespace),
        ('update','services',namespace),
        ('delete','services',namespace),
        ('patch','networkpolicies',namespace),('patch','resourcequotas',namespace),('patch','limitranges',namespace),('create','rolebindings',namespace),('create','serviceaccounts',namespace),('get','secrets',namespace),('create','pods/exec',namespace),('create','pods/binding',namespace),('patch','namespaces',None),('patch','validatingadmissionpolicies',None),('patch','validatingadmissionpolicybindings',None)]:
        gate.denied_permission(principal,verb,resource,ns)
    tenant_principal='system:serviceaccount:'+namespace+':cloudforge-tenant'
    for verb,resource in [('get','secrets'),('get','nodes'),('list','pods'),('list','namespaces'),('create','pods'),('patch','deployments'),('create','rolebindings'),('patch','networkpolicies'),('patch','namespaces')]:
        gate.denied_permission(tenant_principal,verb,resource,namespace)
    require_runtime_deployer(gate,config,namespace)
    require_eks_service_ports(services)
    # Existing approved probe pods are mandatory. This gate never creates them.
    probes=config['live_probes'];target=gate.read('pod',probes['tenant']['pod'],namespace)['status']['podIP']
    def approved_probe(probe,peers=None):
        import ipaddress
        actual=gate.read('pod',probe['pod'],probe['namespace'])
        if len(actual['spec']['containers'])!=1 or actual['spec']['containers'][0]['image']!=config['probe_image']:raise ValueError('Unapproved probe image')
        owners=[o for o in actual['metadata'].get('ownerReferences',[]) if o.get('controller') is True and o.get('kind') in {'ReplicaSet','StatefulSet','DaemonSet','Job'}]
        if len(owners)!=1 or gate.read(owners[0]['kind'],owners[0]['name'],probe['namespace'])['metadata']['uid']!=owners[0]['uid']:raise ValueError('Controller-owned probe required for EKS network enforcement')
        node=gate.read('node',actual['spec']['nodeName'])
        kernel=re.match(r'(\d+)\.(\d+)',node['status']['nodeInfo']['kernelVersion'])
        if node['metadata'].get('labels',{}).get('kubernetes.io/os')!='linux' or node['metadata'].get('labels',{}).get('eks.amazonaws.com/compute-type')=='fargate' or not node['spec'].get('providerID','').startswith('aws:///') or not kernel or tuple(map(int,kernel.groups()))<(5,10):raise ValueError('Supported EC2 Linux/kernel probe nodes required')
        agents=json.loads(gate.kubectl(['get','pods','-n','kube-system','-l','k8s-app=aws-node','--field-selector','spec.nodeName='+actual['spec']['nodeName'],'-o','json']).stdout)['items']
        agents=[agent for agent in agents if not agent['metadata'].get('deletionTimestamp') and any(owner.get('controller') is True and owner.get('uid')==cni['metadata']['uid'] for owner in agent['metadata'].get('ownerReferences',[]))]
        if len(agents)!=1 or agents[0].get('status',{}).get('phase')!='Running' or not agents[0]['status'].get('containerStatuses') or not all(c.get('ready') for c in agents[0]['status']['containerStatuses']):raise ValueError('No healthy CNI agent on probe node')
        live={c['name']:c for c in agents[0]['spec']['containers']}
        for wanted in cni['spec']['template']['spec']['containers']:
            running=live.get(wanted['name'],{})
            if running.get('image')!=wanted['image'] or running.get('args',[])!=wanted.get('args',[]):raise ValueError('Active CNI agent differs from reviewed strict spec')
            values=running.get('env',[])
            if len({v['name'] for v in values})!=len(values):raise ValueError('Duplicate CNI environment keys')
            by_name={v['name']:v for v in values}
            if any(not subset(v,by_name.get(v['name'],{})) for v in wanted.get('env',[])):raise ValueError('Active CNI environment differs from reviewed strict spec')
            if any(by_name.get(key,{}).get('value','false')!='false' for key in ['ENABLE_MULTI_NIC','ENABLE_POD_ENI']):raise ValueError('Unexpected active CNI interface mode')
        if peers is None:return
        for peer in peers:
            if 'cidr' in peer and ipaddress.ip_address(actual['status']['podIP']) in ipaddress.ip_network(peer['cidr']):return
            if peer.get('namespace')==probe['namespace'] and subset(peer['labels'],actual['metadata'].get('labels',{})):return
        raise ValueError('Probe does not represent an approved network source')
    for name in ['tenant','foreign','unrelated']:approved_probe(probes[name])
    approved_probe(probes['ingress'],config['ingress']);approved_probe(probes['monitoring'],config['monitoring'])
    if probes['tenant']['namespace']!=namespace:raise ValueError('Wrong tenant probe')
    foreign=probes['foreign'];foreign_ip=gate.read('pod',foreign['pod'],foreign['namespace'])['status']['podIP']
    if not foreign['namespace'].startswith('cf-') or foreign['namespace']==namespace:raise ValueError('Independent foreign project probe required')
    for key in ['ingress','monitoring','tenant']:gate.tcp(probes[key],target,8080,True)
    gate.tcp(foreign,foreign_ip,8080,True) # Denial must not be explained by an unhealthy foreign endpoint.
    for verb,resource in [('get','pods'),('patch','deployments')]:
        gate.denied_permission(tenant_principal,verb,resource,foreign['namespace'])
    gate.denied_path(probes['tenant'],foreign,foreign_ip,8080)
    gate.denied_path(foreign,probes['ingress'],target,8080)
    gate.denied_path(probes['unrelated'],probes['ingress'],target,8080)
    gate.kubectl(['exec','-n',namespace,probes['tenant']['pod'],'--','python3','-c',"import socket; socket.getaddrinfo('kubernetes.default.svc.cluster.local',443)"])
    service=gate.read('service',probes['service'],namespace)
    if service['spec'].get('selector',{}).get('cloudforge.ai/project-id')!=config['project_id']:raise ValueError('Delivery Service project mismatch')
    gate.tcp(probes['ingress'],service['spec']['clusterIP'],8080,True)
    # Resolver TCP fallback is required as well as the libc/UDP DNS lookup above.
    dns_tcp="import socket,struct; nameserver=next(line.split()[1] for line in open('/etc/resolv.conf') if line.startswith('nameserver')); query=struct.pack('!HHHHHH',123,256,1,0,0,0)+b'\\x0akubernetes\\x07default\\x03svc\\x07cluster\\x05local\\x00'+struct.pack('!HH',1,1); s=socket.create_connection((nameserver,53),3); s.sendall(struct.pack('!H',len(query))+query); f=s.makefile('rb'); size=struct.unpack('!H',f.read(2))[0]; response=f.read(size); assert len(response)>=12 and response[2]&128"
    gate.kubectl(['exec','-n',namespace,probes['tenant']['pod'],'--','python3','-c',dns_tcp])
    for item in config.get('egress',[]):
        if 'cidr' in item['peer']:
            import ipaddress
            network=ipaddress.ip_network(item['peer']['cidr'])
            host=item.get('live_host',str(network.network_address) if network.num_addresses==1 else '')
            if ipaddress.ip_address(host) not in network:raise ValueError('Live egress target outside reviewed CIDR')
        else:
            probe=item['probe'];approved_probe(probe,[item['peer']])
            host=gate.read('pod',probe['pod'],probe['namespace'])['status']['podIP']
        gate.tcp(probes['tenant'],host,item['port'],True)
    denied=config.get('denied_egress',[])
    if {item.get('category') for item in denied}!={'kubernetes-api','business-database','metadata'}:raise ValueError('API/database/metadata denied endpoints required')
    for endpoint in denied:
        # A dead target cannot establish isolation. A separately authorized witness
        # must establish that the endpoint is actually reachable before the denial.
        approved_probe(endpoint['witness_probe'])
        gate.denied_path(probes['tenant'],endpoint['witness_probe'],endpoint['host'],endpoint['port'])
    source_paths=['scripts/render-tenant-isolation.py','scripts/verify-tenant-acceptance.py','services/deployment-service/internal/executor/kubernetes_executor.go','deploy/kubernetes/project-deployment-rbac-example.yml','deploy/kubernetes/project-rollout-rbac-example.yml']
    source_snapshot=hashlib.sha256(json.dumps({path:hashlib.sha256((ROOT/path).read_bytes()).hexdigest() for path in source_paths},sort_keys=True).encode()).hexdigest()
    return {'status':'PASS','scope':'real admission/RBAC and TCP/DNS CNI acceptance; not deployment or release authorization','context':context,'cluster_uid':cluster_uid,'namespace':namespace,'server_version':version['gitVersion'],'source_sha':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),'boundary_source_sha256':source_snapshot,'configuration_sha256':hashlib.sha256(json.dumps(config,sort_keys=True).encode()).hexdigest(),'admission_cases':len(cases(config))}

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('config',type=operator_path);parser.add_argument('--context');parser.add_argument('--live',action='store_true');args=parser.parse_args()
    if not args.live or not args.context:parser.error('BLOCKED: explicit live authorization/context and existing approved probe pods required')
    try:print(json.dumps(verify(json.loads(read_operator_bytes(args.config)),args.context),indent=2))
    except Exception:
        print(json.dumps({'status':'BLOCKED','reason':'Required live tenant admission/network/RBAC acceptance did not complete'}));raise SystemExit(1)
