#!/usr/bin/env python3
"""Offline restricted CONNECT workload renderer. No credentials or activation."""
import ipaddress,re


def render(config):
    required={'image','policy_secret','tls_secret','client_apps','node_cidrs','destination_cidrs'}
    if set(config)!=required:raise ValueError('Exact restricted proxy contract required')
    if not re.fullmatch(r'ghcr\.io/sufiyannadeem/cloudforge-ai/security-runtime@sha256:[0-9a-f]{64}',config['image']):raise ValueError('Acquired runtime digest required')
    for name in ['policy_secret','tls_secret']:
        if not re.fullmatch('[a-z0-9][a-z0-9-]*',config[name]):raise ValueError('Pre-enrolled Secret required')
    for key in ['node_cidrs','destination_cidrs']:
        if not config[key] or len(config[key])>128:raise ValueError('Bounded exact network ranges required')
        for value in config[key]:
            network=ipaddress.ip_network(value,strict=True)
            if network.prefixlen<(24 if network.version==4 else 64) or network.is_loopback or network.is_link_local or network.is_multicast or network.is_unspecified:raise ValueError('Unrestricted/unsafe egress denied')
            if key=='node_cidrs' and not network.is_private:raise ValueError('Private node subnets required')
    if not config['client_apps'] or any(not re.fullmatch('[a-z0-9][a-z0-9-]*',v) for v in config['client_apps']):raise ValueError('Explicit client applications required')
    def doc(kind,name,spec,api='v1'):return {'apiVersion':api,'kind':kind,'metadata':{'name':name,'namespace':'cloudforge'},'spec':spec}
    labels={'app':'cloudforge-egress'}
    container={'name':'connect-proxy','image':config['image'],'command':['python','/opt/cloudforge/services/security-runtime/connect_proxy.py'],
        'args':['--policy','/etc/policy/policy.json','--cert','/etc/proxy-tls/tls.crt','--key','/etc/proxy-tls/tls.key'],
        'ports':[{'name':'https-connect','containerPort':8443}],
        'resources':{'requests':{'cpu':'100m','memory':'128Mi','ephemeral-storage':'16Mi'},'limits':{'cpu':'500m','memory':'256Mi','ephemeral-storage':'64Mi'}},
        'securityContext':{'runAsNonRoot':True,'runAsUser':10001,'runAsGroup':10001,'readOnlyRootFilesystem':True,'allowPrivilegeEscalation':False,'capabilities':{'drop':['ALL']},'seccompProfile':{'type':'RuntimeDefault'}},
        'volumeMounts':[{'name':'policy','mountPath':'/etc/policy','readOnly':True},{'name':'tls','mountPath':'/etc/proxy-tls','readOnly':True}]}
    pod={'serviceAccountName':'cloudforge-egress','automountServiceAccountToken':False,'securityContext':{'fsGroup':10001},'containers':[container],
        'volumes':[{'name':'policy','secret':{'secretName':config['policy_secret'],'defaultMode':288}},{'name':'tls','secret':{'secretName':config['tls_secret'],'defaultMode':288}}]}
    service=doc('Service','cloudforge-egress',{'selector':labels,'ports':[{'name':'https-connect','port':8443,'targetPort':8443}],'type':'ClusterIP'})
    deployment=doc('Deployment','cloudforge-egress',{'replicas':1,'strategy':{'type':'Recreate'},'selector':{'matchLabels':labels},'template':{'metadata':{'labels':labels},'spec':pod}},'apps/v1')
    account={'apiVersion':'v1','kind':'ServiceAccount','metadata':{'name':'cloudforge-egress','namespace':'cloudforge'},'automountServiceAccountToken':False}
    policy=doc('NetworkPolicy','cloudforge-egress',{'podSelector':{'matchLabels':labels},'policyTypes':['Ingress','Egress'],
        'ingress':[{'from':[{'podSelector':{'matchLabels':{'app':name}}} for name in config['client_apps']]+[{'ipBlock':{'cidr':n}} for n in config['node_cidrs']],'ports':[{'protocol':'TCP','port':8443}]}],
        'egress':[{'to':[{'ipBlock':{'cidr':n}} for n in config['destination_cidrs']],'ports':[{'protocol':'TCP','port':443}]},
                  {'to':[{'namespaceSelector':{'matchLabels':{'kubernetes.io/metadata.name':'kube-system'}},'podSelector':{'matchLabels':{'k8s-app':'kube-dns'}}}],'ports':[{'protocol':'UDP','port':53},{'protocol':'TCP','port':53}]}]},'networking.k8s.io/v1')
    return [account,deployment,service,policy]
