"""Offline deployment rendering: fixtures are synthetic, never deployment inputs."""
import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('render_kubernetes', ROOT / 'scripts/render-kubernetes.py')
renderer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(renderer)


@pytest.fixture
def config():
    c = json.loads((ROOT / 'deploy/kubernetes/deployment-inputs.example.json').read_text())
    c.update(account_id='123456789012', region='eu-west-1',
             state_bucket='fixture-private-state',
             provisioner_role_arn='arn:aws:iam::123456789012:role/fixture-provisioner',
             monitoring_namespace='monitoring', ingress_namespace='ingress', ingress_app='gateway')
    c['database_ca_configmap'] = 'fixture-db-ca'
    c['monitoring_tls'] = {'prometheus_url':'https://prometheus.monitoring.svc:9090', 'grafana_url':'https://grafana.monitoring.svc:3000', 'ca_configmap':'fixture-monitoring-ca', 'prometheus_pod_port':9090, 'grafana_pod_port':3000}
    c['storage'] = {'class': 'fixture-rwx', 'size': '10Gi'}
    c['images'] = {name: 'example.invalid/' + name + '@sha256:' + 'a' * 64 for name in c['images']}
    c['roles'] = {name: 'arn:aws:iam::123456789012:role/fixture-' + name for name in c['roles']}
    c['egress_cidrs'] = {'database': ['192.0.2.1/32'], 'kubernetes_api': ['192.0.2.2/32'], 'aws_https': ['192.0.2.3/32']}
    for name, entry in c['secrets'].items():
        entry['arn'] = 'arn:aws:secretsmanager:eu-west-1:123456789012:secret:fixture-' + name + '-Abcdef'
    return c


def test_all_services_probes_and_secret_references_resolve(config):
    docs = renderer.render(config)
    by_kind = lambda kind: {d['metadata']['name']: d for d in docs if d['kind'] == kind}
    services, secrets = by_kind('Service'), by_kind('ExternalSecret')
    assert len(services) == 6
    assert not by_kind('Secret')
    for name, dep in by_kind('Deployment').items():
        pod = dep['spec']['template']['spec']
        container = pod['containers'][0]
        assert services[name]['spec']['selector'] == dep['spec']['selector']['matchLabels']
        assert services[name]['spec']['type'] == 'ClusterIP'
        for probe in ['startupProbe', 'readinessProbe', 'livenessProbe']:
            assert container[probe].get('httpGet', container[probe].get('tcpSocket'))['port'] == renderer.PORTS[name]
        assert '@sha256:' in container['image']
        assert container['securityContext']['allowPrivilegeEscalation'] is False
        assert pod['automountServiceAccountToken'] == (name == 'deployment-service')
        for env in container.get('env', []):
            ref = env.get('valueFrom', {}).get('secretKeyRef')
            if ref:
                assert ref['key'] in {entry['secretKey'] for entry in secrets[ref['name']]['spec']['data']}
        for source in container.get('envFrom', []):
            assert source['secretRef']['name'] in secrets
    infra_env = by_kind('Deployment')['infrastructure-service']['spec']['template']['spec']['containers'][0]['env']
    assert {'name': 'TERRAFORM_READ_ONLY', 'value': 'true'} in infra_env
    store = by_kind('SecretStore')['cloudforge']['spec']['provider']['aws']
    assert store['auth'] == {'jwt': {'serviceAccountRef': {'name': 'cloudforge-secret-sync'}}}
    assert all(d['apiVersion'] == 'external-secrets.io/v1' for d in secrets.values())
    for secret in secrets.values():
        assert secret['spec']['target']['deletionPolicy'] == 'Retain'
        assert 'dataFrom' not in secret['spec']
    pvc = by_kind('PersistentVolumeClaim')['cloudforge-terraform-workspaces']['spec']
    assert pvc['accessModes'] == ['ReadWriteMany']
    assert pvc['storageClassName'] == config['storage']['class']


@pytest.mark.parametrize('field,value', [
    ('image', 'example.invalid/frontend:prod'),
    ('image', 'example.invalid/frontend@sha256:short'),
    ('role', 'arn:aws:iam::999999999999:role/foreign'),
    ('secret', 'arn:aws:secretsmanager:us-east-1:123456789012:secret:wrong'),
    ('secret', 'arn:aws:secretsmanager:eu-west-1:123456789012:secret:*'),
    ('storage', None), ('egress', ['0.0.0.0/0']), ('egress', []),
])
def test_invalid_external_inputs_fail_closed(config, field, value):
    if field == 'image': config['images']['frontend'] = value
    if field == 'role': config['roles']['infrastructure-service'] = value
    if field == 'secret': config['secrets']['cloudforge-frontend-project']['arn'] = value
    if field == 'storage': config['storage']['class'] = value
    if field == 'egress': config['egress_cidrs']['aws_https'] = value
    with pytest.raises(ValueError): renderer.render(config)


def test_networks_do_not_grant_developers_direct_backend_access(config):
    docs = renderer.render(config)
    policies = {d['metadata']['name']: d['spec'] for d in docs if d['kind'] == 'NetworkPolicy'}
    assert policies['default-deny'] == {'podSelector': {}, 'policyTypes': ['Ingress', 'Egress'], 'ingress': [], 'egress': []}
    assert policies['infrastructure-service-ingress']['ingress'][0]['from'] == [renderer.peer('frontend')]
    assert policies['frontend-ingress']['ingress'][0]['from'] == [renderer.peer('gateway', 'ingress')]
    assert not any('ipBlock' in peer for rule in policies['frontend-egress']['egress'] for peer in rule['to'])
    api_rules = policies['deployment-service-egress']['egress']
    assert {'to': [{'ipBlock': {'cidr': '192.0.2.2/32'}}], 'ports': [renderer.tcp(443)]} in api_rules
    assert not any(rule.get('ports') == [renderer.tcp(443)] for rule in policies['frontend-egress']['egress'])


def test_secret_mapping_is_exact_and_no_raw_values_can_be_rendered(config):
    bad = copy.deepcopy(config)
    bad['secrets']['cloudforge-project-db']['properties']['EXTRA_ADMIN_PASSWORD'] = 'password'
    with pytest.raises(ValueError): renderer.render(bad)
    bad = copy.deepcopy(config)
    del bad['secrets']['cloudforge-finops-audit-db']
    with pytest.raises(ValueError): renderer.render(bad)


def test_unconfigured_template_produces_no_partial_manifest():
    result = subprocess.run([sys.executable, str(ROOT / 'scripts/render-kubernetes.py'), '--config',
                             str(ROOT / 'deploy/kubernetes/deployment-inputs.example.json')], capture_output=True, text=True)
    assert result.returncode == 2
    assert result.stdout == ''
    assert 'invalid' in result.stderr


def test_bedrock_requires_explicit_identity_and_model(config):
    config['ai'] = {'provider': 'bedrock', 'model': 'fixture.model', 'guardrail_id':'fixture123', 'guardrail_version':'1'}
    with pytest.raises(KeyError): renderer.render(config)
    config['roles']['aiops-service'] = 'arn:aws:iam::123456789012:role/fixture-aiops'
    docs = renderer.render(config)
    aiops = next(d for d in docs if d['kind'] == 'Deployment' and d['metadata']['name'] == 'aiops-service')
    env = aiops['spec']['template']['spec']['containers'][0]['env']
    assert {'name': 'AI_PROVIDER', 'value': 'bedrock'} in env
    assert {'name': 'AI_MODEL', 'value': 'fixture.model'} in env


def test_roles_cannot_share_privileges(config):
    config['roles']['secret-sync'] = config['roles']['infrastructure-service']
    with pytest.raises(ValueError): renderer.render(config)


def test_finops_keeps_bounded_monitoring_access(config):
    docs = renderer.render(config)
    policy = next(d for d in docs if d['kind'] == 'NetworkPolicy' and d['metadata']['name'] == 'finops-service-egress')
    assert {'to': [renderer.peer('prometheus', 'monitoring')], 'ports': [renderer.tcp(9090)]} in policy['spec']['egress']


def test_progressive_delivery_is_an_explicit_configured_opt_in(config):
    config['rollouts'] = {'enabled': True, 'analysis_template': 'cloudforge-release-health'}
    docs = renderer.render(config)
    worker = next(d for d in docs if d['kind'] == 'Deployment' and d['metadata']['name'] == 'deployment-service')
    env = worker['spec']['template']['spec']['containers'][0]['env']
    assert {'name': 'ARGO_ROLLOUTS_ENABLED', 'value': 'true'} in env
    assert {'name': 'ARGO_ANALYSIS_TEMPLATE', 'value': 'cloudforge-release-health'} in env
    config['rollouts']['analysis_template'] = None
    with pytest.raises(ValueError): renderer.render(config)


def test_hpa_disruption_topology_and_shutdown_are_coherent(config):
    docs = renderer.render(config)
    by_kind = lambda kind: {d['metadata']['name']: d for d in docs if d['kind'] == kind}
    deployments, hpas, budgets = by_kind('Deployment'), by_kind('HorizontalPodAutoscaler'), by_kind('PodDisruptionBudget')
    assert len(deployments) == len(hpas) == len(budgets) == 6
    for name, deployment in deployments.items():
        pod = deployment['spec']['template']['spec']
        container = pod['containers'][0]
        assert 'replicas' not in deployment['spec']  # No conflict with an existing HPA's scale.
        hpa = hpas[name]['spec']
        assert hpa['scaleTargetRef'] == {'apiVersion': 'apps/v1', 'kind': 'Deployment', 'name': name}
        assert 2 == hpa['minReplicas'] <= hpa['maxReplicas'] == 4
        assert hpa['metrics'][0]['resource']['target']['averageUtilization'] == 70
        assert hpa['behavior']['scaleDown']['stabilizationWindowSeconds'] >= 300
        assert budgets[name]['spec']['selector'] == deployment['spec']['selector']
        assert deployment['spec']['strategy']['rollingUpdate']['maxUnavailable'] == 0
        assert {rule['topologyKey'] for rule in pod['topologySpreadConstraints']} == {'kubernetes.io/hostname', 'topology.kubernetes.io/zone'}
        for rule in pod['topologySpreadConstraints']:
            assert rule['minDomains'] == 2 and rule['maxSkew'] == 1 and rule['whenUnsatisfiable'] == 'DoNotSchedule'
            assert rule['labelSelector'] == deployment['spec']['selector']
        assert container['lifecycle']['preStop']['exec']['command'] == ['/bin/sh', '-c', 'sleep 5']
        assert container['resources']['requests']['cpu'] and container['resources']['limits']['memory']
        assert container['resources']['limits']['ephemeral-storage'] == '4Gi'
        if name != 'frontend':
            assert container['readinessProbe']['httpGet']['path'] == '/ready'
    infrastructure = deployments['infrastructure-service']['spec']['template']
    assert infrastructure['metadata']['annotations']['cluster-autoscaler.kubernetes.io/safe-to-evict'] == 'false'
    assert budgets['infrastructure-service']['spec']['maxUnavailable'] == 0
    assert hpas['infrastructure-service']['spec']['behavior']['scaleDown']['selectPolicy'] == 'Disabled'
    assert infrastructure['spec']['terminationGracePeriodSeconds'] == 120


@pytest.mark.parametrize('profile', [
    {'min_replicas': 1}, {'min_replicas': 5, 'max_replicas': 4},
    {'max_replicas': 100}, {'cpu_utilization': 0}, {'min_replicas': True},
])
def test_invalid_scaling_profiles_do_not_render(config, profile):
    config['reliability'] = profile
    with pytest.raises(ValueError): renderer.render(config)


def test_database_principals_are_not_shared_in_rendered_workloads(config):
    docs = renderer.render(config)
    db_refs = []
    for item in docs:
        if item['kind'] != 'Deployment': continue
        name = item['metadata']['name']
        pod = item['spec']['template']['spec']
        if name != 'frontend':
            assert any(v.get('configMap', {}).get('name') == 'fixture-db-ca' for v in pod['volumes'])
        if name in ['project-service','infrastructure-service','deployment-service','aiops-service']:
            db_refs.extend(x['secretRef']['name'] for x in pod['containers'][0]['envFrom'])
    assert set(db_refs) == {'cloudforge-'+s+'-db' for s in ['project','infrastructure','deployment','aiops']}


def test_migrations_are_ordered_isolated_hooks_with_no_runtime_credentials(config):
    docs=renderer.render(config)
    jobs=[d for d in docs if d['kind']=='Job']
    assert len(jobs)==5
    assert [d['metadata']['annotations']['argocd.argoproj.io/sync-wave'] for d in jobs]==['-5','-4','-3','-2','-1']
    for job in jobs:
        pod=job['spec']['template']['spec']; c=pod['containers'][0]
        assert pod['automountServiceAccountToken'] is False
        assert 'app' not in job['spec']['template']['metadata']['labels']
        assert c['envFrom']==[{'secretRef':{'name':'cloudforge-migration-db'}}]
        assert job['spec']['activeDeadlineSeconds']==300
    for doc in docs:
        if doc['kind']=='Deployment':
            assert 'cloudforge-migration-db' not in str(doc)
        if doc['kind']=='NetworkPolicy':
            assert doc['metadata']['annotations']['argocd.argoproj.io/sync-wave']=='-10'


def test_scheduled_drift_has_no_provisioner_or_human_signing_key(config):
    config['drift']={'enabled':True};config['roles']['drift']='arn:aws:iam::123456789012:role/fixture-drift-reader'
    config['secrets']['cloudforge-drift-db']={'arn':'arn:aws:secretsmanager:eu-west-1:123456789012:secret:fixture-drift-db-Abcdef','properties':{'DATABASE_URL':'DATABASE_URL'}}
    docs=renderer.render(config)
    job=next(d for d in docs if d['kind']=='CronJob')
    assert job['spec']['concurrencyPolicy']=='Forbid'
    pod=job['spec']['jobTemplate']['spec']['template']['spec'];c=pod['containers'][0]
    assert pod['serviceAccountName']=='cloudforge-drift' and pod['automountServiceAccountToken'] is False
    assert c['args']==['drift-scan']
    assert not any(e['name'] in ['TERRAFORM_PROVISIONER_ROLE_ARN','CLOUDFORGE_FRONTEND_KEY'] for e in c['env'])
    assert c['envFrom']==[{'secretRef':{'name':'cloudforge-drift-db'}}]
    assert job['spec']['jobTemplate']['spec']['activeDeadlineSeconds']==120


def test_migration_and_drift_workspaces_are_private_bounded_volumes(config):
    config['drift']={'enabled':True}
    config['roles']['drift']='arn:aws:iam::123456789012:role/fixture-drift'
    config['secrets']['cloudforge-drift-db'] = dict(config['secrets']['cloudforge-migration-db'])
    docs=renderer.render(config)
    pods=[d['spec']['template']['spec'] for d in docs if d['kind']=='Job']
    pods += [d['spec']['jobTemplate']['spec']['template']['spec'] for d in docs if d['kind']=='CronJob']
    for pod in pods:
        container=pod['containers'][0]
        env={e['name']:e.get('value') for e in container['env']}
        mount=next(m for m in container['volumeMounts'] if m['name']=='tmp')
        volume=next(v for v in pod['volumes'] if v['name']=='tmp')
        assert env['TMPDIR']==mount['mountPath']
        assert not mount['mountPath'].startswith('/tmp')
        assert volume['emptyDir']['sizeLimit'] in {'128Mi','2Gi'}
        assert pod['securityContext']['runAsNonRoot'] is True


def test_bedrock_renderer_rejects_missing_or_draft_guardrail(config):
    config['ai']={'provider':'bedrock','model':'fixture.model'}
    config['roles']['aiops-service']='arn:aws:iam::123456789012:role/fixture-aiops'
    with pytest.raises(ValueError):renderer.render(config)
    config['ai'].update(guardrail_id='fixture123',guardrail_version='DRAFT')
    with pytest.raises(ValueError):renderer.render(config)


@pytest.mark.parametrize('field,value',[
    ('prometheus_url','http://prometheus.monitoring.svc:9090'),
    ('grafana_url','http://grafana.monitoring.svc:3000'),
    ('prometheus_url','https://attacker.invalid:9090'),
    ('prometheus_url','https://user:password@prometheus.monitoring.svc:9090'),
    ('prometheus_url','https://prometheus.monitoring.svc:9090/?query=other'),
    ('prometheus_url','https://prometheus.monitoring.svc:0'),
    ('ca_configmap',None),
    ('prometheus_pod_port',None),
    ('grafana_pod_port',True),
])
def test_production_monitoring_requires_approved_https_origins_and_ca(config,field,value):
    config['monitoring_tls'][field]=value
    with pytest.raises(ValueError):renderer.render(config)


def test_production_monitoring_has_no_plaintext_fallback(config):
    del config['monitoring_tls']
    with pytest.raises(ValueError):renderer.render(config)


def test_monitoring_tls_mounts_trust_and_binds_network_policy_ports(config):
    config['monitoring_tls']['prometheus_url']='https://prometheus.monitoring.svc:443'
    config['monitoring_tls']['prometheus_pod_port']=9443
    config['monitoring_tls']['grafana_url']='https://grafana.monitoring.svc:443'
    config['monitoring_tls']['grafana_pod_port']=3443
    docs=renderer.render(config)
    for dep in (d for d in docs if d['kind']=='Deployment'):
        name=dep['metadata']['name'];pod=dep['spec']['template']['spec'];c=pod['containers'][0]
        env={e['name']:e.get('value') for e in c['env']}
        if name in {'frontend','deployment-service','aiops-service','finops-service'}:
            assert env['PROMETHEUS_URL']==config['monitoring_tls']['prometheus_url']
            trust='NODE_EXTRA_CA_CERTS' if name=='frontend' else 'SSL_CERT_FILE'
            assert env[trust]=='/etc/cloudforge/monitoring-ca/ca.crt'
            assert next(v for v in pod['volumes'] if v['name']=='monitoring-ca')['configMap']['name']=='fixture-monitoring-ca'
            assert next(v for v in c['volumeMounts'] if v['name']=='monitoring-ca')['readOnly'] is True
            policy=next(d for d in docs if d['kind']=='NetworkPolicy' and d['metadata']['name']==name+'-egress')
            assert {'to':[renderer.peer('prometheus','monitoring')],'ports':[renderer.tcp(9443)]} in policy['spec']['egress']
            assert {'to':[renderer.peer('prometheus','monitoring')],'ports':[renderer.tcp(9090)]} not in policy['spec']['egress']
            if name=='frontend':
                assert env['GRAFANA_URL']==config['monitoring_tls']['grafana_url']
                assert {'to':[renderer.peer('grafana','monitoring')],'ports':[renderer.tcp(3443)]} in policy['spec']['egress']


def test_optional_image_pull_secret_injected_across_workloads(config):
    config['image_pull_secret'] = 'ghcr-registry-secret'
    config['drift'] = {'enabled': True}
    config['roles']['drift'] = 'arn:aws:iam::123456789012:role/fixture-drift'
    config['secrets']['cloudforge-drift-db'] = dict(config['secrets']['cloudforge-migration-db'])
    docs = renderer.render(config)
    expected = [{'name': 'ghcr-registry-secret'}]
    for dep in (d for d in docs if d['kind'] == 'Deployment'):
        assert dep['spec']['template']['spec']['imagePullSecrets'] == expected
    for job in (d for d in docs if d['kind'] == 'Job'):
        assert job['spec']['template']['spec']['imagePullSecrets'] == expected
    cronjob = next(d for d in docs if d['kind'] == 'CronJob')
    assert cronjob['spec']['jobTemplate']['spec']['template']['spec']['imagePullSecrets'] == expected


@pytest.mark.parametrize('invalid_secret', ['INVALID_UPPERCASE', 'secret with space', 'secret/with/slash', 123])
def test_invalid_image_pull_secret_fails_closed(config, invalid_secret):
    config['image_pull_secret'] = invalid_secret
    with pytest.raises(ValueError):
        renderer.render(config)


def test_scaffold_deployment_inputs_generates_valid_config(tmp_path, config):
    scaffold_spec = importlib.util.spec_from_file_location('scaffold_deployment_inputs', ROOT / 'scripts/scaffold-deployment-inputs.py')
    scaffolder = importlib.util.module_from_spec(scaffold_spec)
    scaffold_spec.loader.exec_module(scaffolder)

    tf_outputs = {
        'vpc_cidr_block': {'value': '10.0.0.0/16'},
        'internal_alb_subnet_cidrs': {'value': ['10.0.1.0/24', '10.0.2.0/24']},
        'api_gateway_endpoint': {'value': 'https://fixture.execute-api.eu-west-1.amazonaws.com'},
        'public_application_origin': {'value':'https://cloudforge.nadeemsufiyan.in'},
        'eks_cluster_name': {'value': 'cloudforge-dev-eks'},
        'eks_oidc_provider_arn': {'value': 'arn:aws:iam::123456789012:oidc-provider/oidc.eks.us-east-1.amazonaws.com/id/EXAMPLE'},
        'rds_master_user_secret_arn': {'value': 'arn:aws:secretsmanager:us-east-1:123456789012:secret:rds-db-123456'},
        'efs_file_system_id': {'value': 'fs-12345678'},
    }
    manifest = {
        'images': {name: f'ghcr.io/cloudforge-ai/{name}@sha256:' + 'b' * 64 for name in scaffolder.SERVICES}
    }

    bindings = {k: copy.deepcopy(config[k]) for k in ('roles', 'provisioner_role_arn', 'state_bucket', 'secrets', 'egress_cidrs')}
    bindings['frontend_tls_secret']='fixture-frontend-tls'
    for entry in bindings['secrets'].values():
        entry['arn'] = entry['arn'].replace('eu-west-1', 'us-east-1')
    config = scaffolder.scaffold(
        tf_outputs=tf_outputs,
        images_manifest=manifest,
        env='dev',
        image_pull_secret='ghcr-secret',
        bindings=bindings,
    )

    assert config['account_id'] == '123456789012'
    assert config['region'] == 'us-east-1'
    assert config['image_pull_secret'] == 'ghcr-secret'
    assert config['egress_cidrs']['database'] == bindings['egress_cidrs']['database']
    assert len(config['secrets']) == 15

    # Verify no secret payloads or plaintext credentials exist anywhere in config
    raw_json = json.dumps(config)
    assert 'password' not in raw_json.lower()
    assert 'secret_key' not in raw_json.lower()

    # Verify dry-run render against renderer
    docs = renderer.render(config)
    assert len(docs) > 0

    # Test CLI invocation
    bindings_file = tmp_path / 'bindings.json'
    bindings_file.write_text(json.dumps(bindings))
    tf_file = tmp_path / 'tf.json'
    img_file = tmp_path / 'images.json'
    out_file = tmp_path / 'deployment-inputs.json'
    tf_file.write_text(json.dumps(tf_outputs))
    img_file.write_text(json.dumps(manifest))

    res = subprocess.run([
        sys.executable, str(ROOT / 'scripts/scaffold-deployment-inputs.py'),
        '--terraform-outputs', str(tf_file),
        '--images', str(img_file),
        '--bindings', str(bindings_file),
        '--output', str(out_file),
        '--image-pull-secret', 'ghcr-secret',
    ], capture_output=True, text=True)
    assert res.returncode == 0
    assert out_file.exists()
    scaffolded = json.loads(out_file.read_text())
    assert scaffolded['account_id'] == '123456789012'


def test_alb_data_plane_uses_subnets_instead_of_controller_pods(config):
    config['public_origin'] = 'https://cloudforge.nadeemsufiyan.in'
    config.pop('frontend_transport', None)
    config['alb_subnet_cidrs'] = ['10.40.10.0/24', '10.40.20.0/24']
    with pytest.raises(ValueError, match='TLS secret'):
        renderer.render(config)
    config['frontend_transport'] = {'tls_secret':'fixture-frontend-tls'}
    docs = renderer.render(config)
    policy = next(d for d in docs if d['kind'] == 'NetworkPolicy' and d['metadata']['name'] == 'frontend-ingress')
    assert policy['spec']['ingress'] == [{'from': [
        {'ipBlock': {'cidr': '10.40.10.0/24'}}, {'ipBlock': {'cidr': '10.40.20.0/24'}}],
        'ports': [renderer.tcp(30443)]}]
    deployment = next(d for d in docs if d['kind']=='Deployment' and d['metadata']['name']=='frontend')
    containers = deployment['spec']['template']['spec']['containers']
    assert containers[-1]['image'] == containers[0]['image']
    assert containers[-1]['ports'] == [{'name':'https','containerPort':30443}]
    service = next(d for d in docs if d['kind']=='Service' and d['metadata']['name']=='frontend')
    assert service['spec']['type'] == 'NodePort'
    assert service['spec']['externalTrafficPolicy'] == 'Local'
    assert service['spec']['ports'][0]['nodePort'] == 30443
    assert any(e['name']=='CLOUDFORGE_FRONTEND_POD_IP' and e['valueFrom']['fieldRef']['fieldPath']=='status.podIP' for e in containers[-1]['env'])
    config['alb_subnet_cidrs'] = ['0.0.0.0/0']
    with pytest.raises(ValueError):
        renderer.render(config)


def test_free_plan_preview_has_no_eso_or_workload_aws_credentials(config):
    config.update(free_plan=True, secret_delivery='preseeded', roles={}, provisioner_role_arn='')
    config['reliability'] = {'min_replicas': 2, 'max_replicas': 2}
    config['preseeded_secret_keys'] = {name: list(entry['properties']) for name, entry in config['secrets'].items()}
    docs = renderer.render(config)
    assert not any(d['kind'] in {'SecretStore', 'ExternalSecret', 'Secret'} for d in docs)
    for d in docs:
        if d['kind'] == 'ServiceAccount':
            assert 'eks.amazonaws.com/role-arn' not in d['metadata'].get('annotations', {})
        if d['kind'] == 'Deployment' and d['metadata']['name'] == 'finops-service':
            assert {'name': 'CLOUDFORGE_AWS_BILLING_ENABLED', 'value': 'false'} in d['spec']['template']['spec']['containers'][0]['env']
    config['preseeded_secret_keys'].pop('cloudforge-migration-db')
    with pytest.raises(ValueError):
        renderer.render(config)


def test_free_plan_cannot_silently_enable_unsupported_dependencies(config):
    config['free_plan'] = True
    with pytest.raises(ValueError):
        renderer.render(config)


def test_preview_no_surge_is_opt_in_and_keeps_security_and_requests(config):
    baseline = renderer.render(config)
    config.update(free_plan=True, secret_delivery='preseeded', roles={}, provisioner_role_arn='',
                  preview_rollout_mode='serialized-no-surge')
    config['reliability'] = {'min_replicas':2, 'max_replicas':2}
    config['preseeded_secret_keys'] = {name: list(entry['properties']) for name, entry in config['secrets'].items()}
    preview = renderer.render(config)
    old = {d['metadata']['name']:d for d in baseline if d['kind']=='Deployment'}
    for dep in (d for d in preview if d['kind']=='Deployment'):
        assert dep['spec']['strategy']['rollingUpdate'] == {'maxSurge':0,'maxUnavailable':1}
        pod = dep['spec']['template']['spec']
        before = old[dep['metadata']['name']]['spec']['template']['spec']
        assert pod['containers'][0]['resources'] == before['containers'][0]['resources']
        assert pod['securityContext'] == before['securityContext']
        assert pod['topologySpreadConstraints'] == before['topologySpreadConstraints']
    assert all(d['spec']['strategy']['rollingUpdate']=={'maxSurge':1,'maxUnavailable':0}
               for d in baseline if d['kind']=='Deployment')


def test_preview_no_surge_rejects_full_architecture_and_unknown_modes(config):
    config['preview_rollout_mode'] = 'serialized-no-surge'
    with pytest.raises(ValueError, match='restricted'):
        renderer.render(config)
    config.update(free_plan=True, preview_rollout_mode='guess')
    with pytest.raises(ValueError, match='restricted'):
        renderer.render(config)


def test_release_migration_images_remain_distinct_from_semantic_runtime(config):
    config['images']['aiops-service']='example.invalid/aiops-rag@sha256:'+'b'*64
    names=['project-service','infrastructure-service','deployment-service','aiops-service']
    config['migration_images']={name:'example.invalid/'+name+'@sha256:'+'c'*64 for name in names}
    docs=renderer.render(config)
    jobs={d['metadata']['name']:d for d in docs if d['kind']=='Job'}
    for name in names+['database-grants']:
        migration='aiops-service' if name=='database-grants' else name
        container=jobs['cloudforge-'+name+'-migrate']['spec']['template']['spec']['containers'][0]
        assert container['image']==config['migration_images'][migration]
    config['migration_images']['aiops-service']='example.invalid/aiops:latest'
    with pytest.raises(ValueError):renderer.render(config)
