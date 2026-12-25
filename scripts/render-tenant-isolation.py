#!/usr/bin/env python3
"""Render tenant boundaries; never connects to or mutates a cluster."""
import argparse
import ipaddress
import json
import re
import runpy
from pathlib import Path
import uuid
import yaml

import sys as _boundary_sys
from pathlib import Path as _BoundaryPath
_boundary_sys.path.insert(0, str(_BoundaryPath(__file__).resolve().parents[1] / "scripts"))
from secure_paths import operator_path, read_operator_bytes


ROOT = Path(__file__).resolve().parents[1]
SA = 'cloudforge-tenant'
VERSION = 'v1.35'

def doc(kind, name, spec=None, namespace=None, api='v1'):
    obj = {'apiVersion': api, 'kind': kind, 'metadata': {'name': name}}
    if namespace: obj['metadata']['namespace'] = namespace
    if spec is not None: obj['spec'] = spec
    return obj

def policy(name, resources, validations, variables=None, groups=None, condition=None):
    p = doc('ValidatingAdmissionPolicy', name, {
        'failurePolicy': 'Fail',
        'matchConstraints': {'matchPolicy': 'Equivalent', 'resourceRules': [{
            'apiGroups': groups or [''], 'apiVersions': ['*'], 'operations': ['CREATE', 'UPDATE'], 'resources': resources}]},
        'matchConditions': [{'name': 'tenant', 'expression': condition or "request.namespace.startsWith('cf-')"}],
        'validations': [{'expression': rule, 'message': message} for rule, message in validations],
    }, api='admissionregistration.k8s.io/v1')
    if variables: p['spec']['variables'] = [{'name': name, 'expression': expression} for name, expression in variables]
    b = doc('ValidatingAdmissionPolicyBinding', name, {'policyName': name, 'validationActions': ['Deny']}, api='admissionregistration.k8s.io/v1')
    return [p, b]

def policies():
    # Name-based matching cannot be disabled by changing Pod or Namespace labels.
    rules = [
        ("variables.a.all(k, !k.startsWith('k8s.v1.cni.cncf.io/'))", 'tenant-primary-interface-only'),
        ("has(variables.p.serviceAccountName) && variables.p.serviceAccountName == 'cloudforge-tenant' && has(variables.p.automountServiceAccountToken) && variables.p.automountServiceAccountToken == false", 'tenant-approved-service-account'),
        ("(!has(variables.p.hostNetwork) || !variables.p.hostNetwork) && (!has(variables.p.hostPID) || !variables.p.hostPID) && (!has(variables.p.hostIPC) || !variables.p.hostIPC) && (!has(variables.p.nodeName) || (request.resource.resource == 'pods' && request.operation == 'UPDATE' && oldObject != null && has(oldObject.spec) && has(oldObject.spec.nodeName) && variables.p.nodeName == oldObject.spec.nodeName))", 'tenant-no-host-access'),
        ("has(variables.p.os) && has(variables.p.os.name) && variables.p.os.name == 'linux' && has(variables.p.securityContext) && has(variables.p.securityContext.runAsNonRoot) && variables.p.securityContext.runAsNonRoot == true && has(variables.p.securityContext.runAsUser) && variables.p.securityContext.runAsUser == 10001 && has(variables.p.securityContext.runAsGroup) && variables.p.securityContext.runAsGroup == 10001 && has(variables.p.securityContext.fsGroup) && variables.p.securityContext.fsGroup == 10001 && has(variables.p.securityContext.seccompProfile) && has(variables.p.securityContext.seccompProfile.type) && variables.p.securityContext.seccompProfile.type == 'RuntimeDefault'", 'tenant-pod-security'),
        ("(!has(variables.p.securityContext) || (!has(variables.p.securityContext.sysctls) && !has(variables.p.securityContext.seLinuxOptions) && (!has(variables.p.securityContext.appArmorProfile) || (has(variables.p.securityContext.appArmorProfile.type) && variables.p.securityContext.appArmorProfile.type == 'RuntimeDefault')) && (!has(variables.p.securityContext.supplementalGroups) || variables.p.securityContext.supplementalGroups.all(g, g == 10001))))", 'tenant-no-sysctls-or-extra-groups'),
        ("!has(variables.p.ephemeralContainers) || size(variables.p.ephemeralContainers) == 0", 'tenant-no-ephemeral-containers'),
        ("has(variables.p.volumes) && size(variables.p.volumes) == 1 && variables.p.volumes.all(v, has(v.name) && v.name == 'tmp' && has(v.emptyDir) && has(v.emptyDir.medium) && v.emptyDir.medium == 'Memory' && has(v.emptyDir.sizeLimit) && v.emptyDir.sizeLimit == '64Mi')", 'tenant-only-bounded-tmp-volume'),
        ("variables.c.all(c, has(c.securityContext) && has(c.securityContext.runAsNonRoot) && c.securityContext.runAsNonRoot == true && has(c.securityContext.runAsUser) && c.securityContext.runAsUser == 10001 && has(c.securityContext.runAsGroup) && c.securityContext.runAsGroup == 10001 && has(c.securityContext.allowPrivilegeEscalation) && c.securityContext.allowPrivilegeEscalation == false && has(c.securityContext.readOnlyRootFilesystem) && c.securityContext.readOnlyRootFilesystem == true && (!has(c.securityContext.privileged) || c.securityContext.privileged == false) && has(c.securityContext.capabilities) && has(c.securityContext.capabilities.drop) && c.securityContext.capabilities.drop.exists(x, x == 'ALL') && (!has(c.securityContext.capabilities.add) || size(c.securityContext.capabilities.add) == 0) && has(c.securityContext.seccompProfile) && has(c.securityContext.seccompProfile.type) && c.securityContext.seccompProfile.type == 'RuntimeDefault' && (!has(c.securityContext.procMount) || c.securityContext.procMount == 'Default') && !has(c.securityContext.seLinuxOptions) && (!has(c.securityContext.appArmorProfile) || (has(c.securityContext.appArmorProfile.type) && c.securityContext.appArmorProfile.type == 'RuntimeDefault')))", 'tenant-container-security'),
        ("variables.c.all(c, !has(c.envFrom) && (!has(c.env) || c.env.all(e, !has(e.valueFrom))) && (!has(c.volumeDevices) || size(c.volumeDevices) == 0))", 'tenant-no-implicit-secret-or-device-access'),
        ("variables.c.all(c, has(c.volumeMounts) && size(c.volumeMounts) == 1 && c.volumeMounts.all(m, has(m.name) && m.name == 'tmp' && has(m.mountPath) && m.mountPath == '/tmp' && !has(m.subPath) && !has(m.subPathExpr) && (!has(m.mountPropagation) || m.mountPropagation == 'None')))", 'tenant-only-tmp-mount'),
        ("variables.c.all(c, !has(c.ports) || c.ports.all(p, !has(p.hostPort) || p.hostPort == 0))", 'tenant-no-host-ports'),
        ("variables.c.all(c, has(c.resources) && has(c.resources.requests) && has(c.resources.limits) && ['cpu','memory','ephemeral-storage'].all(k, k in c.resources.requests && k in c.resources.limits && quantity(c.resources.requests[k]).isGreaterThan(quantity('0')) && quantity(c.resources.limits[k]).isGreaterThan(quantity('0'))))", 'tenant-required-resource-bounds'),
        ("'cloudforge.ai/project-id' in variables.labels && 'cf-' + variables.labels['cloudforge.ai/project-id'] == request.namespace", 'tenant-project-binding'),
        ("variables.c.all(c, has(c.resources) && has(c.resources.limits) && ['cpu','memory','ephemeral-storage'].all(k, k in c.resources.limits) && quantity(c.resources.limits['cpu']).compareTo(quantity('1')) <= 0 && quantity(c.resources.limits['memory']).compareTo(quantity('1Gi')) <= 0 && quantity(c.resources.limits['ephemeral-storage']).compareTo(quantity('256Mi')) <= 0)", 'tenant-maximum-container-resources'),
    ]
    # Keep each policy's object paths homogeneous for native CEL type checking.
    # In particular, templates/CronJobs must never reference oldObject.spec.nodeName.
    out=[]
    for name,resources,groups,path,metadata in [
        ('cloudforge-tenant-pods',['pods','pods/ephemeralcontainers'],[''],'object.spec','object.metadata'),
        ('cloudforge-tenant-workloads',['deployments','replicasets','statefulsets','daemonsets','jobs','rollouts'],['apps','batch','argoproj.io'],'object.spec.template.spec','object.spec.template.metadata'),
        ('cloudforge-tenant-cronjobs',['cronjobs'],['batch'],'object.spec.jobTemplate.spec.template.spec','object.spec.jobTemplate.spec.template.metadata'),
    ]:
        shape_rules=[]
        for expression,message in rules:
            if message=='tenant-no-host-access' and name!='cloudforge-tenant-pods':
                expression=expression[:expression.index(' && (!has(variables.p.nodeName)')]+" && !has(variables.p.nodeName)"
            shape_rules.append((expression,message))
        parts=metadata.split('.')
        metadata_present=' && '.join('has('+'.'.join(parts[:end])+')' for end in range(2,len(parts)+1))
        variables=[('p',path),('labels',f'{metadata_present} && has({metadata}.labels) ? {metadata}.labels : {{}}'),
                   ('a',f'{metadata_present} && has({metadata}.annotations) ? {metadata}.annotations : {{}}'),
                   ('c','variables.p.containers + (has(variables.p.initContainers) ? variables.p.initContainers : [])')]
        out+=policy(name,resources,shape_rules,variables,groups)
    out += policy('cloudforge-tenant-services', ['services'], [
        ("object.spec.type == 'ClusterIP' && (!has(object.spec.externalIPs) || size(object.spec.externalIPs) == 0) && !has(object.spec.externalName) && !has(object.spec.loadBalancerIP) && !has(object.spec.loadBalancerClass)", 'tenant-internal-service-only'),
        ("has(object.spec.selector) && 'cloudforge.ai/project-id' in object.spec.selector && 'cf-' + object.spec.selector['cloudforge.ai/project-id'] == request.namespace && 'app.kubernetes.io/name' in object.spec.selector", 'tenant-service-project-selector'),
        ("has(object.metadata.labels) && 'cloudforge.ai/project-id' in object.metadata.labels && 'app.kubernetes.io/name' in object.metadata.labels && has(object.spec.selector) && 'cloudforge.ai/project-id' in object.spec.selector && 'app.kubernetes.io/name' in object.spec.selector && object.metadata.labels['cloudforge.ai/project-id'] == object.spec.selector['cloudforge.ai/project-id'] && object.metadata.labels['app.kubernetes.io/name'] == object.spec.selector['app.kubernetes.io/name'] && object.spec.selector['app.kubernetes.io/name'] != '' && (object.metadata.name == object.spec.selector['app.kubernetes.io/name'] || object.metadata.name == object.spec.selector['app.kubernetes.io/name'] + '-preview') && object.spec.selector.all(k, k in ['app.kubernetes.io/name','cloudforge.ai/project-id','rollouts-pod-template-hash'])", 'tenant-service-identity'),
        ("oldObject == null || (has(object.spec.selector) && 'app.kubernetes.io/name' in object.spec.selector && 'cloudforge.ai/project-id' in object.spec.selector && has(oldObject.spec) && has(oldObject.spec.selector) && 'app.kubernetes.io/name' in oldObject.spec.selector && 'cloudforge.ai/project-id' in oldObject.spec.selector && object.spec.selector['app.kubernetes.io/name'] == oldObject.spec.selector['app.kubernetes.io/name'] && object.spec.selector['cloudforge.ai/project-id'] == oldObject.spec.selector['cloudforge.ai/project-id'])", 'tenant-service-selector-immutable'),
        ("has(object.metadata.labels) && 'cloudforge.ai/environment' in object.metadata.labels && object.metadata.labels['cloudforge.ai/environment'].matches('^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$') && (oldObject == null || (has(oldObject.metadata.labels) && 'cloudforge.ai/environment' in oldObject.metadata.labels && object.metadata.labels['cloudforge.ai/environment'] == oldObject.metadata.labels['cloudforge.ai/environment']))", 'tenant-service-environment-immutable'),
        ("oldObject == null || (has(object.spec.selector) && has(oldObject.spec) && has(oldObject.spec.selector) && ('rollouts-pod-template-hash' in object.spec.selector) == ('rollouts-pod-template-hash' in oldObject.spec.selector) && (!('rollouts-pod-template-hash' in object.spec.selector) || ('rollouts-pod-template-hash' in object.spec.selector && 'rollouts-pod-template-hash' in oldObject.spec.selector && object.spec.selector['rollouts-pod-template-hash'] == oldObject.spec.selector['rollouts-pod-template-hash'])))", 'tenant-service-controller-hash'),
        ("has(object.spec.ports) && size(object.spec.ports) == 1 && object.spec.ports.all(p, p.port == 8080 && p.targetPort == 8080 && p.protocol == 'TCP' && (!has(p.nodePort) || p.nodePort == 0))", 'tenant-service-port-contract'),
    ])
    out += policy('cloudforge-tenant-namespaces', ['namespaces'], [
        ("object.metadata.name.matches('^cf-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$') && has(object.metadata.labels) && 'cloudforge.ai/tenant' in object.metadata.labels && 'cloudforge.ai/project-id' in object.metadata.labels && object.metadata.labels['cloudforge.ai/tenant'] == 'true' && 'cf-' + object.metadata.labels['cloudforge.ai/project-id'] == object.metadata.name", 'tenant-namespace-binding'),
        ("has(object.metadata.labels) && ['enforce','audit','warn'].all(mode, ('pod-security.kubernetes.io/' + mode) in object.metadata.labels && ('pod-security.kubernetes.io/' + mode + '-version') in object.metadata.labels && object.metadata.labels['pod-security.kubernetes.io/' + mode] == 'restricted' && object.metadata.labels['pod-security.kubernetes.io/' + mode + '-version'] == 'v1.35')", 'tenant-restricted-namespace'),
    ], condition="object.metadata.name.startsWith('cf-')")
    for policy_doc in out:
        if policy_doc['kind']!='ValidatingAdmissionPolicy':
            continue

        spec=policy_doc['spec']
        resources={
            resource
            for rule in spec['matchConstraints']['resourceRules']
            for resource in rule['resources']
        }

        paths=set()
        if 'pods' in resources:
            paths.add('object.metadata')
        if resources & {'deployments','replicasets','statefulsets','daemonsets','jobs','rollouts'}:
            paths.add('object.spec.template.metadata')
        if 'cronjobs' in resources:
            paths.add('object.spec.jobTemplate.spec.template.metadata')

        for path in sorted(paths):
            parts=path.split('.')
            absent_parent=' || '.join('!has('+'.'.join(parts[:end])+')' for end in range(2,len(parts)+1))
            expression=(
                absent_parent+f" || !has({path}.labels) || "
                f"!('rollouts-pod-template-hash' in {path}.labels) || "
                f"{path}.labels['rollouts-pod-template-hash'] != 'cloudforge-unassigned'"
            )
            spec['validations'].append({
                'expression':expression,
                'message':'tenant-reserved-preview-hash'
            })

    return out

def peer(value, namespace, protected=()):
    if set(value) == {'cidr'}:
        net = ipaddress.ip_network(value['cidr'], strict=True)
        if net.prefixlen < (24 if net.version == 4 else 64) or net.is_loopback or net.is_link_local or net.is_multicast or net.network_address.is_unspecified or any(net.version == blocked.version and net.overlaps(blocked) for blocked in [ipaddress.ip_network('169.254.0.0/16'),ipaddress.ip_network('fd00:ec2::254/128')]):
            raise ValueError('Narrow, non-metadata CIDR required')
        if any(net.version == block.version and net.overlaps(block) for block in protected):raise ValueError('CIDR overlaps cluster Pod/Service networks')
        return {'ipBlock': {'cidr': str(net)}}
    if set(value) != {'namespace','labels'} or not isinstance(value['labels'], dict) or not value['labels']:
        raise ValueError('Explicit namespace and Pod labels required')
    ns=value['namespace']
    if not isinstance(ns,str) or not re.fullmatch('[a-z0-9][a-z0-9-]{0,62}',ns) or (ns.startswith('cf-') and ns != namespace):
        raise ValueError('Cross-project network peer denied')
    for key,item in value['labels'].items():
        if not isinstance(key,str) or not isinstance(item,str) or not item or len(key)>253 or len(item)>63:
            raise ValueError('Invalid peer labels')
    return {'namespaceSelector': {'matchLabels': {'kubernetes.io/metadata.name': ns}}, 'podSelector': {'matchLabels': value['labels']}}

def render(config):
    project=str(uuid.UUID(config['project_id']))
    if project != config['project_id'] or uuid.UUID(project).int == 0: raise ValueError('Canonical project UUID required')
    namespace='cf-'+project
    networks=config['cluster_networks']
    protected=[]
    for kind in ['pods','services']:
        ranges=networks[kind]
        if not isinstance(ranges,list) or not 1<=len(ranges)<=32:raise ValueError('Reviewed cluster Pod and Service networks required')
        for value in ranges:
            network=ipaddress.ip_network(value,strict=True)
            if network.prefixlen==0:raise ValueError('Invalid protected cluster network')
            protected.append(network)
    ns=doc('Namespace',namespace)
    ns['metadata']['labels']={'cloudforge.ai/tenant':'true','cloudforge.ai/project-id':project}
    for mode in ['enforce','audit','warn']:
        ns['metadata']['labels']['pod-security.kubernetes.io/'+mode]='restricted'
        ns['metadata']['labels']['pod-security.kubernetes.io/'+mode+'-version']=VERSION
    account=doc('ServiceAccount',SA,namespace=namespace);account['automountServiceAccountToken']=False
    default=doc('ServiceAccount','default',namespace=namespace);default['automountServiceAccountToken']=False
    quota=doc('ResourceQuota','tenant-budget',{'hard':{'pods':'12','requests.cpu':'2','limits.cpu':'6','requests.memory':'2Gi','limits.memory':'6Gi','requests.ephemeral-storage':'512Mi','limits.ephemeral-storage':'2Gi','services':'8','services.nodeports':'0','services.loadbalancers':'0','count/secrets':'0','count/persistentvolumeclaims':'0','count/deployments.apps':'4','count/rollouts.argoproj.io':'4','count/replicasets.apps':'32','count/jobs.batch':'4','count/cronjobs.batch':'2','count/configmaps':'4'}},namespace)
    if config.get('capacity_profile','enterprise') not in {'enterprise','portfolio'}:raise ValueError('Unknown tenant capacity profile')
    if config.get('capacity_profile')=='portfolio':
        quota['spec']['hard'].update({'pods':'4','requests.cpu':'400m','limits.cpu':'2','requests.memory':'512Mi','limits.memory':'2Gi','services':'4'})
    limits=doc('LimitRange','tenant-container-bounds',{'limits':[{'type':'Container','min':{'cpu':'10m','memory':'32Mi','ephemeral-storage':'1Mi'},'max':{'cpu':'1','memory':'1Gi','ephemeral-storage':'256Mi'},'default':{'cpu':'500m','memory':'512Mi','ephemeral-storage':'128Mi'},'defaultRequest':{'cpu':'100m','memory':'128Mi','ephemeral-storage':'16Mi'}}]},namespace)
    deny=doc('NetworkPolicy','tenant-default-deny',{'podSelector':{},'policyTypes':['Ingress','Egress']},namespace,'networking.k8s.io/v1')
    ingress=config.get('ingress',[]);monitoring=config.get('monitoring',[])
    if not ingress or not monitoring or len(ingress)>8 or len(monitoring)>8:raise ValueError('Reviewed delivery and monitoring peers required')
    ingress_rules=[{'from':[peer(v,namespace,protected) for v in ingress+monitoring],'ports':[{'protocol':'TCP','port':8080}]}]
    # Same-project application communication only; never a namespace-wide cross-tenant allow.
    same={'namespaceSelector':{'matchLabels':{'kubernetes.io/metadata.name':namespace}},'podSelector':{}}
    ingress_rules.append({'from':[same],'ports':[{'protocol':'TCP','port':8080}]})
    allow=doc('NetworkPolicy','tenant-required-traffic',{'podSelector':{},'policyTypes':['Ingress','Egress'],'ingress':ingress_rules,'egress':[
        {'to':[{'namespaceSelector':{'matchLabels':{'kubernetes.io/metadata.name':'kube-system'}},'podSelector':{'matchLabels':{'k8s-app':'kube-dns'}}}],'ports':[{'protocol':'UDP','port':53},{'protocol':'TCP','port':53}]},
        {'to':[same],'ports':[{'protocol':'TCP','port':8080}]},
    ]},namespace,'networking.k8s.io/v1')
    egress=config.get('egress',[])
    if not isinstance(egress,list) or len(egress)>16:raise ValueError('Bounded reviewed egress required')
    for item in egress:
        port=item['port']
        if type(port) is not int or not 1<=port<=65535:raise ValueError('Invalid egress port')
        if item['peer'].get('namespace') in {'cloudforge','kube-system','kube-public','kube-node-lease'}:raise ValueError('Platform dependency egress denied')
        allow['spec']['egress'].append({'to':[peer(item['peer'],namespace,protected)],'ports':[{'protocol':'TCP','port':port}]})
    role_docs=[]
    rollouts=config.get('rollouts',False)
    if type(rollouts) is not bool:raise ValueError('Explicit rollout boolean required')
    names=['project-deployment-rbac-example.yml']+(['project-rollout-rbac-example.yml'] if rollouts else [])
    for name in names:
        role_docs+=list(yaml.safe_load_all((ROOT/'deploy/kubernetes'/name).read_text().replace('PROJECT_UUID',project)))
    # Services are provisioned by the trusted enrollment operator,
    # never by the application deployment-service.
    environment=config.get('environment')
    if environment is not None:
        import re
        if not isinstance(environment,str) or not re.fullmatch(
            r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',environment
        ):
            raise ValueError('Invalid reviewed environment')
    workload='app-'+project[:8]
    services=[]
    for suffix in (['','-preview'] if rollouts else ['']):
        selector={
            'app.kubernetes.io/name':workload,
            'cloudforge.ai/project-id':project,
        }
        if suffix:
            selector['rollouts-pod-template-hash']='cloudforge-unassigned'
        service=doc('Service',workload+suffix,{
            'type':'ClusterIP',
            'selector':selector,
            'ports':[{
                'name':'http',
                'port':8080,
                'targetPort':8080,
                'protocol':'TCP',
            }],
        },namespace)
        service['metadata']['labels']={
            'app.kubernetes.io/name':workload,
            'cloudforge.ai/project-id':project,
            'app.kubernetes.io/managed-by':'cloudforge-ai',
        }
        if environment is not None:
            service['metadata']['labels']['cloudforge.ai/environment']=environment
        services.append(service)
    return policies()+[ns,account,default,quota,limits,deny,allow]+services+role_docs

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('config', type=operator_path, nargs='+')
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--argocd-enrollment', action='store_true')
    mode.add_argument('--service-bootstrap', action='store_true')
    args=parser.parse_args()
    configs=[json.loads(read_operator_bytes(path)) for path in args.config]
    if args.argocd_enrollment:
        enrollment=runpy.run_path(str(ROOT/'deploy/release/argocd/enrollment.py'))
        documents=enrollment['render'](configs, render)
    else:
        if len(configs) != 1:
            parser.error('The tenant baseline requires one project input')
        documents=render(configs[0])
        if args.service_bootstrap:
            if not configs[0].get('environment'):
                parser.error('Explicit reviewed environment required')
            if configs[0].get('purpose') == 'SYNTHETIC_ONLY_NEVER_APPLY':
                parser.error('Synthetic inputs cannot bootstrap Services')
            documents=[d for d in documents if d['kind']=='Service']
        else:
            documents=[d for d in documents if d['kind']!='Service']
    print(yaml.safe_dump_all(documents,sort_keys=False),end='')
