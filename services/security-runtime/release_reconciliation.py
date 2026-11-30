"""Offline exact-transition admission foundation. No server, API writes or exemptions.

Protected adapters must supply authenticated API-server requests, current revocation
state and independent persisted-object reads. Missing adapters deny by construction.
"""
import copy
import hashlib
import json
import re
import time


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def normalized(obj):
    if obj is None:
        return None
    obj=copy.deepcopy(obj)
    metadata=obj['metadata']
    for key in ('uid','resourceVersion','creationTimestamp','managedFields','generation'):
        metadata.pop(key,None)
    return obj


KINDS={('', 'v1', 'services'):'Service', ('apps','v1','deployments'):'Deployment',
       ('apps','v1','replicasets'):'ReplicaSet', ('','v1','pods'):'Pod',
       ('argoproj.io','v1alpha1','rollouts'):'Rollout',
       ('argoproj.io','v1alpha1','analysisruns'):'AnalysisRun'}


class Reconciler:
    def __init__(self,journal,authenticate,revocations,read_object,cluster_uid,analysis_endpoints=()):
        if not cluster_uid or not all(callable(v) for v in (authenticate,revocations,read_object)):
            raise ValueError('Protected adapters and cluster identity required')
        self.journal,self.authenticate,self.revocations,self.read_object=journal,authenticate,revocations,read_object
        self.cluster_uid=cluster_uid
        self.analysis_endpoints=frozenset(analysis_endpoints)
        if any(not isinstance(v,str) or not v.startswith("https://") or "*" in v for v in self.analysis_endpoints):
            raise ValueError("Exact protected HTTPS analysis endpoints required")

    def snapshot(self):
        head,events=self.journal.snapshot()
        state={}
        for event in events:
            if event.get('kind')=='release-reconciliation':
                state[event['project']]=event['state']
        return head,state

    def validate(self,intent):
        fields={'id','project','namespace','cluster_uid','sequence','previous_intent','approval_id','approver',
                'source','repository','workflow','run_id','run_attempt','scope_sha256','release_contract_sha256',
                'image_digests','issued_at','expires_at','rollback_target','resources','transitions'}
        if set(intent)!=fields or len(canonical(intent))>512*1024:
            raise ValueError('Exact bounded signed intent required')
        if (not isinstance(intent['id'],str) or not re.fullmatch('[a-zA-Z0-9-]{1,128}',intent['id'])
                or not re.fullmatch('[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}',intent['project'])
                or intent['namespace']!='cf-'+intent['project'] or intent['cluster_uid']!=self.cluster_uid
                or type(intent['sequence']) is not int or intent['sequence']<1
                or not re.fullmatch('[0-9a-f]{40}',intent['source'])
                or any(not re.fullmatch('[0-9a-f]{64}',intent[k]) for k in ['scope_sha256','release_contract_sha256'])
                or type(intent['approver']) is not int or intent['approver']<=0
                or any(type(intent[k]) is not int or intent[k]<=0 for k in ['run_id','run_attempt'])
                or type(intent['issued_at']) is not int or type(intent['expires_at']) is not int
                or not 0<intent['expires_at']-intent['issued_at']<=86400
                or not intent['image_digests'] or any(not re.fullmatch('sha256:[0-9a-f]{64}',v) for v in intent['image_digests'])):
            raise ValueError('Invalid intent binding')
        resources=intent['resources']; transitions=intent['transitions']
        if not isinstance(resources,dict) or not 1<=len(resources)<=64 or not 1<=len(transitions)<=256:
            raise ValueError('Bounded concrete resources required')
        identities=set()
        for resource in resources.values():
            if (set(resource)!={'group','version','resource','name','uid'}
                    or (resource['group'],resource['version'],resource['resource']) not in KINDS
                    or not re.fullmatch('[a-z0-9][a-z0-9.-]{0,62}',resource['name'])
                    or resource['uid'] is not None and not resource['uid']):
                raise ValueError('Protected resources cannot be release targets')
            identity=canonical({k:v for k,v in resource.items() if k!='uid'})
            if identity in identities:raise ValueError('Duplicate resource identity')
            identities.add(identity)
        ids=set();last={}
        for t in transitions:
            if (set(t)!={'id','resource','principal','operation','subresource','before','after','requires'}
                    or not isinstance(t['id'],str) or not t['id'] or t['id'] in ids
                    or t['resource'] not in resources or t['operation'] not in {'CREATE','UPDATE','DELETE'}
                    or t['subresource'] not in {'','status','scale'}
                    or not isinstance(t['principal'],str) or not t['principal'].startswith('system:serviceaccount:')
                    or not set(t['requires'])<=ids):
                raise ValueError('Exact ordered transitions required')
            if t['subresource'] and t['operation']!='UPDATE':raise ValueError('Unsupported subresource operation')
            if t['resource'] in last and last[t['resource']] not in t['requires']:
                raise ValueError('Same-resource mutations must be serial')
            if ((t['before'] is None)!=(t['operation']=='CREATE')
                    or (t['after'] is None)!=(t['operation']=='DELETE')):
                raise ValueError('Exact CREATE/UPDATE/DELETE shapes required')
            resource=resources[t['resource']]
            supported={'services':{''},'pods':{'','status'},'deployments':{'','status','scale'},
                       'replicasets':{'','status','scale'},'rollouts':{'','status','scale'},'analysisruns':{'','status'}}
            if t['subresource'] not in supported[resource['resource']]:raise ValueError('Unsupported resource subresource')
            for obj in [t['before'],t['after']]:
                if obj is None:continue
                if normalized(obj)!=obj:raise ValueError('Server metadata must use observed bindings')
                kind=KINDS[(resource['group'],resource['version'],resource['resource'])]
                if t['subresource']=='scale':kind='Scale'
                if (obj['kind']!=kind or obj['metadata']['name']!=resource['name']
                        or obj['metadata']['namespace']!=intent['namespace'] or 'generateName' in obj['metadata']):
                    raise ValueError('Object identity mismatch')
                if kind=='AnalysisRun':
                    metrics=obj['spec'].get('metrics',[])
                    owners=obj['metadata'].get('ownerReferences',[])
                    parents={r['uid']:r['name'] for r in resources.values() if r['resource']=='rollouts' and r['uid']}
                    if (not metrics or len(owners)!=1 or owners[0].get('kind')!='Rollout'
                            or owners[0].get('apiVersion')!='argoproj.io/v1alpha1'
                            or owners[0].get('controller') is not True or owners[0].get('uid') not in parents
                            or owners[0].get('name')!=parents.get(owners[0].get('uid'))):
                        raise ValueError('Exact known Rollout parent required for AnalysisRun')
                    for metric in metrics:
                        provider=metric.get('provider',{})
                        if (set(provider)!={'prometheus'} or provider['prometheus'].get('address') not in self.analysis_endpoints
                                or set(provider['prometheus'])-{'address','query','timeout','insecure'}
                                or provider['prometheus'].get('insecure',False) is not False):
                            raise ValueError('Only protected exact HTTPS Prometheus analysis supported')
                def images(value):
                    if isinstance(value,dict):
                        for key,v in value.items():
                            if key=='image' and (not isinstance(v,str) or '@' not in v or v.rsplit('@',1)[1] not in intent['image_digests']):
                                raise ValueError('Unapproved or unpinned image')
                            images(v)
                    elif isinstance(value,list):
                        for v in value:images(v)
                images(obj)
            ids.add(t['id']);last[t['resource']]=t['id']

    def fresh(self,entry):
        intent=entry['intent'];now=int(time.time())
        if not intent['issued_at']<=now<intent['expires_at']:raise ValueError('Intent expired or future')
        self.authenticate(intent,bytes.fromhex(entry['signature']),entry['authorization'])
        rev=self.revocations()
        if (type(rev['checked_at']) is not int or not 0<=now-rev['checked_at']<=30
                or rev['scope_sha256']!=intent['scope_sha256'] or rev['source']!=intent['source']
                or intent['id'] in rev['intent_ids'] or intent['approval_id'] in rev['approval_ids']
                or intent['approver'] in rev['reviewers']):
            raise ValueError('Stale, revoked or unbound authorization')

    def register(self,intent,signature,authorization):
        # Copy before authentication to prevent caller mutation of checked state.
        entry=json.loads(canonical({'intent':intent,'signature':signature.hex(),'authorization':authorization}))
        intent=entry['intent'];self.validate(intent);self.fresh(entry)
        head,states=self.snapshot();prior=states.get(intent['project'])
        for other_project,other in states.items():
            if other_project!=intent['project'] and (intent['id'] in other['ids'] or intent['approval_id'] in other['approvals']):
                raise ValueError('Cross-project approval replay')
        if prior and digest(prior['intent'])==digest(intent):
            return digest(intent)  # retry only the exact authenticated registration
        if prior:
            if (intent['sequence']!=prior['intent']['sequence']+1 or intent['previous_intent']!=digest(prior['intent'])
                    or intent['id'] in prior['ids'] or intent['approval_id'] in prior['approvals']):
                raise ValueError('Replay or fork')
            for rid,binding in prior['bindings'].items():
                if rid in intent['resources'] and not binding['deleted']:
                    if (intent['resources'][rid]['uid']!=binding['uid']
                            or any(intent['resources'][rid][k]!=prior['intent']['resources'][rid][k] for k in ['group','version','resource','name'])):
                        raise ValueError('Observed UID or identity cannot be reset')
        elif intent['sequence']!=1 or intent['previous_intent'] is not None:
            raise ValueError('Initial generation required')
        history=prior['history']+[digest(prior['intent'])] if prior else []
        if intent['rollback_target'] is not None and intent['rollback_target'] not in history:
            raise ValueError('Rollback target not in authenticated history')
        entry.update(done=[],bindings=copy.deepcopy(prior['bindings']) if prior else {},history=history,
                     ids=(prior['ids'] if prior else [])+[intent['id']],
                     approvals=(prior['approvals'] if prior else [])+[intent['approval_id']])
        self.journal.append({'kind':'release-reconciliation','project':intent['project'],'state':entry},expected_head=head)
        return digest(intent)

    def load(self,project,transition):
        head,states=self.snapshot();entry=states[project];self.fresh(entry)
        t=next(t for t in entry['intent']['transitions'] if t['id']==transition)
        if not set(t['requires'])<=set(entry['done']):raise ValueError('Transition prerequisites not persisted')
        return head,entry,t

    def check(self,project,transition,request):
        """Called only with API-server-authenticated AdmissionReview request data."""
        _,entry,t=self.load(project,transition);intent=entry['intent'];resource=intent['resources'][t['resource']]
        if t['id'] in entry['done']:raise ValueError('Transition already persisted; observe instead of replay')
        if (request['operation']!=t['operation'] or request['subResource']!=t['subresource']
                or request['namespace']!=intent['namespace'] or request['name']!=resource['name']
                or request['resource']!={k:resource[k] for k in ['group','version','resource']}
                or request['userInfo']['username']!=t['principal']):
            raise ValueError('Wrong operation, resource, project or principal')
        if (request.get('requestResource',request['resource'])!=request['resource']
                or request.get('requestSubResource',request['subResource'])!=request['subResource']):
            raise ValueError('Unmodeled conversion denied')
        old,new=request['oldObject'],request['object']
        if normalized(old)!=t['before'] or normalized(new)!=t['after']:
            raise ValueError('Arbitrary mutation denied')
        binding=entry['bindings'].get(t['resource']);uid=binding['uid'] if binding and not binding['deleted'] else resource['uid']
        if old is not None:
            if not uid or old['metadata']['uid']!=uid or not old['metadata'].get('resourceVersion'):
                raise ValueError('Exact observed UID/version required')
            if binding and (binding['deleted'] or binding['version']!=old['metadata']['resourceVersion']):
                raise ValueError('Stale object')
        if new is not None and old is not None:
            if new['metadata'].get('uid')!=uid or new['metadata'].get('resourceVersion')!=old['metadata']['resourceVersion']:
                raise ValueError('Update preconditions required')
        if t['operation']=='CREATE' and (uid or new['metadata'].get('uid') or new['metadata'].get('resourceVersion')):
            raise ValueError('Creation cannot reset an existing identity')
        if t['operation']=='DELETE':
            if request['options']!={'preconditions':{'uid':uid,'resourceVersion':old['metadata']['resourceVersion']},'propagationPolicy':'Foreground'}:
                raise ValueError('Bounded delete preconditions required')
        return {'allowed':True,'execution_enabled':False,'intent_sha256':digest(intent)}

    def review(self,project,transition,review):
        uid=review.get('request',{}).get('uid','')
        try:
            if review.get('apiVersion')!='admission.k8s.io/v1' or review.get('kind')!='AdmissionReview' or not uid:
                raise ValueError('Exact AdmissionReview required')
            self.check(project,transition,review['request']);allowed=True
        except Exception:
            allowed=False
        return {'apiVersion':'admission.k8s.io/v1','kind':'AdmissionReview','response':{'uid':uid,'allowed':allowed}}

    def observe(self,project,transition):
        """Trusted independent reader, never an applicant assertion of persistence."""
        head,entry,t=self.load(project,transition)
        if t['id'] in entry['done']:return 'already-observed'
        resource=entry['intent']['resources'][t['resource']]
        obj=self.read_object(entry['intent']['namespace'],copy.deepcopy(resource),t['subresource'])
        if normalized(obj)!=t['after']:raise ValueError('Persisted state not proven')
        binding=entry['bindings'].get(t['resource']);prior_uid=binding['uid'] if binding else resource['uid']
        if obj is not None:
            uid=obj['metadata'].get('uid');version=obj['metadata'].get('resourceVersion')
            if not uid or not version or prior_uid and uid!=prior_uid:raise ValueError('Persisted identity mismatch')
            entry['bindings'][t['resource']]={'uid':uid,'version':version,'deleted':False}
        else:
            if not prior_uid:raise ValueError('Deletion without a known identity')
            entry['bindings'][t['resource']]={'uid':prior_uid,'version':None,'deleted':True}
        entry['done'].append(t['id'])
        self.journal.append({'kind':'release-reconciliation','project':project,'state':entry},expected_head=head)
        return 'observed'
