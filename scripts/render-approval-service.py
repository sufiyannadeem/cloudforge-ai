#!/usr/bin/env python3
"""Disabled-by-default approval service render with private ledger and mTLS.

StorageClass encryption, actual enrollments, external witness, pinned tool trust
and endpoint credentials must be reviewed independently before this is usable.
"""
import ipaddress,re


def render(config):
    required={'image','config_secret','tls_secret','trust_configmap','proxy_secret','storage_class','witness_cidrs','submitter_apps','operator_apps'}
    if set(config)!=required:raise ValueError('Exact approval service contract required')
    if not re.fullmatch(r'ghcr\.io/sufiyannadeem/cloudforge-ai/security-runtime@sha256:[0-9a-f]{64}',config['image']):raise ValueError('Acquired supplemental image required')
    for key in ['config_secret','tls_secret','trust_configmap','proxy_secret','storage_class']:
        if not re.fullmatch('[a-z0-9][a-z0-9-]*',config[key]):raise ValueError('Enrolled reference required')
    if not config['submitter_apps'] or not config['operator_apps'] or set(config['submitter_apps']) & set(config['operator_apps']):raise ValueError('Separate submitter/operator identities required')
    if any(not re.fullmatch('[a-z0-9][a-z0-9-]*',name) for name in config['submitter_apps']+config['operator_apps']):raise ValueError('Exact caller selectors required')
    if not config['witness_cidrs'] or len(config['witness_cidrs'])>8:raise ValueError('Exact independent witness networks required')
    for value in config['witness_cidrs']:
        network=ipaddress.ip_network(value,strict=True)
        if network.prefixlen!=(32 if network.version==4 else 128) or network.is_loopback or network.is_link_local:raise ValueError('Exact witness IPs required')
    labels={'app':'cloudforge-approvals'}
    metadata=lambda name:{'name':name,'namespace':'cloudforge'}
    account={'apiVersion':'v1','kind':'ServiceAccount','metadata':metadata('cloudforge-approvals'),'automountServiceAccountToken':False}
    container={'name':'approval-service','image':config['image'],'command':['python','/opt/cloudforge/services/security-runtime/approval_service.py','--config','/etc/controller/service.json'],
        'ports':[{'name':'mtls','containerPort':8443}],
        'env':[{'name':'HTTPS_PROXY','valueFrom':{'secretKeyRef':{'name':config['proxy_secret'],'key':'HTTPS_PROXY'}}},{'name':'SSL_CERT_FILE','value':'/etc/public-trust/combined.pem'},{'name':'PATH','value':'/usr/local/bin:/usr/bin:/bin'}],
        'resources':{'requests':{'cpu':'100m','memory':'128Mi','ephemeral-storage':'32Mi'},'limits':{'cpu':'500m','memory':'256Mi','ephemeral-storage':'128Mi'}},
        'securityContext':{'runAsNonRoot':True,'runAsUser':10001,'runAsGroup':10001,'readOnlyRootFilesystem':True,'allowPrivilegeEscalation':False,'capabilities':{'drop':['ALL']},'seccompProfile':{'type':'RuntimeDefault'}},
        'volumeMounts':[{'name':name,'mountPath':path,'readOnly':readonly} for name,path,readonly in [('controller','/etc/controller',True),('tls','/etc/approval-tls',True),('public-trust','/etc/public-trust',True),('ledger','/var/lib/approvals',False),('temporary','/tmp',False)]]}
    volumes=[{'name':name,'secret':{'secretName':config[key],'defaultMode':288}} for name,key in [('controller','config_secret'),('tls','tls_secret')]]
    # Cosign/OpenSSL must be in the independently acquired supplemental image.
    volumes += [{'name':'public-trust','configMap':{'name':config['trust_configmap']}},{'name':'temporary','emptyDir':{'medium':'Memory','sizeLimit':'64Mi'}}]
    stateful={'apiVersion':'apps/v1','kind':'StatefulSet','metadata':metadata('cloudforge-approvals'),'spec':{'serviceName':'cloudforge-approvals','replicas':1,'updateStrategy':{'type':'OnDelete'},'selector':{'matchLabels':labels},
        'template':{'metadata':{'labels':labels},'spec':{'serviceAccountName':'cloudforge-approvals','automountServiceAccountToken':False,'terminationGracePeriodSeconds':30,'securityContext':{'fsGroup':10001},'containers':[container],'volumes':volumes}},
        'volumeClaimTemplates':[{'metadata':{'name':'ledger'},'spec':{'accessModes':['ReadWriteOnce'],'storageClassName':config['storage_class'],'resources':{'requests':{'storage':'5Gi'}}}}]}}
    service={'apiVersion':'v1','kind':'Service','metadata':metadata('cloudforge-approvals'),'spec':{'selector':labels,'ports':[{'name':'mtls','port':8443,'targetPort':8443}],'type':'ClusterIP'}}
    policy={'apiVersion':'networking.k8s.io/v1','kind':'NetworkPolicy','metadata':metadata('cloudforge-approvals'),'spec':{'podSelector':{'matchLabels':labels},'policyTypes':['Ingress','Egress'],
        'ingress':[{'from':[{'podSelector':{'matchLabels':{'app':name}}} for name in config['submitter_apps']+config['operator_apps']],'ports':[{'protocol':'TCP','port':8443}]}],
        'egress':[{'to':[{'ipBlock':{'cidr':value}} for value in config['witness_cidrs']],'ports':[{'protocol':'TCP','port':8443}]},
                  {'to':[{'podSelector':{'matchLabels':{'app':'cloudforge-egress'}}}],'ports':[{'protocol':'TCP','port':8443}]},
                  {'to':[{'namespaceSelector':{'matchLabels':{'kubernetes.io/metadata.name':'kube-system'}},'podSelector':{'matchLabels':{'k8s-app':'kube-dns'}}}],'ports':[{'protocol':'UDP','port':53},{'protocol':'TCP','port':53}]}]}}
    return [account,stateful,service,policy]
