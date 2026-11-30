#!/usr/bin/env python3
"""Render reviewed, non-secret deployment inputs. Never applies resources."""
import copy
import argparse
import ipaddress
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

import yaml

ROOT = Path(__file__).resolve().parents[1]
PORTS = dict(zip(('project-service', 'infrastructure-service', 'deployment-service',
                  'aiops-service', 'finops-service', 'frontend'), (8080, 8081, 8082, 8090, 8091, 3000)))


def checked(pattern, value, field):
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise ValueError('Invalid or missing ' + field)
    return value


def document(kind, name, spec, api='v1'):
    return {'apiVersion': api, 'kind': kind,
            'metadata': {'name': name, 'namespace': 'cloudforge'}, 'spec': spec}


def peer(app, namespace='cloudforge'):
    return {'namespaceSelector': {'matchLabels': {'kubernetes.io/metadata.name': namespace}},
            'podSelector': {'matchLabels': {'app': app}}}


def tcp(port):
    return {'protocol': 'TCP', 'port': port}


def monitoring_endpoint(value, service, namespace):
    """Only reviewed native-TLS monitoring Services; no invented HTTPS fallback."""
    if not isinstance(value, str) or any(ord(char) <= 32 for char in value):
        raise ValueError('Configure a reviewed TLS endpoint for ' + service)
    endpoint = urlsplit(value)
    try:
        port = endpoint.port if endpoint.port is not None else 443
    except ValueError as exc:
        raise ValueError('Invalid monitoring TLS port') from exc
    if (endpoint.scheme != 'https' or endpoint.hostname not in {f'{service}.{namespace}.svc', f'{service}.{namespace}.svc.cluster.local'}
            or endpoint.username or endpoint.password or endpoint.path not in {'', '/'}
            or endpoint.query or endpoint.fragment or not 1 <= port <= 65535):
        raise ValueError('Monitoring requires the approved Service HTTPS origin')
    return value.rstrip('/'), port


def render(config):
    account = checked(r'[0-9]{12}', config['account_id'], 'account_id')
    region = checked(r'[a-z]{2}-[a-z]+-[0-9]', config['region'], 'region')
    image_pull_secret = config.get('image_pull_secret')
    if image_pull_secret is not None:
        checked(r'[a-z0-9][a-z0-9.-]*', image_pull_secret, 'image_pull_secret')
    role_pattern = rf'arn:aws:iam::{account}:role/[A-Za-z0-9+=,.@_/-]+'
    profile=config.get('deployment_profile','enterprise')
    if profile not in {'enterprise','portfolio'}:raise ValueError('Unknown deployment profile')
    portfolio=profile=='portfolio'
    free_plan = config.get('free_plan', False)
    if portfolio and free_plan:raise ValueError('Full-capability portfolio is not the restricted preview')
    if portfolio and config.get('inference',{}).get('enabled',False):raise ValueError('Portfolio never activates the external inference worker')
    if type(free_plan) is not bool:
        raise ValueError('free_plan must be boolean')
    rollout_mode = config.get('preview_rollout_mode', 'surge')
    if rollout_mode not in {'surge', 'serialized-no-surge'} or (rollout_mode != 'surge' and not free_plan):
        raise ValueError('serialized-no-surge is restricted to the free-plan preview')
    delivery = config.get('secret_delivery', 'external-secrets')
    if delivery not in {'external-secrets', 'preseeded'}:
        raise ValueError('Unknown secret_delivery')
    if free_plan and (delivery != 'preseeded' or config.get('ai', {}).get('provider', 'disabled') != 'disabled'
                      or config.get('drift', {}).get('enabled', False) or config.get('rollouts', {}).get('enabled', False)):
        raise ValueError('Free-plan preview requires preseeded secrets and disables AI, drift and Rollouts')
    database_auth = config.get('database_auth', 'password')
    if portfolio and database_auth!='iam':raise ValueError('Portfolio keeps IAM authentication')
    if database_auth not in {'password','iam'} or (free_plan and database_auth != 'password'):
        raise ValueError('Review an enterprise IAM profile separately from the cost-optimized preview')
    inference = config.get('inference', {'enabled':False})
    if type(inference.get('enabled')) is not bool:
        raise ValueError('inference.enabled must be boolean')
    if inference['enabled'] and (database_auth != 'iam' or config.get('ai',{}).get('provider','disabled') != 'disabled'):
        raise ValueError('Isolated worker requires IAM and external provider disabled')
    roles = config['roles']
    base_roles = set() if free_plan else {'infrastructure-service', 'finops-service'}
    if delivery == 'external-secrets':
        base_roles.add('secret-sync')
    if database_auth == 'iam':
        base_roles |= {'project-service','deployment-service','aiops-service','migrator'}
    if inference['enabled']:
        base_roles.add('inference')
    scheduled_drift = config.get('drift', {}).get('enabled', False)
    if type(scheduled_drift) is not bool:
        raise ValueError('drift.enabled must be boolean')
    if scheduled_drift:
        checked(role_pattern, roles.get('drift'), 'roles.drift')
    for name in base_roles:
        checked(role_pattern, roles[name], 'roles.' + name)
    if not free_plan:
        checked(role_pattern, config['provisioner_role_arn'], 'provisioner_role_arn')
    elif config.get('provisioner_role_arn') or roles:
        raise ValueError('Free-plan preview has no application AWS roles or tenant provisioning')
    ai = config.get('ai', {'provider': 'disabled'})
    if ai['provider'] not in {'disabled', 'bedrock'}:
        raise ValueError('Only disabled or explicitly configured Bedrock is supported')
    if ai['provider'] == 'bedrock':
        checked(role_pattern, roles['aiops-service'], 'roles.aiops-service')
        checked(r'[A-Za-z0-9.:/_-]+', ai['model'], 'ai.model')
        checked(r'[a-z0-9]{1,64}', ai.get('guardrail_id'), 'ai.guardrail_id')
        checked(r'[1-9][0-9]{0,7}', ai.get('guardrail_version'), 'ai.guardrail_version')
    if set(roles) != base_roles | ({'aiops-service'} if ai['provider'] == 'bedrock' else set()) | ({'drift'} if scheduled_drift else set()):
        raise ValueError('Unexpected workload role')
    if len(set(roles.values()) | {config['provisioner_role_arn']}) != len(roles) + 1:
        raise ValueError('Workload, sync and provisioner roles must be distinct')
    rollouts = config.get('rollouts', {'enabled': False})
    if not isinstance(rollouts['enabled'], bool):
        raise ValueError('rollouts.enabled must be a boolean')
    if rollouts['enabled']:
        checked(r'[a-z0-9][a-z0-9-]*', rollouts['analysis_template'], 'rollouts.analysis_template')
    reliability = config.get('reliability', {})
    minimum = reliability.get('min_replicas', 2)
    maximum = reliability.get('max_replicas', 4)
    cpu = reliability.get('cpu_utilization', 70)
    if free_plan and (minimum != 2 or maximum != 2):
        raise ValueError('Free-plan preview uses exactly two replicas; scale-out requires a new budget')
    if portfolio and (minimum!=1 or maximum!=1 or not scheduled_drift or not rollouts['enabled'] or ai['provider']!='disabled'):
        raise ValueError('Portfolio preserves drift/Rollouts and disables external AI; replicas are fixed at one')
    if any(type(v) is not int for v in (minimum, maximum, cpu)) or not ((1 if portfolio else 2) <= minimum <= maximum <= 10) or not (30 <= cpu <= 90):
        raise ValueError('Invalid reliability replica bounds or CPU target')
    database_ca = checked(r'[a-z0-9][a-z0-9.-]*', config.get('database_ca_configmap'), 'database_ca_configmap')
    bucket = checked(r'[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]', config['state_bucket'], 'state_bucket')
    storage = config['storage']
    checked(r'[a-z0-9][a-z0-9.-]*', storage['class'], 'storage.class')
    checked(r'[1-9][0-9]*(Gi|Ti)', storage['size'], 'storage.size')
    monitor_ns = checked(r'[a-z0-9][a-z0-9-]*', config['monitoring_namespace'], 'monitoring_namespace')
    monitoring_tls = config.get('monitoring_tls', {})
    ca_name = checked(r'[a-z0-9][a-z0-9.-]*', monitoring_tls.get('ca_configmap'), 'monitoring_tls.ca_configmap')
    prometheus_url, _ = monitoring_endpoint(monitoring_tls.get('prometheus_url'), 'prometheus', monitor_ns)
    grafana_url, _ = monitoring_endpoint(monitoring_tls.get('grafana_url'), 'grafana', monitor_ns)
    prometheus_port = monitoring_tls.get('prometheus_pod_port')
    grafana_port = monitoring_tls.get('grafana_pod_port')
    if any(type(port) is not int or not 1 <= port <= 65535 for port in (prometheus_port, grafana_port)):
        raise ValueError('Configure reviewed monitoring Service target pod TLS ports')
    ingress_ns = checked(r'[a-z0-9][a-z0-9-]*', config.get('ingress_namespace','unused-alb'), 'ingress_namespace')
    ingress_app = checked(r'[a-z0-9][a-z0-9-]*', config.get('ingress_app','unused-alb'), 'ingress_app')
    # ALB data-plane packets originate at ALB ENIs, never controller pods.
    public_origin = config.get('public_origin')
    if public_origin is not None:
        origin = urlsplit(public_origin)
        if (origin.scheme != 'https' or not origin.hostname or origin.username or origin.password
                or origin.path not in {'', '/'} or origin.query or origin.fragment):
            raise ValueError('Configure an HTTPS public_origin without a path')
    if 'alb_subnet_cidrs' in config and not public_origin:
        raise ValueError('ALB deployments require public_origin for authentication')
    alb_sources = []
    if 'alb_subnet_cidrs' in config:
        if not isinstance(config['alb_subnet_cidrs'], list) or not config['alb_subnet_cidrs']:
            raise ValueError('Required ALB source subnet CIDRs')
        for cidr in config['alb_subnet_cidrs']:
            network = ipaddress.ip_network(cidr, strict=True)
            if network.version != 4 or not network.is_private or network.prefixlen == 0:
                raise ValueError('ALB sources must be private IPv4 subnets')
            alb_sources.append({'ipBlock': {'cidr': str(network)}})
    if portfolio and public_origin != 'https://cloudforge.nadeemsufiyan.in':
        raise ValueError('Portfolio requires the exact approved public origin')
    transport = config.get('frontend_transport')
    if (portfolio or alb_sources) and transport is None:
        raise ValueError('AWS ALB profiles require a reviewed frontend TLS secret')
    if transport is not None:
        if not isinstance(transport, dict) or set(transport) != {'tls_secret'} or not alb_sources:
            raise ValueError('Bind private ALB source subnets and frontend TLS secret')
        checked(r'[a-z0-9][a-z0-9.-]*', transport['tls_secret'], 'frontend TLS secret')
    networks = {}
    for key in ('database', 'kubernetes_api', 'aws_https'):
        networks[key] = []
        if not config['egress_cidrs'][key]:
            raise ValueError('Required approved egress: ' + key)
        for cidr in config['egress_cidrs'][key]:
            network = ipaddress.ip_network(cidr, strict=True)
            if network.prefixlen == 0:
                raise ValueError('Unrestricted egress is not permitted')
            if database_auth == 'iam' and key == 'aws_https' and (network.prefixlen != network.max_prefixlen or not network.is_private or network.is_link_local or network.is_loopback):
                raise ValueError('IAM AWS egress requires exact private endpoint ENI host routes')
            networks[key].append({'ipBlock': {'cidr': str(network)}})
    docs = [d for d in yaml.safe_load_all((ROOT / 'deploy/kubernetes/cloudforge-secrets-example.yml').read_text())
            if d and d['kind'] != 'Secret']
    secret_keys = {}
    for d in list(docs):
        if d['kind'] == 'ServiceAccount':
            d['metadata'].pop('annotations', None)
            service = d['metadata']['name'].removeprefix('cloudforge-')
            if service in roles:
                d['metadata']['annotations'] = {'eks.amazonaws.com/role-arn': roles[service]}
            d['automountServiceAccountToken'] = service == 'deployment-service'
        if d['kind'] != 'Deployment':
            continue
        name = d['metadata']['name']
        spec = d['spec']['template']['spec']
        # IRSA admission injects its own projected token; no default API token needed.
        spec['automountServiceAccountToken'] = name == 'deployment-service'
        if image_pull_secret:
            spec['imagePullSecrets'] = [{'name': image_pull_secret}]
        d['spec']['template']['metadata'].pop('annotations', None)
        container = spec['containers'][0]
        container['image'] = checked(r'[a-z0-9][a-z0-9.:/_-]*@sha256:[0-9a-f]{64}', config['images'][name], 'images.' + name)
        container['imagePullPolicy'] = 'Always'
        container['securityContext'].update({'allowPrivilegeEscalation': False, 'capabilities': {'drop': ['ALL']}})
        spec['securityContext']['seccompProfile'] = {'type': 'RuntimeDefault'}
        spec['terminationGracePeriodSeconds'] = 120 if name == 'infrastructure-service' else 60
        # HPA owns scale after creation; reapplying a release must not reset it.
        d['spec'].pop('replicas', None)
        d['spec']['minReadySeconds'] = 10
        d['spec']['progressDeadlineSeconds'] = 600
        d['spec']['strategy'] = {'type': 'RollingUpdate', 'rollingUpdate': {'maxSurge': 0 if rollout_mode == 'serialized-no-surge' else 1, 'maxUnavailable': 1 if rollout_mode == 'serialized-no-surge' else 0}}
        spec['topologySpreadConstraints'] = [
            {'maxSkew': 1, 'minDomains': 1 if portfolio else 2, 'topologyKey': key, 'whenUnsatisfiable': 'DoNotSchedule',
             'labelSelector': {'matchLabels': {'app': name}}}
            for key in ('kubernetes.io/hostname', 'topology.kubernetes.io/zone')
        ]
        container['lifecycle'] = {'preStop': {'exec': {'command': ['/bin/sh', '-c', 'sleep 5']}}}
        if portfolio:
            if name=='aiops-service':
                container['resources']['requests']['memory']='512Mi'
                container['resources']['limits']['memory']='1Gi'
            if name=='infrastructure-service':
                container['resources']['requests']['memory']='512Mi'
                container['resources']['limits']['memory']='1536Mi'
            if name=='finops-service':
                container['args']=['uvicorn','app.main:app','--host','0.0.0.0','--port','8091','--limit-concurrency','4','--timeout-keep-alive','5','--timeout-graceful-shutdown','20']
        container['resources']['requests']['ephemeral-storage'] = '128Mi'
        container['resources']['limits']['ephemeral-storage'] = '4Gi'
        if name != 'frontend':
            container['readinessProbe']['httpGet']['path'] = '/ready'
            container['readinessProbe']['timeoutSeconds'] = 8 if name == 'finops-service' else 4
            if name == 'finops-service':
                container['readinessProbe']['periodSeconds'] = 10
        behavior = {
            'scaleUp': {'stabilizationWindowSeconds': 60, 'policies': [{'type': 'Pods', 'value': 1, 'periodSeconds': 60}]},
            'scaleDown': {'stabilizationWindowSeconds': 300, 'policies': [{'type': 'Pods', 'value': 1, 'periodSeconds': 60}]},
        }
        if name == 'infrastructure-service':
            # Terraform runs in synchronous HTTP requests. Never terminate those
            # pods automatically; planned drain/reconciliation remains required.
            behavior['scaleDown']['selectPolicy'] = 'Disabled'
            d['spec']['template']['metadata'].setdefault('annotations', {})['cluster-autoscaler.kubernetes.io/safe-to-evict'] = 'false'
        docs.extend([
            document('HorizontalPodAutoscaler', name, {
                'scaleTargetRef': {'apiVersion': 'apps/v1', 'kind': 'Deployment', 'name': name},
                'minReplicas': minimum, 'maxReplicas': maximum,
                'metrics': [{'type': 'Resource', 'resource': {'name': 'cpu', 'target': {'type': 'Utilization', 'averageUtilization': cpu}}}],
                'behavior': behavior,
            }, 'autoscaling/v2'),
            document('PodDisruptionBudget', name, {
                'maxUnavailable': 0 if name == 'infrastructure-service' and not portfolio else 1,
                'selector': {'matchLabels': {'app': name}},
            }, 'policy/v1'),
        ])
        if name != 'frontend':
            spec.setdefault('volumes', []).append({'name': 'database-ca', 'configMap': {'name': database_ca}})
            container.setdefault('volumeMounts', []).append({'name': 'database-ca', 'mountPath': '/etc/cloudforge/db-ca', 'readOnly': True})
        if name in {'project-service','infrastructure-service','deployment-service','aiops-service'}:
            for source in container.get('envFrom', []):
                if source.get('secretRef', {}).get('name') == 'cloudforge-postgres-credentials':
                    source['secretRef']['name'] = 'cloudforge-' + name.removesuffix('-service') + '-db'
        for env in container.get('env', []):
            if env['name'] in {'AWS_REGION', 'AWS_DEFAULT_REGION'}:
                env['value'] = region
            if 'secretKeyRef' in env.get('valueFrom', {}):
                ref = env['valueFrom']['secretKeyRef']
                secret_keys.setdefault(ref['name'], set()).add(ref['key'])
        for source in container.get('envFrom', []):
            name_ref = source['secretRef']['name']
            secret_keys.setdefault(name_ref, set())
        # All service connections use their actual ClusterIP Services.
        additional = {'AWS_STS_REGIONAL_ENDPOINTS': 'regional','AWS_EC2_METADATA_DISABLED':'true'}
        if portfolio:
            additional['DATABASE_MAX_CONNS']='2'
            if name=='aiops-service':additional['CLOUDFORGE_HTTP_MAX_CONCURRENCY']='4'
        if name != 'frontend':
            additional['DATABASE_AUTH_MODE'] = database_auth
            additional['AWS_REGION'] = region
        if free_plan:
            additional['AWS_EC2_METADATA_DISABLED'] = 'true'
        if free_plan and name == 'infrastructure-service':
            additional['TERRAFORM_READ_ONLY'] = 'true'
        if free_plan and name == 'finops-service':
            additional['CLOUDFORGE_AWS_BILLING_ENABLED'] = 'false'
        if name == 'frontend' and public_origin:
            additional['CLOUDFORGE_PUBLIC_ORIGIN'] = public_origin.rstrip('/')
        if name != 'frontend':
            additional['PGSSLROOTCERT'] = '/etc/cloudforge/db-ca/ca.crt'
        if name in {'project-service', 'deployment-service', 'infrastructure-service'}:
            additional['SHUTDOWN_TIMEOUT_SECONDS'] = '90' if name == 'infrastructure-service' else '20'
        if name in {'frontend', 'deployment-service', 'aiops-service', 'finops-service'}:
            additional['PROMETHEUS_URL'] = prometheus_url
            ca_file = '/etc/cloudforge/monitoring-ca/ca.crt'
            additional['NODE_EXTRA_CA_CERTS' if name == 'frontend' else 'SSL_CERT_FILE'] = ca_file
            spec.setdefault('volumes', []).append({'name': 'monitoring-ca', 'configMap': {'name': ca_name}})
            container.setdefault('volumeMounts', []).append({'name': 'monitoring-ca', 'mountPath': '/etc/cloudforge/monitoring-ca', 'readOnly': True})
        if name == 'deployment-service':
            additional['ARGO_ROLLOUTS_ENABLED'] = str(rollouts['enabled']).lower()
            if rollouts['enabled']:
                additional['ARGO_ANALYSIS_TEMPLATE'] = rollouts['analysis_template']
        if name == 'aiops-service':
            additional['DEPLOYMENT_SERVICE_URL'] = 'http://deployment-service:8082'
            additional['AI_PROVIDER'] = ai['provider']
            if ai['provider'] == 'bedrock':
                additional['AI_MODEL'] = ai['model']
                additional['AI_BEDROCK_GUARDRAIL_ID'] = ai['guardrail_id']
                additional['AI_BEDROCK_GUARDRAIL_VERSION'] = ai['guardrail_version']
        if name == 'frontend':
            additional['GRAFANA_URL'] = grafana_url
        container['env'] = [e for e in container.get('env', []) if e['name'] not in additional]
        container['env'] += [{'name': k, 'value': v} for k, v in additional.items()]
    # envFrom must be explicitly mapped, not unrestricted extraction of remote JSON.
    required = {'cloudforge-migration-db': {'DATABASE_URL'}, **{'cloudforge-' + name + '-db': {'DATABASE_URL'} for name in ['project','infrastructure','deployment','aiops']},
                'cloudforge-frontend-credentials': {'CLOUDFORGE_SESSION_SECRET'}}
    secret_keys = {name: keys | required.get(name, set()) for name, keys in secret_keys.items()}
    secret_keys['cloudforge-migration-db'] = {'DATABASE_URL'}
    if scheduled_drift: secret_keys['cloudforge-drift-db'] = {'DATABASE_URL'}
    if delivery == 'external-secrets':
        sa = document('ServiceAccount', 'cloudforge-secret-sync', {})
        sa.pop('spec')
        sa['automountServiceAccountToken'] = False
        sa['metadata']['annotations'] = {'eks.amazonaws.com/role-arn': roles['secret-sync']}
        docs += [sa, document('SecretStore', 'cloudforge', {'provider': {'aws': {
            'service': 'SecretsManager', 'region': region,
            'auth': {'jwt': {'serviceAccountRef': {'name': 'cloudforge-secret-sync'}}}}}}, 'external-secrets.io/v1')]
    secret_pattern = rf'arn:aws:secretsmanager:{region}:{account}:secret:[A-Za-z0-9/_+=.@-]+'
    if set(config['secrets']) != set(secret_keys):
        raise ValueError('secrets must map exactly the referenced Kubernetes Secret names')
    for name, keys in secret_keys.items():
        entry = config['secrets'][name]
        checked(secret_pattern, entry['arn'], 'secret ARN')
        if set(entry['properties']) != keys:
            raise ValueError('Secret property mapping mismatch for ' + name)
        data = []
        for key in sorted(keys):
            prop = checked(r'[A-Za-z0-9_-]+', entry['properties'][key], 'secret property')
            data.append({'secretKey': key, 'remoteRef': {'key': entry['arn'], 'property': prop}})
        docs.append(document('ExternalSecret', name, {'refreshInterval': '1h',
            'secretStoreRef': {'name': 'cloudforge', 'kind': 'SecretStore'},
            'target': {'name': name, 'creationPolicy': 'Owner', 'deletionPolicy': 'Retain'},
            'data': data}, 'external-secrets.io/v1'))
    if delivery == 'preseeded':
        reviewed_keys = config.get('preseeded_secret_keys', {})
        if set(reviewed_keys) != set(secret_keys) or any(
                not isinstance(reviewed_keys[name], list) or set(reviewed_keys[name]) != keys
                for name, keys in secret_keys.items()):
            raise ValueError('Review exact preseeded Secret names/keys before rendering')
        docs = [d for d in docs if d['kind'] not in {'SecretStore', 'ExternalSecret'}
                and not (d['kind'] == 'ServiceAccount' and d['metadata']['name'] == 'cloudforge-secret-sync')]
    migration_sa = document('ServiceAccount', 'cloudforge-migrator', {})
    migration_sa.pop('spec')
    migration_sa['automountServiceAccountToken'] = False
    if database_auth == 'iam':
        migration_sa['metadata']['annotations'] = {'eks.amazonaws.com/role-arn':roles['migrator']}
    docs.append(migration_sa)
    grants = {'apiVersion': 'v1', 'kind': 'ConfigMap', 'metadata': {'name': 'cloudforge-database-grants', 'namespace': 'cloudforge'},
              'data': {'runtime.sql': (ROOT / 'deploy/postgres/002_runtime_grants.sql').read_text()}}
    docs.append(grants)
    workloads = {d['metadata']['name']: d for d in docs if d['kind'] == 'Deployment'}
    grant_code = "import os,psycopg\nfrom app.service_identity import production_database\ndsn=os.environ['DATABASE_URL']\nproduction_database(dsn,'cf_migrator')\nfrom app.rds_auth import connect\nwith connect(dsn,'cf_migrator') as c:\n c.execute(open('/database-grants/runtime.sql').read(),prepare=False)\n"
    for wave, name in enumerate(['project-service','infrastructure-service','deployment-service','aiops-service','database-grants']):
        source = workloads['aiops-service' if name == 'database-grants' else name]['spec']['template']['spec']
        original = source['containers'][0]
        container = {key: copy.deepcopy(original[key]) for key in ['name','image','imagePullPolicy','resources','securityContext']}
        if 'migration_images' in config:
            migration_name = 'aiops-service' if name == 'database-grants' else name
            container['image'] = checked(r'[a-z0-9][a-z0-9.:/_-]*@sha256:[0-9a-f]{64}', config['migration_images'][migration_name], 'migration_images.' + migration_name)
        container['name'] = 'migrate'
        container['args'] = ['migrate']
        if name == 'aiops-service':
            container['command'] = ['python','-m','app.database']; container.pop('args')
        if name == 'database-grants':
            container['command'] = ['python','-c',grant_code]; container.pop('args')
        container['env'] = [{'name':'DATABASE_MAX_CONNS','value':'2' if portfolio else '10'},{'name':'DATABASE_AUTH_MODE','value':database_auth},{'name':'AWS_REGION','value':region},{'name':'AWS_STS_REGIONAL_ENDPOINTS','value':'regional'},{'name':'AWS_EC2_METADATA_DISABLED','value':'true'}, {'name':'APP_ENV','value':'production'}, {'name':'PGSSLROOTCERT','value':'/etc/cloudforge/db-ca/ca.crt'},
                            {'name':'PYTHONDONTWRITEBYTECODE','value':'1'}, {'name':'TMPDIR','value':'/var/run/cloudforge'}, {'name':'TERRAFORM_READ_ONLY','value':'true'}]
        container['envFrom'] = [{'secretRef': {'name':'cloudforge-migration-db'}}]
        container['volumeMounts'] = [{'name':'database-ca','mountPath':'/etc/cloudforge/db-ca','readOnly':True}, {'name':'tmp','mountPath':'/var/run/cloudforge'}]
        volumes = [{'name':'database-ca','configMap':{'name':database_ca}}, {'name':'tmp','emptyDir':{'sizeLimit':'128Mi'}}]
        if name == 'database-grants':
            volumes.append({'name':'grants','configMap':{'name':'cloudforge-database-grants'}})
            container['volumeMounts'].append({'name':'grants','mountPath':'/database-grants','readOnly':True})
        pod = {'serviceAccountName':'cloudforge-migrator','automountServiceAccountToken':False,
               'restartPolicy':'Never','terminationGracePeriodSeconds':30,'securityContext':copy.deepcopy(source['securityContext']),
               'containers':[container],'volumes':volumes}
        if image_pull_secret:
            pod['imagePullSecrets'] = [{'name': image_pull_secret}]
        job = document('Job','cloudforge-'+name+'-migrate',{'backoffLimit':0,'activeDeadlineSeconds':300,
                        'template':{'metadata':{'labels':{'cloudforge.ai/component':'database-migration'}},'spec':pod}},'batch/v1')
        job['metadata']['annotations'] = {'argocd.argoproj.io/hook':'Sync','argocd.argoproj.io/sync-wave':str(wave-5),
            'argocd.argoproj.io/hook-delete-policy':'HookSucceeded,BeforeHookCreation'}
        docs.append(job)
    for item in docs:
        if item['kind'] in {'SecretStore','ExternalSecret','SecretProviderClass','ServiceAccount','ConfigMap','NetworkPolicy'}:
            item['metadata'].setdefault('annotations',{})['argocd.argoproj.io/sync-wave']='-10'
        if item['kind']=='Deployment':
            item['metadata'].setdefault('annotations',{})['argocd.argoproj.io/sync-wave']='0'
    cm = {'apiVersion': 'v1', 'kind': 'ConfigMap', 'metadata': {'name': 'cloudforge-terraform', 'namespace': 'cloudforge'},
          'data': {'TERRAFORM_STATE_BUCKET': bucket, 'TERRAFORM_STATE_REGION': region,
                   'TERRAFORM_PROVISIONER_ROLE_ARN': config.get('provisioner_role_arn', '')}}
    if config.get('state_kms_key_arn'):
        cm['data']['TERRAFORM_STATE_KMS_KEY_ARN']=checked(r'arn:aws:kms:'+region+':'+account+r':key/[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}',config['state_kms_key_arn'],'state CMK')
    if config.get('state_kms_key_arn'):
        for item in docs:
            if item['kind']=='Deployment' and item['metadata']['name']=='infrastructure-service':
                item['spec']['template']['spec']['containers'][0]['env'].append({'name':'TERRAFORM_STATE_KMS_KEY_ARN','valueFrom':{'configMapKeyRef':{'name':'cloudforge-terraform','key':'TERRAFORM_STATE_KMS_KEY_ARN'}}})
    docs += [cm, document('PersistentVolumeClaim', 'cloudforge-terraform-workspaces', {
        'accessModes': ['ReadWriteMany'], 'storageClassName': storage['class'],
        'resources': {'requests': {'storage': storage['size']}}})]
    docs += list(yaml.safe_load_all((ROOT / 'deploy/kubernetes/services.yml').read_text()))
    def policy(name, selector, ingress=None, egress=None):
        spec = {'podSelector': selector, 'policyTypes': []}
        for direction, rules in [('Ingress', ingress), ('Egress', egress)]:
            if rules is not None:
                spec['policyTypes'].append(direction)
                spec[direction.lower()] = rules
        docs.append(document('NetworkPolicy', name, spec, 'networking.k8s.io/v1'))
    policy('database-migrations-egress', {'matchLabels': {'cloudforge.ai/component':'database-migration'}}, egress=[{'to': networks['database'], 'ports':[tcp(5432)]}]+([{'to':networks['aws_https'],'ports':[tcp(443)]}] if database_auth == 'iam' else []))
    policy('default-deny', {}, [], [])
    dns = {'namespaceSelector': {'matchLabels': {'kubernetes.io/metadata.name': 'kube-system'}},
           'podSelector': {'matchLabels': {'k8s-app': 'kube-dns'}}}
    policy('dns', {}, egress=[{'to': [dns], 'ports': [tcp(53), {'protocol': 'UDP', 'port': 53}]}])
    for name, port in PORTS.items():
        sources = [peer('frontend')] if name != 'frontend' else (alb_sources or [peer(ingress_app, ingress_ns)])
        if name == 'deployment-service':
            sources += [peer('aiops-service'), peer('prometheus', monitor_ns)]
        if name == 'aiops-service':
            sources += [peer('alertmanager', monitor_ns)]
        policy(name + '-ingress', {'matchLabels': {'app': name}}, ingress=[{'from': sources, 'ports': [tcp(30443 if name == 'frontend' and transport else port)]}])
        egress = []
        if name == 'frontend':
            egress += [{'to': [peer(service)], 'ports': [tcp(p)]} for service, p in PORTS.items() if service != name]
        if name == 'aiops-service':
            egress += [{'to': [peer('deployment-service')], 'ports': [tcp(8082)]}]
        if name in {'frontend', 'deployment-service', 'aiops-service', 'finops-service'}:
            egress += [{'to': [peer('prometheus', monitor_ns)], 'ports': [tcp(prometheus_port)]}]
        if name == 'frontend':
            egress += [{'to': [peer('grafana', monitor_ns)], 'ports': [tcp(grafana_port)]}]
        if name != 'frontend':
            egress += [{'to': networks['database'], 'ports': [tcp(5432)]}]
        if name in {'infrastructure-service', 'finops-service', 'aiops-service'} or (database_auth == 'iam' and name != 'frontend'):
            egress += [{'to': networks['aws_https'], 'ports': [tcp(443)]}]
        if name == 'deployment-service':
            egress += [{'to': networks['kubernetes_api'], 'ports': [tcp(443)]}]
        policy(name + '-egress', {'matchLabels': {'app': name}}, egress=egress)
    if scheduled_drift:
        sa = document('ServiceAccount','cloudforge-drift',{})
        sa.pop('spec');sa['automountServiceAccountToken']=False
        sa['metadata']['annotations']={'eks.amazonaws.com/role-arn':roles['drift']}
        docs.append(sa)
        original=workloads['infrastructure-service']['spec']['template']['spec']
        source=original['containers'][0]
        container={key:copy.deepcopy(source[key]) for key in ['name','image','imagePullPolicy','resources','securityContext']}
        container['name']='drift';container['args']=['drift-scan']
        container['envFrom']=[{'secretRef':{'name':'cloudforge-drift-db'}}]
        container['env']=[{'name':key,'value':value} for key,value in {
            'DATABASE_MAX_CONNS':'2' if portfolio else '10','DATABASE_AUTH_MODE':database_auth,'APP_ENV':'production','TERRAFORM_READ_ONLY':'true','AWS_REGION':region,'AWS_DEFAULT_REGION':region,
            'AWS_STS_REGIONAL_ENDPOINTS':'regional','AWS_EC2_METADATA_DISABLED':'true','CLOUDFORGE_DRIFT_ROLE_ARN':roles['drift'],'TERRAFORM_STATE_BUCKET':bucket,'TERRAFORM_STATE_REGION':region,
            'PGSSLROOTCERT':'/etc/cloudforge/db-ca/ca.crt','TERRAFORM_WORKSPACE_ROOT':'/var/lib/cloudforge/terraform','TMPDIR':'/var/lib/cloudforge'}.items()]
        container['volumeMounts']=[{'name':'database-ca','mountPath':'/etc/cloudforge/db-ca','readOnly':True},{'name':'tmp','mountPath':'/var/lib/cloudforge'}]
        pod={'serviceAccountName':'cloudforge-drift','automountServiceAccountToken':False,'restartPolicy':'Never',
             'terminationGracePeriodSeconds':15,'securityContext':copy.deepcopy(original['securityContext']),
             'containers':[container],'volumes':[{'name':'database-ca','configMap':{'name':database_ca}}, {'name':'tmp','emptyDir':{'sizeLimit':'2Gi'}}]}
        if image_pull_secret:
            pod['imagePullSecrets'] = [{'name': image_pull_secret}]
        docs.append(document('CronJob','cloudforge-drift',{'schedule':'0 * * * *','concurrencyPolicy':'Forbid',
            'startingDeadlineSeconds':300,'successfulJobsHistoryLimit':1,'failedJobsHistoryLimit':1,
            'jobTemplate':{'spec':{'backoffLimit':0,'activeDeadlineSeconds':120,'ttlSecondsAfterFinished':7200,
                'template':{'metadata':{'labels':{'cloudforge.ai/component':'scheduled-drift'}},'spec':pod}}}},'batch/v1'))
        policy('drift-reader-egress',{'matchLabels':{'cloudforge.ai/component':'scheduled-drift'}},egress=[
            {'to':networks['database'],'ports':[tcp(5432)]},{'to':networks['aws_https'],'ports':[tcp(443)]}])
    if portfolio:
        # Argo waits for each application wave to become Healthy before the next.
        # Plain kubectl apply does NOT serialize this and remains disallowed for release.
        for item in docs:
            if item['kind']=='Deployment' and item['metadata']['name'] in PORTS:
                item['metadata'].setdefault('annotations',{})['argocd.argoproj.io/sync-wave']=str(10+10*list(PORTS).index(item['metadata']['name']))
    if transport:
        configure_frontend_transport(docs,transport)
    if portfolio:
        configure_portfolio_egress(config,docs)
    if inference['enabled']:
        docs += render_inference(config,docs,roles,networks,region,account,database_ca)
    if config.get('free_plan_preflight') is not None:
        configure_free_plan_preflight(docs,config['free_plan_preflight'])
    if config.get('workload_tls') is not None:
        inputs=config['workload_tls']
        if not isinstance(inputs,dict) or 'monitoring' not in inputs or inputs['monitoring'].get('namespace')!=monitor_ns:
            raise ValueError('Consolidated workload TLS requires the existing monitoring namespace/identity bindings')
        import runpy
        docs=runpy.run_path(str(ROOT/'scripts/integrate-workload-tls.py'))['integrate'](docs,inputs)
    for item in docs:
        if item['kind'] in {'SecretStore','ExternalSecret','SecretProviderClass','ServiceAccount','ConfigMap','NetworkPolicy'}:
            item['metadata'].setdefault('annotations',{})['argocd.argoproj.io/sync-wave']='-10'
    return docs


def configure_frontend_transport(docs,transport):
    for item in docs:
        if item['metadata']['name']!='frontend':continue
        if item['kind']=='Service':
            item['spec'].update(type='NodePort',externalTrafficPolicy='Local')
            item['spec']['ports']=[{'name':'https','port':30443,'targetPort':30443,'nodePort':30443,'protocol':'TCP'}]
        if item['kind']=='Deployment':
            pod=item['spec']['template']['spec'];app=pod['containers'][0]
            app['lifecycle']['preStop']['exec']['command']=['/bin/sh','-c','sleep 10']
            app['env']=[e for e in app['env'] if e['name']!='HOSTNAME']+[{'name':'HOSTNAME','value':'127.0.0.1'}]
            pod['volumes'].append({'name':'frontend-tls','secret':{'secretName':transport['tls_secret'],'defaultMode':288}})
            # Same immutable frontend image: no tenth release image or unaudited proxy download.
            pod['containers'].append({'name':'frontend-tls','image':app['image'],'imagePullPolicy':'Always',
                'command':['node','/app/tls-relay.mjs'],
                'env':[{'name':'CLOUDFORGE_FRONTEND_POD_IP','valueFrom':{'fieldRef':{'fieldPath':'status.podIP'}}}],'ports':[{'name':'https','containerPort':30443}],
                'securityContext':{'runAsNonRoot':True,'runAsUser':1001,'runAsGroup':1001,'readOnlyRootFilesystem':True,'allowPrivilegeEscalation':False,'capabilities':{'drop':['ALL']}},
                'resources':{'requests':{'cpu':'50m','memory':'64Mi','ephemeral-storage':'1Mi'},'limits':{'cpu':'250m','memory':'128Mi','ephemeral-storage':'8Mi'}},
                'volumeMounts':[{'name':'frontend-tls','mountPath':'/etc/cloudforge/frontend-tls','readOnly':True}],
                'lifecycle':{'preStop':{'exec':{'command':['/bin/sh','-c','sleep 10']}}}})
            for container in pod['containers']:
                for name in ['startupProbe','readinessProbe','livenessProbe']:
                    container[name]={'httpGet':{'scheme':'HTTPS','port':30443,'path':'/login'},'timeoutSeconds':3,'periodSeconds':5,'failureThreshold':60 if name=='startupProbe' else 3}


def configure_portfolio_egress(config,docs):
    """Reference a separately approved authenticated HTTPS proxy; never create open egress."""
    inputs=config.get('portfolio_egress',{})
    if set(inputs)!={'proxy_secrets','ca_configmap','api_server_host'} or set(inputs['proxy_secrets'])!={'infrastructure-service','finops-service','drift'}:
        raise ValueError('Bind the three distinct authenticated proxy secrets, public trust bundle and private API host')
    secrets=inputs['proxy_secrets']
    if len(set(secrets.values()))!=3:raise ValueError('Proxy principals must remain separate')
    for value in [*secrets.values(),inputs['ca_configmap']]:checked(r'[a-z0-9][a-z0-9.-]*',value,'proxy reference')
    api=checked(r'[a-zA-Z0-9.-]+',inputs['api_server_host'],'private API host')
    bypass=','.join(['localhost','127.0.0.1','.svc','.svc.cluster.local',api,
        'project-service','infrastructure-service','deployment-service','aiops-service','finops-service','frontend',
        'sts.'+config['region']+'.amazonaws.com'])
    def bind(pod,principal):
        container=pod['containers'][0]
        container['env'] += [{'name':'HTTPS_PROXY','valueFrom':{'secretKeyRef':{'name':secrets[principal],'key':'HTTPS_PROXY'}}},
                            {'name':'NO_PROXY','value':bypass},
                            {'name':'AWS_PROXY_CA_BUNDLE','value':'/etc/cloudforge/proxy-ca/ca.crt'},
                            {'name':'AWS_CA_BUNDLE','value':'/etc/cloudforge/proxy-ca/ca.crt'},
                            {'name':'SSL_CERT_DIR','value':'/etc/ssl/certs:/etc/cloudforge/proxy-ca'},
                            {'name':'CLOUDFORGE_DEPLOYMENT_PROFILE','value':'portfolio'},
                            {'name':'CLOUDFORGE_PROXY_PRINCIPAL','value':principal}]
        container.setdefault('volumeMounts',[]).append({'name':'proxy-ca','mountPath':'/etc/cloudforge/proxy-ca','readOnly':True})
        pod.setdefault('volumes',[]).append({'name':'proxy-ca','configMap':{'name':inputs['ca_configmap'],'defaultMode':292}})
    for item in docs:
        name=item['metadata']['name']
        if item['kind']=='Deployment' and name in {'infrastructure-service','finops-service'}:
            bind(item['spec']['template']['spec'],name)
        if item['kind']=='CronJob' and name=='cloudforge-drift':bind(item['spec']['jobTemplate']['spec']['template']['spec'],'drift')
        if item['kind']=='NetworkPolicy' and name in {'infrastructure-service-egress','finops-service-egress','drift-reader-egress'}:
            item['spec']['egress'].append({'to':[peer('cloudforge-egress')],'ports':[tcp(8443)]})
    # Proxy itself is NOT fabricated/deployed here. Its image, authenticated ACLs,
    # TLS server and containerd/node bootstrap integration require independent evidence.


def render_inference(config,docs,roles,networks,region,account,database_ca):
    """Bind the isolated overlay without enabling providers or broad public egress."""
    settings=config['inference']
    expected={'enabled','auth_secret_arn','tls_secret_arn','inference_ca_configmap','ledger_host','ledger_database'}
    if set(settings)!=expected:
        raise ValueError('Exact inference identity/TLS/ledger bindings required')
    arn_pattern=rf'arn:aws:secretsmanager:{region}:{account}:secret:[A-Za-z0-9/_+=.@-]+'
    auth=checked(arn_pattern,settings['auth_secret_arn'],'inference.auth_secret_arn')
    tls=checked(arn_pattern,settings['tls_secret_arn'],'inference.tls_secret_arn')
    if auth==tls:raise ValueError('Request key and TLS secrets must be distinct')
    ca=checked(r'[a-z0-9][a-z0-9.-]*',settings['inference_ca_configmap'],'inference CA')
    host=checked(rf'[a-z0-9.-]+\.{re.escape(region)}\.rds\.amazonaws\.com',settings['ledger_host'],'inference RDS hostname')
    database=checked(r'[A-Za-z][A-Za-z0-9_]{0,62}',settings['ledger_database'],'inference database')
    image=checked(r'[a-z0-9][a-z0-9.:/_-]*@sha256:[0-9a-f]{64}',config.get('inference_image'),'inference image digest')
    worker=list(yaml.safe_load_all((ROOT/'deploy/kubernetes/inference/workload.yaml').read_text()))
    for item in worker:
        if item['kind']=='ServiceAccount':
            item['metadata']['annotations']={'eks.amazonaws.com/role-arn':roles['inference']}
        if item['kind']=='Deployment':
            pod=item['spec']['template']['spec'];container=pod['containers'][0];container['image']=image
            values={'AI_PROVIDER':'disabled','AI_MODEL':'','DATABASE_AUTH_MODE':'iam',
                'AWS_REGION':region,'AWS_ROLE_ARN':roles['inference'],'AWS_STS_REGIONAL_ENDPOINTS':'regional',
                'AI_LEDGER_HOST':host,'AI_LEDGER_DATABASE':database}
            container['env']=[entry for entry in container['env'] if entry['name'] not in values and entry['name']!='AI_GEMINI_SECRET_ARN']
            container['env'] += [{'name':key,'value':value} for key,value in values.items()]
            for volume in pod['volumes']:
                if volume['name']=='db-ca':volume['configMap']['name']=database_ca
            if config.get('image_pull_secret'):pod['imagePullSecrets']=[{'name':config['image_pull_secret']}]
        if item['kind']=='NetworkPolicy':
            item['spec']['egress'] += [{'to':networks['database'],'ports':[tcp(5432)]},
                                      {'to':networks['aws_https'],'ports':[tcp(443)]}]
    providers=list(yaml.safe_load_all((ROOT/'deploy/kubernetes/inference/secret-providers.yaml').read_text()))
    providers[0]['spec']['parameters']['objects']=providers[0]['spec']['parameters']['objects'].replace('REPLACE_WITH_EXACT_INTERNAL_AUTH_SECRET_ARN',auth)
    providers[1]['spec']['parameters']['objects']=providers[1]['spec']['parameters']['objects'].replace('REPLACE_WITH_EXACT_TLS_SECRET_ARN',tls)
    aiops=next(item for item in docs if item['kind']=='Deployment' and item['metadata']['name']=='aiops-service')
    pod=aiops['spec']['template']['spec'];container=pod['containers'][0]
    pod['securityContext'].update(runAsUser=10001,runAsGroup=10001,fsGroup=10001)
    container['securityContext'].update(runAsUser=10001,runAsGroup=10001,runAsNonRoot=True)
    container['env'] += [{'name':'AI_INTERNAL_KEY_FILE','value':'/var/run/inference-auth/request-key'},
                         {'name':'AI_INFERENCE_CA_FILE','value':'/etc/cloudforge/inference-ca/ca.crt'}]
    container.setdefault('volumeMounts',[]).extend([
        {'name':'inference-auth','mountPath':'/var/run/inference-auth','readOnly':True},
        {'name':'inference-ca','mountPath':'/etc/cloudforge/inference-ca','readOnly':True}])
    pod.setdefault('volumes',[]).extend([
        {'name':'inference-auth','csi':{'driver':'secrets-store.csi.k8s.io','readOnly':True,'volumeAttributes':{'secretProviderClass':'ai-inference-auth'}}},
        {'name':'inference-ca','configMap':{'name':ca,'defaultMode':292}}])
    network=next(item for item in docs if item['kind']=='NetworkPolicy' and item['metadata']['name']=='aiops-service-egress')
    network['spec']['egress'].append({'to':[peer('ai-inference')],'ports':[tcp(8443)]})
    if 'REPLACE_' in yaml.safe_dump_all(worker+providers):
        raise ValueError('Inference overlay contains unresolved bindings')
    return worker+providers



def configure_free_plan_preflight(docs, inputs):
    """Mount independently signed eligibility-only evidence; never issue approval."""
    if set(inputs)!={'receipt_secret','authority_configmap','authority_key_sha256','account_id'}:
        raise ValueError('Exact protected Free Plan preflight references required')
    for key in ['receipt_secret','authority_configmap']:checked(r'[a-z0-9][a-z0-9-]*',inputs[key],key)
    checked(r'[0-9a-f]{64}',inputs['authority_key_sha256'],'authority key hash')
    checked(r'[0-9]{12}',inputs['account_id'],'Free Plan account')
    for doc in docs:
        if doc['kind']!='Deployment' or doc['metadata']['name']!='infrastructure-service':continue
        pod=doc['spec']['template']['spec'];app=pod['containers'][0]
        pod.setdefault('volumes',[]).extend([{'name':'free-plan-receipt','secret':{'secretName':inputs['receipt_secret'],'defaultMode':288}},{'name':'free-plan-authority','configMap':{'name':inputs['authority_configmap']}}])
        app.setdefault('volumeMounts',[]).extend([{'name':'free-plan-receipt','mountPath':'/etc/free-plan/receipt','readOnly':True},{'name':'free-plan-authority','mountPath':'/etc/free-plan/authority','readOnly':True}])
        values={'CLOUDFORGE_FREE_PLAN_RECEIPT_FILE':'/etc/free-plan/receipt/eligibility.json','CLOUDFORGE_FREE_PLAN_PUBLIC_KEY_FILE':'/etc/free-plan/authority/public.pem','CLOUDFORGE_FREE_PLAN_PUBLIC_KEY_SHA256':inputs['authority_key_sha256'],'CLOUDFORGE_FREE_PLAN_ACCOUNT_ID':inputs['account_id']}
        app['env']=[e for e in app.get('env',[]) if e['name'] not in values]+[{'name':k,'value':v} for k,v in values.items()]


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', required=True, type=Path)
    args = parser.parse_args()
    try:
        result = render(json.loads(args.config.read_text()))
    except (ValueError, KeyError, TypeError) as exc:
        parser.exit(2, 'Deployment inputs invalid; check required fields and formats.\n')
    print(yaml.safe_dump_all(result, sort_keys=False), end='')
