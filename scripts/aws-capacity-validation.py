#!/usr/bin/env python3
"""Offline AWS worker capacity validation for the CloudForge portfolio.

Workload requests are derived from rendered Kubernetes manifests (never from
hand-copied numbers) and packed onto candidate worker nodes with per-node CPU,
memory, pod-slot, pod-IP, topology-spread and sustained Flex-CPU limits. It also
checks the current 8-vCPU and pending 16-vCPU EC2 quotas and the 24/48/96-hour
credit budget with the protected reserve.

This is an offline model. It never calls AWS, never edits resource requests, and
its verdict is always NO-GO: prices, account eligibility, quota approval, live
allocatable and measured utilisation remain provisional until evidence passes.
Inputs are either operator-reviewed rendered manifests (--rendered-inputs) or the
built-in test fixtures, which are labelled PROVISIONAL_TEST_FIXTURE.
"""
import argparse
import copy
import hashlib
import json
import math
import re
import runpy
import sys
from decimal import Decimal, ROUND_CEILING
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from secure_paths import confined_file, operator_path, read_operator_bytes, relative_parts  # noqa: E402

D = Decimal
CREDITS = D('194.53')
RESERVE = D('50')
ALLOWANCE = CREDITS - RESERVE
WINDOWS = (24, 48, 96, 108)
CURRENT_QUOTA_VCPU = 8
PENDING_QUOTA_VCPU = 16
CONTINGENCY = D('10')
TEARDOWN = D('6')
RDS_SURPLUS_PER_HOUR = D('.075') * 2
TAX_FACTOR = D('1.18')
SEARCH_STEP_LIMIT = 300_000
EXPECTED_RUN_ID = '46601095177'
EXPECTED_RUN_ATTEMPT = '3'
EXPECTED_REVISION = 'ad7e76bffe25c8d4d9bb790aac997aad1415420d'
EXPECTED_CONTRACT_SHA256 = '568c10ecec6021548c80d8fbf7a162d85f6aa6ded7311a99a9eefa18a53eba81'
RAG_CPUS = ('0.8', '0.4', '0.25')
RAG_PHASES = ('sequential', 'concurrent')
RAG_CPU_MAX = {'0.8': '80000 100000', '0.4': '40000 100000', '0.25': '25000 100000'}
EVIDENCE_HELPERS = ('scripts/aws-capacity-benchmark.py', 'scripts/batch-12-rag-benchmark.py')
OPERATOR_PLACEMENTS = ('separate_account', 'in_account')
FIXTURE_LABEL = 'PROVISIONAL_TEST_FIXTURE'
REVIEWED_LABEL = 'OPERATOR_REVIEWED_RENDERED_INPUT'
ZONES = ('a', 'b')
# The four original platform capabilities (README): Internal AI DevOps Platform, AI Kubernetes Agent,
# AI Cloud Cost Detective and Terraform Drift Detection. Each must stay rendered; placement is judged per candidate.
CAPABILITY_WORKLOADS = {
    'internal-ai-devops-platform': ('project-service', 'frontend'),
    'ai-kubernetes-agent': ('deployment-service',),
    'ai-cloud-cost-detective': ('finops-service',),
    'terraform-drift-detection': ('infrastructure-service', 'cloudforge-drift'),
}
# AIOps/RAG supports the capabilities above (README: cost investigation reuses FinOps and AIOps interfaces);
# it is not a fifth platform capability.
SUPPORTING_WORKLOADS = {'aiops-rag': ('aiops-service',)}
EVIDENCE_ARTIFACTS = tuple(f'rag-{c}-{p}' for c in RAG_CPUS for p in RAG_PHASES) + ('frontend',)
RAG_MAX_RSS_MIB = 1024
RAG_MAX_P95_MS = 8000
RAG_MEMORY_LIMIT_BYTES = 1024 ** 3
TENANT_DISTRIBUTION = 'ASSUMED_EVEN_SPLIT_UNVERIFIED'
REQUIRED_APPS = ('project-service', 'infrastructure-service', 'deployment-service',
                 'finops-service', 'aiops-service', 'frontend')
DAEMONSETS = ('vpc-cni-and-policy-agent', 'kube-proxy', 'efs-csi-node', 'ebs-csi-node')
HA_ADDONS = ('coredns', 'efs-csi-controller', 'ebs-csi-controller')
# Supplemental security runtime reserve per app, preserved from the reviewed
# portfolio model (portfolio-plan.py); it is a reserve, not a rendered container.
SECURITY_RUNTIME_RESERVE = {'cpu_m': 50, 'memory_mi': 64}
RESERVED_RATE_ROWS = (
    'REVIEW ONLY three m7i-flex.large',
    'REVIEW ONLY four m7i-flex.large',
    'Two extra worker gp3 root volumes',
    'Three extra worker gp3 root volumes',
    'one private operator t3.micro',
    'private operator gp3 root',
)

# Shapes are candidates only. 'price_status' and eligibility never become verified here.
SHAPES = {
    'm7i-flex.large': dict(vcpu=2, memory_mi=8192, rate='0.10673', baseline=D('0.4'), max_pods=29, pod_ips=27,
                           price_status='RECORDED_2026-11-26_NOT_REVERIFIED', documented_eligible=True),
    'c7i-flex.large': dict(vcpu=2, memory_mi=4096, rate='0.09097', baseline=D('0.4'), max_pods=29, pod_ips=27,
                           price_status='RECORDED_2026-11-26_NOT_REVERIFIED', documented_eligible=True),
    # Larger Flex sizes: price scaled linearly from the large size and ENI limits conservatively
    # held at the large-size values. Both are unverified inputs, not quotes.
    'm7i-flex.xlarge': dict(vcpu=4, memory_mi=16384, rate='0.21346', baseline=D('0.4'), max_pods=29, pod_ips=27,
                            price_status='DERIVED_2X_LARGE_UNVERIFIED', documented_eligible=False),
    'c7i-flex.xlarge': dict(vcpu=4, memory_mi=8192, rate='0.18194', baseline=D('0.4'), max_pods=29, pod_ips=27,
                            price_status='DERIVED_2X_LARGE_UNVERIFIED', documented_eligible=False),
    # Burstable control: 20 % per-vCPU baseline, 2 GiB RAM.
    't3.small': dict(vcpu=2, memory_mi=2048, rate='0.0228', baseline=D('0.2'), max_pods=11, pod_ips=9,
                     price_status='RECORDED_2026-11-26_NOT_REVERIFIED', documented_eligible=True),
}
TENANT_VCPU = 2  # one approved tenant t3.micro (cost-inputs.json)


# ---------------------------------------------------------------- quantities
def parse_cpu(value):
    text = str(value)
    if re.fullmatch(r'[0-9]+m', text):
        return int(text[:-1])
    if re.fullmatch(r'[0-9]+(\.[0-9]+)?', text):
        return int(math.ceil(D(text) * 1000))
    raise ValueError(f'Unsupported CPU quantity: {text}')


_MEM = {'Ki': D(1) / 1024, 'Mi': D(1), 'Gi': D(1024), 'Ti': D(1024 * 1024),
        'K': D(1000) / 1048576, 'M': D(1000000) / 1048576, 'G': D(10 ** 9) / 1048576}


def parse_memory(value):
    match = re.fullmatch(r'([0-9]+(?:\.[0-9]+)?)(Ki|Mi|Gi|Ti|K|M|G)?', str(value))
    if not match:
        raise ValueError(f'Unsupported memory quantity: {value}')
    number, unit = match.groups()
    return int((D(number) * (_MEM[unit] if unit else D(1) / 1048576)).to_integral_value(rounding=ROUND_CEILING))


def container_request(container, owner):
    """Requests default to limits (Kubernetes behaviour); neither present is unsafe."""
    resources = container.get('resources') or {}
    requests, limits = resources.get('requests') or {}, resources.get('limits') or {}
    result = {}
    for key, parse in (('cpu', parse_cpu), ('memory', parse_memory)):
        raw = requests.get(key, limits.get(key))
        if raw is None:
            raise ValueError(f'{owner}/{container.get("name")}: {key} request or limit missing; unbounded scheduling is unsafe')
        result[key] = parse(raw)
    cpu_limit = limits.get('cpu')
    result['cpu_limit_m'] = parse_cpu(cpu_limit) if cpu_limit is not None else None
    return result


UNSUPPORTED_POD_FIELDS = ('affinity', 'nodeSelector', 'nodeName')


def check_supported(pod, owner):
    """Scheduling inputs the offline model cannot represent fail closed instead of being ignored."""
    for field in UNSUPPORTED_POD_FIELDS:
        if pod.get(field):
            raise ValueError(f'{owner}: unsupported scheduling constraint {field}; model would be unsafe')
    for container in (pod.get('containers') or []) + (pod.get('initContainers') or []):
        if any(port.get('hostPort') for port in container.get('ports') or []):
            raise ValueError(f'{owner}: hostPort is unsupported by the placement model')
    if pod.get('runtimeClassName') and not pod.get('overhead'):
        raise ValueError(f'{owner}: runtimeClassName without rendered pod overhead is unsupported')


def pod_requests(pod, owner):
    """Effective pod request: sidecars (restartable init) add; regular init is a peak; pod overhead adds."""
    check_supported(pod, owner)
    steady = {'cpu': 0, 'memory': 0}
    for container in pod.get('containers') or []:
        req = container_request(container, owner)
        for key in steady:
            steady[key] += req[key]
    running = {'cpu': 0, 'memory': 0}
    peak = {'cpu': 0, 'memory': 0}
    containers = []
    for init in pod.get('initContainers') or []:
        req = container_request(init, owner)
        if init.get('restartPolicy') == 'Always':
            for key in running:
                running[key] += req[key]
        else:
            for key in peak:
                peak[key] = max(peak[key], running[key] + req[key])
    for key in steady:
        steady[key] += running[key]
    overhead = pod.get('overhead') or {}
    extra = {'cpu': parse_cpu(overhead['cpu']) if 'cpu' in overhead else 0,
             'memory': parse_memory(overhead['memory']) if 'memory' in overhead else 0}
    for key in steady:
        steady[key] += extra[key]
        peak[key] += extra[key] if peak[key] else 0
    return dict(cpu_m=max(steady['cpu'], peak['cpu']), memory_mi=max(steady['memory'], peak['memory']),
                overhead_cpu_m=extra['cpu'], overhead_memory_mi=extra['memory'],
                init_peak_cpu_m=peak['cpu'], init_peak_memory_mi=peak['memory'],
                containers=[c['name'] for c in pod.get('containers') or []],
                sidecars=[i['name'] for i in pod.get('initContainers') or [] if i.get('restartPolicy') == 'Always'],
                init=[i['name'] for i in pod.get('initContainers') or [] if i.get('restartPolicy') != 'Always'],
                host_network=bool(pod.get('hostNetwork')))


def spread_rules(pod):
    rules = []
    for item in pod.get('topologySpreadConstraints') or []:
        if item.get('whenUnsatisfiable') != 'DoNotSchedule':
            continue
        key = {'kubernetes.io/hostname': 'node', 'topology.kubernetes.io/zone': 'zone'}.get(item.get('topologyKey'))
        if not key or int(item.get('minDomains') or 1) > 1 or item.get('matchLabelKeys'):
            raise ValueError(f'Unsupported hard topology constraint {item.get("topologyKey")}; model would be unsafe')
        rules.append((key, int(item.get('maxSkew', 1))))
    return rules


def job_pods(job_spec, owner):
    """Concurrent pods a Job can run: parallelism capped by completions; absent means one."""
    parallel = job_spec.get('parallelism')
    parallel = 1 if parallel is None else parallel
    completions = job_spec.get('completions')
    if isinstance(parallel, bool) or not isinstance(parallel, int) or parallel < 1:
        raise ValueError(f'{owner}: Job parallelism must be a positive integer')
    if completions is not None:
        if isinstance(completions, bool) or not isinstance(completions, int) or completions < 1:
            raise ValueError(f'{owner}: Job completions must be a positive integer')
        parallel = min(parallel, completions)
    return parallel


def surge_count(strategy, replicas):
    value = ((strategy or {}).get('rollingUpdate') or {}).get('maxSurge', '25%')
    if isinstance(value, str) and value.endswith('%'):
        return int(math.ceil(replicas * int(value[:-1]) / 100))
    return int(value)


# ------------------------------------------------------------------ derivation
def derive_workloads(docs):
    """Return workloads (long-running) and jobs (transient) from rendered manifests."""
    hpa = {(d['spec']['scaleTargetRef']['kind'], d['spec']['scaleTargetRef']['name']): d['spec']
           for d in docs if d.get('kind') == 'HorizontalPodAutoscaler'}
    workloads, jobs = [], []
    for doc in docs:
        kind, name = doc.get('kind'), (doc.get('metadata') or {}).get('name')
        if kind in ('Deployment', 'StatefulSet', 'Rollout'):
            spec = doc['spec']
            scaler = hpa.get((kind, name), {})
            replicas = max(int(spec.get('replicas') or 1), int(scaler.get('minReplicas') or 1))
            peak = max(replicas, int(scaler.get('maxReplicas') or replicas))
            req = pod_requests(spec['template']['spec'], name)
            workloads.append(dict(name=name, kind=kind, replicas=peak, min_replicas=replicas,
                                  surge=surge_count(spec.get('strategy'), peak),
                                  spread=spread_rules(spec['template']['spec']), source='rendered', **req))
        elif kind == 'CronJob':
            spec = doc['spec']
            pod = spec['jobTemplate']['spec']['template']['spec']
            parallel = job_pods(spec['jobTemplate']['spec'], name)
            concurrent = 1 if spec.get('concurrencyPolicy') == 'Forbid' else 2
            jobs.append(dict(name=name, kind='CronJob', replicas=parallel * concurrent, spread=spread_rules(pod), source='rendered',
                             concurrency_policy=spec.get('concurrencyPolicy'), **pod_requests(pod, name)))
        elif kind == 'Job':
            spec = doc['spec']
            jobs.append(dict(name=name, kind='Job', replicas=job_pods(spec, name), spread=spread_rules(spec['template']['spec']),
                             source='rendered', **pod_requests(spec['template']['spec'], name)))
    return workloads, jobs


def derive_tenant(docs):
    """Tenant at its admitted quota ceiling. A ResourceQuota bounds totals, not pod shapes, so the even split
    used here is an assumption: it never proves schedulability and the distribution stays UNVERIFIED. Remainders
    go to the first pods (never rounded up or dropped); every input must be nonnegative."""
    quota = next((d['spec']['hard'] for d in docs if d.get('kind') == 'ResourceQuota'), None)
    if not quota or any(k not in quota for k in ('pods', 'requests.cpu', 'requests.memory')):
        raise ValueError('Tenant ResourceQuota with pods, requests.cpu and requests.memory required')
    if not re.fullmatch(r'[0-9]+', str(quota['pods'])) or int(quota['pods']) < 1:
        raise ValueError('Tenant pod quota must be a positive integer')
    pods = int(quota['pods'])
    cpu_total, memory_total = parse_cpu(quota['requests.cpu']), parse_memory(quota['requests.memory'])
    if cpu_total < 0 or memory_total < 0:
        raise ValueError('Tenant quota inputs must be nonnegative')
    per_pod = [(cpu_total // pods + (1 if i < cpu_total % pods else 0), memory_total // pods + (1 if i < memory_total % pods else 0))
               for i in range(pods)]
    return dict(name='tenant-admitted-peak', kind='ResourceQuota', distribution=TENANT_DISTRIBUTION, replicas=pods, spread=[], source='rendered-quota',
                cpu_m=max(c for c, _ in per_pod), memory_mi=max(m for _, m in per_pod), pod_requests=per_pod, host_network=False,
                quota=dict(pods=pods, cpu_m=cpu_total, memory_mi=memory_total))


def reviewed_budgets():
    """Cluster add-ons, controllers, Argo CD and monitoring: reviewed budgets, not rendered here."""
    plan = runpy.run_path(str(ROOT / 'scripts/portfolio-plan.py'))['capacity']()
    baseline = json.loads((ROOT / 'deploy/preview/baseline-scheduling.json').read_text())
    host = {x['name']: x.get('host_network', False) for x in baseline['system']}
    daemons, ha, singles = [], [], []
    for item in plan['system']:
        # The independent witness runs outside the worker cluster (free-plan-comparison.json).
        if item['name'] == 'independent-witness-reserve':
            continue
        entry = dict(name=item['name'], kind='ReviewedBudget', replicas=1, spread=[], source='reviewed_budget_not_rendered',
                     cpu_m=item['cpu_m'], memory_mi=item['memory_mi'], host_network=host.get(item['name'], False))
        if item['name'] in DAEMONSETS:
            daemons.append(entry)
        elif item['name'] in HA_ADDONS:
            ha.append(dict(entry, replicas=2, spread=[('node', 1)]))
        else:
            singles.append(entry)
    monitoring = [dict(name=x['name'], kind='ReviewedBudget', replicas=1, spread=[], source='reviewed_budget_not_rendered',
                       cpu_m=x['cpu_m'], memory_mi=x['memory_mi'], host_network=False) for x in plan['monitoring']]
    return dict(daemonsets=daemons, ha_addons=ha, singletons=singles, monitoring=monitoring)


def build_inventory(app_docs, tenant_docs, budgets=None):
    workloads, jobs = derive_workloads(app_docs)
    names = {w['name'] for w in workloads}
    missing = [a for a in REQUIRED_APPS if a not in names]
    if missing:
        raise ValueError('Rendered manifests are missing required workloads: ' + ', '.join(missing))
    job_names = {j['name'] for j in jobs}
    for capability, members in {**CAPABILITY_WORKLOADS, **SUPPORTING_WORKLOADS}.items():
        if not all(m in names | job_names for m in members):
            raise ValueError(f'Platform capability {capability} is not fully rendered')
    drift = [j for j in jobs if j['kind'] == 'CronJob']
    if not drift:
        raise ValueError('Drift CronJob must remain rendered')
    migrations = [j for j in jobs if j['kind'] == 'Job']
    if not migrations:
        raise ValueError('Ordered migration Jobs must remain rendered')
    apps = []
    for w in workloads:
        # Supplemental security runtime reserve is added on top of the rendered pod request.
        apps.append(dict(w, cpu_m=w['cpu_m'] + SECURITY_RUNTIME_RESERVE['cpu_m'],
                         memory_mi=w['memory_mi'] + SECURITY_RUNTIME_RESERVE['memory_mi'], reserve_added=True))
    return dict(apps=apps, drift=drift, migrations=migrations, tenant=derive_tenant(tenant_docs),
                budgets=budgets or reviewed_budgets())


# ------------------------------------------------------------------- placement
def node_budget(shape, count_zone_free=True):
    spec = SHAPES[shape]
    reserved_cpu = 60 + 10 + max(0, spec['vcpu'] - 2) * 5
    cpu_m = spec['vcpu'] * 1000 - reserved_cpu
    memory = spec['memory_mi'] - (11 * spec['max_pods'] + 255) - 100
    # Sustained Flex CPU is the credit baseline minus the same kubelet/system reservations: they
    # consume the baseline first, so pods only get what remains.
    return dict(cpu_m=cpu_m, memory_mi=memory, pods=spec['max_pods'], pod_ips=spec['pod_ips'],
                baseline_cpu_m=max(0, int(spec['vcpu'] * 1000 * spec['baseline']) - reserved_cpu))


def place(pods, nodes, node_limits, cpu_key='cpu_m'):
    """Existential placement of single pods. Necessary, not sufficient, for the real scheduler."""
    used = [[0, 0, 0, 0] for _ in nodes]
    for i, node in enumerate(nodes):
        for pod in node.get('pinned', []):
            used[i] = [a + b for a, b in zip(used[i], (pod['cpu_m'], pod['memory_mi'], 1, 0 if pod['host_network'] else 1))]
    limits = [node_limits[cpu_key], node_limits['memory_mi'], node_limits['pods'], node_limits['pod_ips']]
    if any(any(u[j] > limits[j] for j in range(4)) for u in used):
        return dict(feasible=False, reasons=['Per-node DaemonSets exceed node allocatable'], placement=None)
    counts = {}
    allocation = []
    steps = [0]
    order = sorted(range(len(pods)), key=lambda i: (-pods[i]['memory_mi'], -pods[i]['cpu_m'], pods[i]['name']))
    pods = [pods[i] for i in order]
    zone_of = [n['zone'] for n in nodes]

    def skew_ok(pod, i):
        for key, max_skew in pod['spread']:
            domains = list(range(len(nodes))) if key == 'node' else sorted({zone_of[j] for j in range(len(nodes))})
            def count(domain):
                members = [domain] if key == 'node' else [j for j in range(len(nodes)) if zone_of[j] == domain]
                return sum(counts.get((pod['group'], m), 0) for m in members)
            target = i if key == 'node' else zone_of[i]
            low = min(count(d) for d in domains)
            if count(target) + 1 - low > max_skew:
                return False
        return True

    def search(index):
        if index == len(pods):
            return True
        steps[0] += 1
        if steps[0] > SEARCH_STEP_LIMIT:
            raise OverflowError
        pod = pods[index]
        values = (pod['cpu_m'], pod['memory_mi'], 1, 0 if pod['host_network'] else 1)
        seen = set()
        for i in range(len(nodes)):
            signature = (tuple(used[i]), zone_of[i], tuple(sorted((k[0], v) for k, v in counts.items() if k[1] == i)))
            if signature in seen or any(a + b > limit for a, b, limit in zip(used[i], values, limits)) or not skew_ok(pod, i):
                continue
            seen.add(signature)
            used[i] = [a + b for a, b in zip(used[i], values)]
            counts[(pod['group'], i)] = counts.get((pod['group'], i), 0) + 1
            allocation.append((pod['name'], i))
            if search(index + 1):
                return True
            allocation.pop()
            counts[(pod['group'], i)] -= 1
            used[i] = [a - b for a, b in zip(used[i], values)]
        return False

    total = [sum(p['cpu_m'] for p in pods), sum(p['memory_mi'] for p in pods), len(pods),
             sum(0 if p['host_network'] else 1 for p in pods)]
    pinned_total = [sum(row[j] for row in used) for j in range(4)]
    names = ['CPU', 'memory', 'pod slots', 'pod IPs']
    reasons = [n for j, n in enumerate(names) if total[j] + pinned_total[j] > len(nodes) * limits[j]]
    demand = dict(cpu_m=total[0] + pinned_total[0], memory_mi=total[1] + pinned_total[1], pods=total[2] + pinned_total[2],
                  non_host_pods=total[3] + pinned_total[3])
    if reasons:
        return dict(feasible=False, demand=demand, reasons=reasons, placement=None)
    try:
        feasible = search(0)
    except OverflowError:
        return dict(feasible=False, demand=demand, reasons=['Placement search exhausted; treated as unsafe'], placement=None)
    return dict(feasible=feasible, demand=demand,
                reasons=[] if feasible else ['No placement satisfies node limits and topology spread'],
                placement=[dict(pod=n, node=i) for n, i in sorted(allocation)] if feasible else None)


def expand(entries, *, extra=()):
    pods = []
    for entry in list(entries) + list(extra):
        sizes = entry.get('pod_requests') or [(entry['cpu_m'], entry['memory_mi'])] * entry['replicas']
        if len(sizes) != entry['replicas']:
            raise ValueError(f"{entry['name']}: per-pod requests do not match replicas")
        for cpu_m, memory_mi in sizes:
            pods.append(dict(name=entry['name'], group=entry['name'], cpu_m=cpu_m, memory_mi=memory_mi,
                             host_network=entry.get('host_network', False), spread=entry.get('spread') or []))
    return pods


def cluster_pods(inv, *, with_tenant=True, with_drift=True):
    b = inv['budgets']
    entries = b['ha_addons'] + b['singletons'] + b['monitoring'] + inv['apps']
    if with_tenant:
        entries = entries + [inv['tenant']]
    if with_drift:
        entries = entries + inv['drift']
    return entries


def run_scenarios(inv, nodes, limits, cpu_key):
    """Steady, rolling, every-migration-Job and node-loss placement against one CPU basis."""
    base = cluster_pods(inv)
    out = {'steady': place(expand(base), nodes, limits, cpu_key)}
    rolling = {app['name']: place(expand(base, extra=[dict(app, replicas=app['surge'])]), nodes, limits, cpu_key)['feasible']
               for app in inv['apps']}
    out['rolling_update'] = dict(feasible=all(rolling.values()), per_workload=rolling, reasons=[k for k, v in rolling.items() if not v])
    jobs = {job['name']: place(expand(base, extra=[job]), nodes, limits, cpu_key) for job in inv['migrations']}
    worst = max(jobs.values(), key=lambda r: r.get('demand', {}).get('cpu_m', 0))
    out['migration_with_old_release'] = dict(
        feasible=all(r['feasible'] for r in jobs.values()), demand=worst.get('demand'),
        per_job={n: dict(feasible=r['feasible'], reasons=r['reasons']) for n, r in jobs.items()},
        reasons=sorted({x for r in jobs.values() for x in r['reasons']}))
    strict, degraded_rows = {}, {}
    for down in range(len(nodes)):
        survivors = [n for i, n in enumerate(nodes) if i != down]
        strict[down] = place(expand(base), survivors, limits, cpu_key)
        if not strict[down]['feasible']:
            # Degraded HA: only HA add-on replicas may stay Pending. Reported apart; never a strict pass.
            reduced = [dict(e, replicas=1) if e['name'] in HA_ADDONS else e for e in base]
            degraded_rows[down] = place(expand(reduced), survivors, limits, cpu_key)
    out['one_node_unavailable'] = dict(
        feasible=all(r['feasible'] for r in strict.values()),
        per_node={str(k): dict(feasible=v['feasible'], reasons=v['reasons']) for k, v in strict.items()},
        reasons=sorted({x for r in strict.values() for x in r['reasons']}))
    degraded_ok = all(strict[i]['feasible'] or degraded_rows[i]['feasible'] for i in strict)
    out['one_node_unavailable_degraded_ha'] = dict(
        feasible=degraded_ok, required=False, strict_pass=out['one_node_unavailable']['feasible'],
        note='HA add-on replicas may stay Pending; this is not a strict pass',
        per_node={str(k): dict(feasible=v['feasible'], reasons=v['reasons']) for k, v in degraded_rows.items()})
    return out


def evaluate_candidate(inv, shape, count):
    limits = node_budget(shape)
    nodes = [dict(zone=ZONES[i % 2], pinned=inv['budgets']['daemonsets']) for i in range(count)]
    allocatable = run_scenarios(inv, nodes, limits, 'cpu_m')
    sustained = run_scenarios(inv, nodes, limits, 'baseline_cpu_m')
    basis = 'requests vs per-node CPU baseline minus system reservations; no measured utilisation'
    scenarios = dict(allocatable)
    scenarios['sustained_flex_cpu'] = dict(sustained['steady'], basis=basis)
    scenarios['sustained_rolling_update'] = sustained['rolling_update']
    scenarios['sustained_migration_with_old_release'] = sustained['migration_with_old_release']
    scenarios['sustained_one_node_unavailable'] = sustained['one_node_unavailable']
    scenarios['sustained_one_node_unavailable_degraded_ha'] = sustained['one_node_unavailable_degraded_ha']
    # Informational: concurrent surge of every app is not an admitted operating mode.
    base = cluster_pods(inv)
    scenarios['simultaneous_all_app_surge_NOT_ADMITTED'] = dict(
        feasible=place(expand(base, extra=[dict(a, replicas=a['surge']) for a in inv['apps']]), nodes, limits)['feasible'],
        required=False)
    required = ('steady', 'sustained_flex_cpu', 'rolling_update', 'sustained_rolling_update', 'migration_with_old_release',
                'sustained_migration_with_old_release', 'one_node_unavailable', 'sustained_one_node_unavailable')
    for scenario in scenarios.values():
        scenario.pop('placement', None)
    degraded_only = [k for k in ('one_node_unavailable', 'sustained_one_node_unavailable')
                     if not scenarios[k]['feasible'] and scenarios[k + '_degraded_ha']['feasible']]
    return dict(node_allocatable=limits, scenarios=scenarios, scheduling_pass=all(scenarios[k]['feasible'] for k in required),
                failed=[k for k in required if not scenarios[k]['feasible']], degraded_ha_only=degraded_only)


# ------------------------------------------------------------------------ cost
def money(value):
    return str(D(value).quantize(D('.01'), rounding=ROUND_CEILING))


def hourly_rate(rates, shape, count):
    spec = SHAPES[shape]
    total = D(0)
    for row in rates:
        if row['name'].startswith(RESERVED_RATE_ROWS):
            continue
        rate, quantity = D(row['usd']), D(row['quantity'])
        if not rate.is_finite() or not quantity.is_finite() or rate < 0 or quantity < 0:
            raise ValueError('Invalid rate row')
        total += {'hour': rate * quantity, 'month': rate * quantity / 730, 'day': rate * quantity / 24}[row['basis']]
    # One 20 GiB root volume is already in the node/monitoring/tenant gp3 row; add the rest.
    return total + D(spec['rate']) * count + D('0.088') * 20 * (count - 1) / 730


def budget(rates, shape, count, credits=CREDITS, reserve=RESERVE, extra_hourly=D(0)):
    if credits != CREDITS or reserve != RESERVE:
        raise ValueError('Budget is fixed at $194.53 credits with a protected $50 reserve; review a new budget explicitly')
    if not D(extra_hourly).is_finite() or D(extra_hourly) < 0:
        raise ValueError('Operator/witness hourly cost must be finite and nonnegative')
    hourly = hourly_rate(rates, shape, count) + D(extra_hourly)
    rows = {}
    for hours in WINDOWS:
        envelope = hourly * hours + CONTINGENCY + TEARDOWN
        stress = envelope + RDS_SURPLUS_PER_HOUR * hours
        combined = stress * TAX_FACTOR
        rows[f'{hours}h'] = dict(
            hours=hours, expected_with_teardown=money(envelope), rds_surplus_stress=money(stress),
            stress_with_18pct_tax=money(combined), credits_remaining_expected=money(credits - D(money(envelope))),
            credits_remaining_stress_tax=money(credits - D(money(combined))),
            reserve_protected_expected=credits - D(money(envelope)) >= reserve,
            reserve_protected_stress_tax=credits - D(money(combined)) >= reserve)
    return dict(hourly_usd=str(hourly.quantize(D('.00001'))), windows=rows,
                price_status=SHAPES[shape]['price_status'], all_windows_protect_reserve=all(
                    r['reserve_protected_stress_tax'] for r in rows.values()))


def nonnegative_int(value, label):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f'{label} must be a nonnegative integer')
    return value


def nonnegative_money(value, label):
    try:
        number = D(str(value))
    except ArithmeticError as error:
        raise ValueError(f'{label} must be a decimal') from error
    if not number.is_finite() or number < 0:
        raise ValueError(f'{label} must be finite and nonnegative')
    return number


def operator_plan(placement, vcpu, operator_hourly, witness_hourly):
    """Operator placement and operator/witness cost are explicit inputs, never defaults."""
    if placement not in OPERATOR_PLACEMENTS:
        raise ValueError('Explicit operator placement required: ' + ' or '.join(OPERATOR_PLACEMENTS))
    vcpu = nonnegative_int(vcpu, 'Operator vCPU')
    operator_hourly = nonnegative_money(operator_hourly, 'Operator hourly cost')
    witness_hourly = nonnegative_money(witness_hourly, 'Witness hourly cost')
    if placement == 'separate_account' and vcpu:
        raise ValueError('Separate-account operator must not consume this account vCPU quota')
    if placement == 'in_account' and (vcpu < 1 or operator_hourly <= 0):
        raise ValueError('In-account operator needs positive vCPU and hourly cost')
    return dict(placement=placement, operator_vcpu=vcpu, operator_hourly_usd=str(operator_hourly),
                witness_hourly_usd=str(witness_hourly), extra_hourly=operator_hourly + witness_hourly)


def quota(count, shape, operator_vcpu=0):
    nonnegative_int(count, 'Worker count')
    nonnegative_int(operator_vcpu, 'Operator vCPU')
    workers = count * SHAPES[shape]['vcpu']
    required = workers + TENANT_VCPU + operator_vcpu
    status = 'CURRENT_8_VCPU' if required <= CURRENT_QUOTA_VCPU else (
        'PENDING_16_VCPU_ONLY' if required <= PENDING_QUOTA_VCPU else 'EXCEEDS_PENDING_QUOTA')
    return dict(worker_vcpu=workers, tenant_vcpu=TENANT_VCPU, operator_vcpu=operator_vcpu, required_vcpu=required,
                status=status, pending_quota_is_unapproved=status == 'PENDING_16_VCPU_ONLY')


def _hex(value, length):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{%d}' % length, value) is not None


def _number(value, positive=False):
    return (isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
            and (value > 0 if positive else value >= 0))


def _validate_rag(matrix, artifacts):
    if not isinstance(matrix, dict) or set(matrix) != set(RAG_CPUS):
        raise ValueError('RAG measurements must cover CPU matrix ' + '/'.join(RAG_CPUS))
    fixtures = set()
    for cpus in RAG_CPUS:
        if not isinstance(matrix[cpus], dict) or set(matrix[cpus]) != set(RAG_PHASES):
            raise ValueError(f'RAG CPU {cpus} must include sequential and concurrent runs')
        for phase in RAG_PHASES:
            run = matrix[cpus][phase]
            label = f'RAG {cpus}/{phase}'
            if not isinstance(run, dict) or run.get('phase') != phase or run.get('errors') != []:
                raise ValueError(f'{label}: run missing, wrong phase or reported errors')
            cgroup = run.get('cgroup') or {}
            if (run.get('cpu_max') != RAG_CPU_MAX[cpus] or not _number(cgroup.get('usage_usec'), True)
                    or not _number(cgroup.get('memory_peak_bytes'), True) or not _number(cgroup.get('nr_throttled'))
                    or not _number(run.get('startup_config_ms'), True)):
                raise ValueError(f'{label}: cgroup CPU limit or measurements missing')
            results = run.get('results')
            if not isinstance(results, list) or len(results) != 1 or not isinstance(results[0], dict) or not results[0]:
                raise ValueError(f'{label}: result missing')
            r = results[0]
            if cgroup['memory_peak_bytes'] > RAG_MEMORY_LIMIT_BYTES:
                raise ValueError(f'{label}: cgroup memory peak exceeds the 1 GiB limit')
            if phase == 'concurrent':
                if (not _number(r.get('queries'), True) or r.get('succeeded') != r.get('queries') or r.get('quality_failures') != 0
                        or r.get('capacity_rejected') != 0 or not _number(r.get('success_p95_ms'), True)
                        or r['success_p95_ms'] > RAG_MAX_P95_MS):
                    raise ValueError(f'{label}: concurrent queries did not all succeed within the p95 budget')
            elif (r.get('quality') != 'PASS' or not isinstance(r.get('backend'), str) or not r['backend']
                    or not _number(r.get('queries'), True) or not _number(r.get('rss_mib'), True) or r['rss_mib'] > RAG_MAX_RSS_MIB
                    or not _number(r.get('p95_ms'), True) or r['p95_ms'] > RAG_MAX_P95_MS or not _number(r.get('median_ms'), True)):
                raise ValueError(f'{label}: sequential retrieval quality or metrics missing or over budget')
            if not _hex(run.get('fixture_sha256'), 64) or not _hex(run.get('verifier_sha256'), 64):
                raise ValueError(f'{label}: release fixture hashes missing')
            fixtures.add((run['fixture_sha256'], run['verifier_sha256']))
            if f'rag-{cpus}-{phase}' not in artifacts:
                raise ValueError(f'{label}: artifact reference missing')
    if len(fixtures) != 1:
        raise ValueError('RAG runs used differing release fixtures')


def _validate_frontend(front):
    if (not isinstance(front, dict) or front.get('status') != 'MEASURED' or front.get('failures') != 0
            or front.get('non_2xx') != 0 or not _number(front.get('requests'), True) or not _number(front.get('concurrency'), True)
            or not _number(front.get('p95_ms'), True) or not _number(front.get('throughput_rps'), True)
            or not _number(front.get('peak_cpu_percent_of_one_core')) or not _number(front.get('peak_memory_mib'), True)
            or not _number(front.get('samples'), True)):
        raise ValueError('Frontend measurement incomplete: success, latency, CPU and memory metrics are all required')


def _sha256_confined(root, relative):
    return hashlib.sha256(confined_file(root, relative).read_bytes()).hexdigest()


def _verify_files(evidence, artifact_root, helper_root):
    """Recompute helper and artifact hashes from the files themselves and require each artifact to equal
    the measurement embedded in the evidence; recorded hashes alone are never trusted."""
    for name, recorded in evidence['helpers'].items():
        if _sha256_confined(helper_root, name) != recorded:
            raise ValueError(f'Helper {name} hash does not match the file')
    artifacts, measurements = evidence['artifacts'], evidence['measurements']
    if set(artifacts) != set(EVIDENCE_ARTIFACTS):
        raise ValueError('Artifacts must be exactly the RAG matrix and frontend measurements')
    for name, item in artifacts.items():
        if _sha256_confined(artifact_root, item['path']) != item['sha256']:
            raise ValueError(f'Artifact {name} hash does not match the file')
        embedded = measurements['frontend'] if name == 'frontend' else (
            lambda c, p: measurements['aiops_rag'][c][p])(*name[4:].rsplit('-', 1))
        if json.loads(confined_file(artifact_root, item['path']).read_bytes()) != embedded:
            raise ValueError(f'Artifact {name} content differs from the embedded measurement')


def validate_benchmark_evidence(evidence, *, artifact_root, helper_root=ROOT, run_id=EXPECTED_RUN_ID,
                                run_attempt=EXPECTED_RUN_ATTEMPT, revision=EXPECTED_REVISION,
                                contract_sha256=EXPECTED_CONTRACT_SHA256):
    """Evidence must carry provenance, identities, measurements and artifacts for the signed release.
    Boolean-only claims are never accepted; any mismatch is rejected, never reinterpreted."""
    if not isinstance(evidence, dict):
        raise ValueError('Benchmark evidence must be an object')
    if (run_id, run_attempt, revision, contract_sha256) != (
            EXPECTED_RUN_ID, EXPECTED_RUN_ATTEMPT, EXPECTED_REVISION, EXPECTED_CONTRACT_SHA256):
        raise ValueError('Benchmark evidence binding is fixed to the reviewed signed release')
    release = evidence.get('release')
    if (not isinstance(release, dict) or str(release.get('run_id')) != run_id or str(release.get('run_attempt')) != run_attempt
            or release.get('revision') != revision or release.get('contract_sha256') != contract_sha256):
        raise ValueError('Benchmark evidence is not bound to the signed release run, attempt, revision and contract')
    signature = evidence.get('contract_signature')
    if (not isinstance(signature, dict) or signature.get('verified') is not True or signature.get('tool') != 'cosign verify-blob'
            or signature.get('contract_sha256') != contract_sha256 or not _hex(signature.get('bundle_sha256'), 64)):
        raise ValueError('Benchmark evidence lacks a recorded contract signature verification')
    provenance, identities = evidence.get('provenance'), evidence.get('identities')
    if (not isinstance(provenance, dict) or not isinstance(identities, dict) or not provenance
            or set(provenance) != set(identities) or not {'aiops-rag', 'frontend'} <= set(identities)):
        raise ValueError('Signed provenance and observed image identities must cover the same services')
    for service, identity in identities.items():
        image_id = (provenance[service] or {}).get('image_id')
        if (not isinstance(identity, dict) or not re.fullmatch(r'sha256:[0-9a-f]{64}', str(image_id))
                or identity.get('image_id') != image_id or identity.get('platform') != 'linux/amd64'
                or not re.fullmatch(r'[a-z0-9][a-z0-9./_-]*@sha256:[0-9a-f]{64}', str(identity.get('image')))):
            raise ValueError(f'Image identity for {service} does not match signed provenance')
    if evidence.get('image_identity_verified') is not True:
        raise ValueError('Benchmark evidence lacks verified image identity')
    helpers = evidence.get('helpers')
    if not isinstance(helpers, dict) or set(helpers) != set(EVIDENCE_HELPERS) or not all(_hex(v, 64) for v in helpers.values()):
        raise ValueError('Helper script signatures (SHA-256) required')
    artifacts = evidence.get('artifacts')
    if not isinstance(artifacts, dict) or not artifacts:
        raise ValueError('Artifact references required')
    for name, item in artifacts.items():
        parts = relative_parts(item.get('path') if isinstance(item, dict) else None)
        if parts[0] != 'evidence' or len(parts) != 2 or not _hex(item.get('sha256'), 64):
            raise ValueError(f'Artifact {name} path or hash invalid')
    measurements = evidence.get('measurements')
    if not isinstance(measurements, dict):
        raise ValueError('Measurements required')
    _validate_rag(measurements.get('aiops_rag'), artifacts)
    _validate_frontend(measurements.get('frontend'))
    if 'frontend' not in artifacts:
        raise ValueError('Frontend artifact reference missing')
    _verify_files(evidence, artifact_root, helper_root)
    return True


def evaluate(app_docs, tenant_docs, rates, *, operator_placement=None, operator_vcpu=0, operator_hourly_usd=None,
             witness_hourly_usd=None, shapes=None, benchmark_evidence=None, artifact_root=None, budgets=None, input_label=FIXTURE_LABEL):
    plan = operator_plan(operator_placement, operator_vcpu, operator_hourly_usd, witness_hourly_usd)
    if input_label not in (FIXTURE_LABEL, REVIEWED_LABEL):
        raise ValueError('Unknown input label')
    inv = build_inventory(app_docs, tenant_docs, budgets)
    evidence_status = 'ABSENT'
    if benchmark_evidence is not None:
        if artifact_root is None:
            raise ValueError('artifact_root is required to verify benchmark evidence files')
        validate_benchmark_evidence(benchmark_evidence, artifact_root=artifact_root)
        evidence_status = 'BOUND_TO_RELEASE_REQUIRES_REVIEW'
    candidates = []
    for shape in shapes or SHAPES:
        spec = SHAPES[shape]
        for count in range(2, PENDING_QUOTA_VCPU // spec['vcpu'] + 1):
            q = quota(count, shape, plan['operator_vcpu'])
            if q['status'] == 'EXCEEDS_PENDING_QUOTA':
                continue
            fit = evaluate_candidate(inv, shape, count)
            cost = budget(rates, shape, count, extra_hourly=plan['extra_hourly'])
            reasons = [f'scheduling:{k}' for k in fit['failed']]
            if not cost['all_windows_protect_reserve']:
                reasons.append('budget:reserve_not_protected_in_all_24_48_96h_windows')
            if not spec['documented_eligible']:
                reasons.append('eligibility:shape_not_in_documented_free_plan_list')
            reasons.append('eligibility:account_feature_credit_coverage_unverified')
            reasons.append('tenant:quota_distribution_unverified')
            if q['pending_quota_is_unapproved']:
                reasons.append('quota:requires_unapproved_pending_16_vcpu_increase')
            hard = [r for r in reasons if not r.startswith(('eligibility:account', 'quota:', 'tenant:'))]
            candidates.append(dict(shape=shape, workers=count, quota=q, price_hourly_usd=spec['rate'], fit=fit, cost=cost,
                                   eligibility='PROVISIONAL_UNVERIFIED', tenant_distribution=TENANT_DISTRIBUTION, rejection_reasons=reasons,
                                   disposition=('REJECTED' if hard else 'PROVISIONAL_CANDIDATE_PENDING_EVIDENCE')))
    workloads = {a['name']: a for a in inv['apps'] + inv['drift']}
    return dict(
        deployment_verdict='NO-GO', benchmark_evidence=evidence_status, input_source=input_label,
        operator=dict(placement=plan['placement'], vcpu=plan['operator_vcpu'], operator_hourly_usd=plan['operator_hourly_usd'],
                      witness_hourly_usd=plan['witness_hourly_usd']),
        credits_usd=str(CREDITS), protected_reserve_usd=str(RESERVE), deployment_allowance_usd=str(ALLOWANCE),
        quotas=dict(current_vcpu=CURRENT_QUOTA_VCPU, pending_vcpu_unapproved=PENDING_QUOTA_VCPU),
        platform_capabilities={k: dict(status='RENDERED_PRESENT_PLACEMENT_PER_CANDIDATE_ONLY', workloads=list(v))
                               for k, v in CAPABILITY_WORKLOADS.items()},
        supporting_functionality={k: dict(status='RENDERED_PRESENT_PLACEMENT_PER_CANDIDATE_ONLY', workloads=list(v),
                                          role='supports the platform capabilities; not one of the four')
                                  for k, v in SUPPORTING_WORKLOADS.items()},
        derived_workloads=[{k: v for k, v in w.items() if k in ('name', 'kind', 'replicas', 'surge', 'cpu_m', 'memory_mi',
                            'sidecars', 'init', 'source')} for w in inv['apps'] + inv['drift'] + inv['migrations'] + [inv['tenant']]],
        candidates=candidates,
        blockers=['Account Free Plan/credit/line-item eligibility unverified', 'Prices are recorded or derived, not re-quoted',
                  '16-vCPU quota increase pending, not applied', 'No measured sustained utilisation under Flex baseline',
                  'Live node allocatable, CNI maxPods, AZ-bound PVCs and sidecars unobserved',
                  'Add-on, controller, Argo CD and monitoring requests are reviewed budgets, not rendered manifests',
                  'Tenant pod-shape distribution is unverified: a ResourceQuota bounds totals, not pod sizes',
                  'Signed-release exact-image benchmark evidence must pass before any GO']
        + (['Inputs are provisional test fixtures, not operator-reviewed rendered manifests'] if input_label == FIXTURE_LABEL else []),
        limitations=['Placement is an existential offline model, necessary but not sufficient for the Kubernetes scheduler',
                     'Only hostname/zone DoNotSchedule spread is modelled; affinity, nodeSelector and hostPort fail closed',
                     'Tenant pods are modelled as an even split of the admitted quota; that is an assumption, not proof of schedulability (UNVERIFIED)',
                     'Requests are never reduced without measurements',
                     'Migration Jobs are evaluated one at a time against the old release; serialisation is an operator procedure'])


def load_reviewed_inputs(path):
    """Operator-reviewed rendered manifests: {review:{reviewer,source}, app_docs:[...], tenant_docs:[...]}."""
    data = json.loads(read_operator_bytes(path))
    review = data.get('review') if isinstance(data, dict) else None
    if (not isinstance(review, dict) or not all(isinstance(review.get(k), str) and review[k].strip() for k in ('reviewer', 'source'))
            or not isinstance(data.get('app_docs'), list) or not isinstance(data.get('tenant_docs'), list)):
        raise ValueError('Reviewed inputs need review.reviewer, review.source, app_docs and tenant_docs')
    return data['app_docs'], data['tenant_docs']


def load_rendered_inputs():
    """Render the reviewed portfolio fixtures offline (the same renderers the tests use)."""
    tests = ROOT / 'tests'
    sys.path.insert(0, str(tests))
    try:
        profile = runpy.run_path(str(tests / 'test_portfolio_profile.py'))
        app_docs = profile['base']['renderer'].render(profile['portfolio_config']())
    finally:
        sys.path.remove(str(tests))
    tenant = runpy.run_path(str(ROOT / 'scripts/render-tenant-isolation.py'))['render']
    inputs = json.loads((ROOT / 'tests/fixtures/tenant-isolation-inputs.json').read_text())
    inputs = dict(copy.deepcopy(inputs), capacity_profile='portfolio')
    return app_docs, tenant(inputs)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inputs', type=operator_path, default=ROOT / 'deploy/portfolio/cost-inputs.json')
    parser.add_argument('--rendered-inputs', type=operator_path, help='Reviewed rendered manifests (default: provisional fixtures)')
    parser.add_argument('--validate-evidence-only', action='store_true',
                        help='Validate --benchmark-evidence (hashes, provenance, RAG, frontend) and exit; evaluates nothing')
    parser.add_argument('--artifact-root', type=operator_path, help='Workspace root of evidence/ (default: evidence file parent/..)')
    parser.add_argument('--operator-placement', choices=OPERATOR_PLACEMENTS)
    parser.add_argument('--operator-vcpu', type=int, default=0, help='In-account operator vCPU (0 for a separate account)')
    parser.add_argument('--operator-hourly-usd')
    parser.add_argument('--witness-hourly-usd')
    parser.add_argument('--benchmark-evidence', type=operator_path)
    args = parser.parse_args()
    if args.validate_evidence_only:
        if not args.benchmark_evidence:
            parser.error('--validate-evidence-only requires --benchmark-evidence')
        try:
            root = args.artifact_root or Path(args.benchmark_evidence).absolute().parent.parent
            validate_benchmark_evidence(json.loads(read_operator_bytes(args.benchmark_evidence)), artifact_root=root)
        except (OSError, KeyError, ValueError, TypeError, AttributeError, ArithmeticError) as error:
            parser.exit(2, f'NO-GO: evidence invalid: {error}\n')
        print('Evidence valid and bound to the signed release. Measurement only; deployment remains NO-GO.')
        raise SystemExit(0)
    missing = [n for n in ('operator_placement', 'operator_hourly_usd', 'witness_hourly_usd') if getattr(args, n) is None]
    if missing:
        parser.error('required: ' + ', '.join('--' + n.replace('_', '-') for n in missing))
    try:
        label = REVIEWED_LABEL if args.rendered_inputs else FIXTURE_LABEL
        docs, tenant_docs = load_reviewed_inputs(args.rendered_inputs) if args.rendered_inputs else load_rendered_inputs()
        evidence = json.loads(read_operator_bytes(args.benchmark_evidence)) if args.benchmark_evidence else None
        result = evaluate(docs, tenant_docs, json.loads(read_operator_bytes(args.inputs))['rates'],
                          operator_placement=args.operator_placement, operator_vcpu=args.operator_vcpu,
                          operator_hourly_usd=args.operator_hourly_usd, witness_hourly_usd=args.witness_hourly_usd,
                          benchmark_evidence=evidence, input_label=label,
                          artifact_root=args.artifact_root or (Path(args.benchmark_evidence).absolute().parent.parent
                                                               if args.benchmark_evidence else None))
    except (OSError, KeyError, ValueError, TypeError, ArithmeticError) as error:
        parser.exit(2, f'NO-GO: {error}\n')
    print(json.dumps(result, indent=2))
    raise SystemExit(2)
