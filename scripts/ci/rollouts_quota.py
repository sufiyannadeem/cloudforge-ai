"""Owner-approved live probes only when explicitly invoked. Never edits quota/status."""
import copy,json,re,time
from threading import Event

KEY='count/rollouts.argoproj.io'
API='argoproj.io/v1alpha1'
RESOURCE='rollouts.argoproj.io'


def verify_crd(crd):
    spec=crd.get('spec',{});status=crd.get('status',{})
    if spec.get('group')!='argoproj.io' or spec.get('scope')!='Namespaced' or spec.get('names',{}).get('plural')!='rollouts':raise ValueError('Unexpected Rollouts CRD identity/scope')
    versions=spec.get('versions',[])
    if not any(v.get('name')=='v1alpha1' and v.get('served') is True and v.get('storage') is True for v in versions):raise ValueError('Pinned Rollouts served/storage version unavailable')
    conditions={v['type']:v.get('status') for v in status.get('conditions',[])}
    if any(conditions.get(k)!='True' for k in ['Established','NamesAccepted']):raise ValueError('Rollouts CRD is not established/accepted')
    if status.get('acceptedNames',{}).get('plural')!='rollouts' or 'v1alpha1' not in status.get('storedVersions',[]):raise ValueError('Rollouts accepted/stored identity mismatch')


def verify_discovery(value):
    if value.get('groupVersion')!=API:raise ValueError('Wrong Rollouts discovery groupVersion')
    resources=[r for r in value.get('resources',[]) if r.get('name')=='rollouts']
    if len(resources)!=1:raise ValueError('Rollouts discovery missing/ambiguous')
    resource=resources[0]
    if resource.get('kind')!='Rollout' or resource.get('namespaced') is not True or not {'get','list','watch','create','delete'}<=set(resource.get('verbs',[])):raise ValueError('Incomplete Rollouts discovery capabilities')


def wait_registered(gate,command,node,deadline,record):
    """Actual discovery + controller observation, not a fixed propagation sleep."""
    if time.monotonic()>=deadline:raise ValueError('Rollouts discovery/evaluator registration deadline')
    verify_crd(gate.read('crd',RESOURCE))
    while time.monotonic()<deadline:
        response=gate.kubectl(['get','--raw','/apis/'+API],ok=False)
        discovered=False
        if response.returncode:
            if not re.search(r'^Error from server \(NotFound\):',response.stderr,re.M):raise ValueError('Rollouts discovery request failed')
        else:
            verify_discovery(json.loads(response.stdout));discovered=True
        listing=command(['docker','exec',node,'crictl','ps','--name','kube-controller-manager','-o','json'],timeout=5)
        containers=[c for c in json.loads(listing.stdout).get('containers',[]) if c.get('metadata',{}).get('name')=='kube-controller-manager' and c.get('state')=='CONTAINER_RUNNING']
        registered=False
        if len(containers)==1 and re.fullmatch('[a-f0-9]{12,64}',containers[0].get('id','')):
            logs=command(['docker','exec',node,'crictl','logs','--tail=200',containers[0]['id']],timeout=5)
            registered=bool(re.search(r'QuotaMonitor created object count evaluator[^\n]*resource="rollouts\.argoproj\.io"',logs.stdout+'\n'+logs.stderr))
        record({'phase':'rollouts-registration','discovered':discovered,'evaluator_registered':registered})
        if discovered and registered:return
        remaining=deadline-time.monotonic()
        if remaining>0:Event().wait(min(1,remaining))
    raise ValueError('Rollouts discovery/evaluator registration deadline')


def positive_object(template,name,owner):
    obj=copy.deepcopy(template)
    obj['metadata']['name']=name
    obj['metadata'].setdefault('annotations',{})['cloudforge.ai/quota-probe']=owner
    obj['spec']['replicas']=0;obj['spec']['paused']=True
    return obj


def genuine_quota_denial(response):
    if response.returncode!=1:return False
    match=re.search(r'^Error from server \(Forbidden\):([^\n]*)',response.stderr,re.M)
    if not match:return False
    detail=match.group(1)
    if not (re.search(r'exceeded quota: tenant-budget,',detail) or re.search(r'exceeded quota: tenant-budget\s*$',detail)):return False
    for label,number in [('requested',1),('used',4),('limited',4)]:
        segment=re.search(r'\b'+label+r':\s*([^,\n]*)',detail)
        if not segment or not re.search(r'(?:^|\s)'+re.escape(KEY)+'='+str(number)+r'(?:$|\s)',segment.group(1)):return False
    return True


def enforcement(gate,template,owner,deadline,record):
    """Four real creates + genuine fifth quota denial; no dry-run/retry-to-pass."""
    namespace=template['metadata']['namespace'];names=['rq-proof-'+owner+'-'+str(i) for i in range(5)]
    quota=gate.read('resourcequota','tenant-budget',namespace)
    if quota.get('spec',{}).get('hard',{}).get(KEY)!='4':raise ValueError('Reviewed Rollouts hard limit changed')
    original=copy.deepcopy(quota['spec'])
    touched=[]
    def budget():
        if time.monotonic()>=deadline:raise ValueError('Rollouts accounting proof deadline')
    try:
        for i,name in enumerate(names):
            budget()
            exists=gate.kubectl(['get',RESOURCE,name,'-n',namespace,'--ignore-not-found=true','-o','json'],ok=False)
            if exists.returncode or exists.stdout.strip():raise ValueError('Quota probe name collision or inventory failure')
            obj=positive_object(template,name,owner);touched.append(name)
            response=gate.kubectl(['create','-f','-','-o','json'],obj,ok=False)
            if i<4:
                if response.returncode:raise ValueError('Real in-limit Rollout create failed; no retry')
                value=json.loads(response.stdout)
                if value.get('kind')!='Rollout' or value.get('apiVersion')!=API or value.get('metadata',{}).get('name')!=name or value['metadata'].get('namespace')!=namespace or not value['metadata'].get('uid'):raise ValueError('Real Rollout creation readback mismatch')
                record({'phase':'quota-positive','namespace':namespace,'index':i+1,'status':'CREATED'})
            else:
                if not genuine_quota_denial(response):raise ValueError('No genuine Rollouts over-limit quota denial')
                record({'phase':'quota-negative','namespace':namespace,'status':'GENUINE_QUOTA_DENIAL','requested':1,'used':4,'limit':4})
        current=gate.read('resourcequota','tenant-budget',namespace)
        if current.get('spec')!=original or current.get('status',{}).get('hard')!=original['hard'] or current.get('status',{}).get('used',{}).get(KEY)!='4':raise ValueError('Real Rollouts accounting at limit not verified')
        listed=json.loads(gate.kubectl(['get',RESOURCE,'-n',namespace,'-o','json']).stdout)['items']
        if len(listed)!=4 or {x['metadata']['name'] for x in listed}!=set(names[:4]):raise ValueError('Live Rollout count differs from enforced usage')
        absent=gate.kubectl(['get',RESOURCE,names[4],'-n',namespace,'--ignore-not-found=true','-o','json'],ok=False)
        if absent.returncode or absent.stdout.strip():raise ValueError('Over-limit Rollout unexpectedly exists')
    finally:
        # Delete only probes whose ownership annotation matches this exact execution.
        for name in touched:
            value=gate.kubectl(['get',RESOURCE,name,'-n',namespace,'--ignore-not-found=true','-o','json'],ok=False)
            if value.returncode:raise ValueError('Quota probe cleanup inventory failed')
            if value.stdout.strip():
                item=json.loads(value.stdout)
                if item.get('metadata',{}).get('annotations',{}).get('cloudforge.ai/quota-probe')!=owner:raise ValueError('Quota probe cleanup ownership mismatch')
                gate.kubectl(['delete',RESOURCE,name,'-n',namespace,'--wait=true','--timeout=30s'],timeout=40)
    # Real cleanup must also restore zero usage. Never write status or omit the key.
    while time.monotonic()<deadline:
        current=gate.read('resourcequota','tenant-budget',namespace)
        listed=json.loads(gate.kubectl(['get',RESOURCE,'-n',namespace,'-o','json']).stdout)['items']
        if current.get('spec')!=original:raise ValueError('Quota changed during proof')
        if not listed and current.get('status',{}).get('hard')==original['hard'] and current.get('status',{}).get('used',{}).get(KEY)=='0':
            record({'phase':'quota-proof','namespace':namespace,'status':'PASS','positive_creates':4,'negative_denials':1,'real_usage_restored':'0'});return
        remaining=deadline-time.monotonic()
        if remaining>0:Event().wait(min(1,remaining))
    raise ValueError('Real Rollouts cleanup/zero accounting deadline')
