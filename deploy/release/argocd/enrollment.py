"""Offline GitOps enrollment for existing, independently reviewed tenant baselines."""
import re
import uuid
from urllib.parse import urlsplit

SERVER = 'https://kubernetes.default.svc'
RBAC = 'rbac.authorization.k8s.io/v1'
# These resources are covered by the existing tenant admission, quota and
# networking baseline. Ingress, NetworkPolicy, service accounts and RBAC are
# managed by platform enrollment, outside GitOps application repositories.
MANAGED = {
    '': {'configmaps': 'ConfigMap', 'services': 'Service'},
    'apps': {'deployments': 'Deployment', 'statefulsets': 'StatefulSet', 'daemonsets': 'DaemonSet'},
    'batch': {'jobs': 'Job', 'cronjobs': 'CronJob'},
}
OBSERVED = {
    '': ['pods', 'events', 'endpoints'],
    'apps': ['replicasets'],
    'discovery.k8s.io': ['endpointslices'],
}
READ = ['get', 'list', 'watch']


def project_namespace(project_id):
    if type(project_id) is not str or str(uuid.UUID(project_id)) != project_id or uuid.UUID(project_id).int == 0:
        raise ValueError('Canonical project UUID required')
    return 'cf-' + project_id


def document(api, kind, name, namespace, **body):
    return {'apiVersion': api, 'kind': kind, 'metadata': {'name': name, 'namespace': namespace}, **body}


def repository_url(value):
    if not isinstance(value, str) or not re.fullmatch(r'https://[A-Za-z0-9.-]+(?::443)?/[A-Za-z0-9._/-]+', value):
        raise ValueError('Explicit HTTPS Git repository URL required')
    url = urlsplit(value)
    if any(part in {'.', '..', ''} for part in url.path[1:].split('/')):
        raise ValueError('Canonical Git repository path required')
    return value


def render(configs, render_tenant):
    """Use the same validated input and namespace identity as tenant enrollment."""
    projects = {}
    for config in configs:
        if config.get('purpose') == 'SYNTHETIC_ONLY_NEVER_APPLY':
            raise ValueError('Synthetic tenant inputs are excluded from enrollment')
        namespace = project_namespace(config['project_id'])
        if namespace in projects:
            raise ValueError('Duplicate GitOps project')
        baseline = render_tenant(config)
        if not any(d['kind'] == 'Namespace' and d['metadata']['name'] == namespace for d in baseline):
            raise ValueError('Missing tenant namespace enrollment')
        projects[namespace] = (repository_url(config['argocd_repo_url']), config.get('rollouts', False))
    if not projects:
        raise ValueError('At least one reviewed tenant enrollment is required')

    docs = []
    for ns, (repo, rollouts) in sorted(projects.items()):
        resources = {**MANAGED, **({'argoproj.io': {'rollouts': 'Rollout'}} if rollouts else {})}
        whitelist = [{'group': group, 'kind': kind} for group, kinds in resources.items() for kind in kinds.values()]
        docs.append(document('argoproj.io/v1alpha1', 'AppProject', ns, 'argocd', spec={
            'sourceRepos': [repo],
            'destinations': [{'server': SERVER, 'namespace': ns}],
            'clusterResourceWhitelist': [],
            'namespaceResourceWhitelist': whitelist,
        }))
        for component in ('application-controller', 'server'):
            account = 'argocd-' + component
            name = account + '-managed'
            if component == 'application-controller':
                rules = [{'apiGroups': [group], 'resources': list(kinds), 'verbs': READ + ['create', 'update', 'patch', 'delete']}
                         for group, kinds in resources.items()]
                rules.extend({'apiGroups': [group], 'resources': names, 'verbs': READ} for group, names in OBSERVED.items())
            else:
                rules = [{'apiGroups': [''], 'resources': ['pods', 'pods/log'], 'verbs': ['get']},
                         {'apiGroups': [''], 'resources': ['events'], 'verbs': ['list']}]
            docs.extend([
                document(RBAC, 'Role', name, ns, rules=rules),
                document(RBAC, 'RoleBinding', name, ns,
                         roleRef={'apiGroup': 'rbac.authorization.k8s.io', 'kind': 'Role', 'name': name},
                         subjects=[{'kind': 'ServiceAccount', 'name': account, 'namespace': 'argocd'}]),
            ])
    secret = document('v1', 'Secret', 'cluster-in-cluster', 'argocd', type='Opaque', stringData={
        'name': 'in-cluster', 'server': SERVER, 'config': '{"tlsClientConfig":{"insecure":false}}',
        'namespaces': ','.join(sorted(projects)), 'clusterResources': 'false',
    })
    secret['metadata']['labels'] = {'argocd.argoproj.io/secret-type': 'cluster'}
    return [secret, *docs]
