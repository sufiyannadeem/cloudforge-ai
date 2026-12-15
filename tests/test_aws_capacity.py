"""AWS capacity regressions: offline, no AWS calls, no image pulls."""
import copy
import importlib.util
import json
import os
import hashlib
import runpy
import tempfile
import time
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cap = load('aws_capacity', 'aws-capacity-validation.py')
bench = load('aws_benchmark', 'aws-capacity-benchmark.py')
RATES = json.loads((ROOT / 'deploy/portfolio/cost-inputs.json').read_text())['rates']
REV = cap.EXPECTED_REVISION
SHA = cap.EXPECTED_CONTRACT_SHA256
OP = dict(operator_placement='separate_account', operator_hourly_usd='0', witness_hourly_usd='0')


@pytest.fixture(scope='module')
def rendered():
    return cap.load_rendered_inputs()


@pytest.fixture(scope='module')
def report(rendered):
    return cap.evaluate(*rendered, RATES, **OP)


def candidate(report, shape, workers):
    return next(c for c in report['candidates'] if c['shape'] == shape and c['workers'] == workers)


def pod(containers, init=()):
    return {'containers': [dict(name=n, resources={'requests': r}) for n, r in containers],
            'initContainers': [dict(name=n, resources={'requests': r}, **extra) for n, r, extra in init]}


# --- derivation from rendered manifests -------------------------------------
def test_requests_derive_from_rendered_manifests(report):
    by_name = {w['name']: w for w in report['derived_workloads']}
    assert by_name['frontend']['cpu_m'] == 200 and by_name['frontend']['memory_mi'] == 384  # 100+50 sidecar + 50/64 reserve
    assert by_name['aiops-service']['memory_mi'] == 576 and by_name['aiops-service']['replicas'] == 1
    assert by_name['cloudforge-drift']['kind'] == 'CronJob'
    assert by_name['tenant-admitted-peak']['replicas'] == 4
    assert sum(1 for w in by_name.values() if w['kind'] == 'Job') == 5
    assert set(report['platform_capabilities']) == {'internal-ai-devops-platform', 'ai-kubernetes-agent', 'ai-cloud-cost-detective',
                                                    'terraform-drift-detection'}
    assert set(report['supporting_functionality']) == {'aiops-rag'}


def test_init_and_sidecar_requests_are_effective_pod_requests():
    base = {'cpu': '100m', 'memory': '128Mi'}
    sidecar = pod([('app', base)], [('proxy', {'cpu': '50m', 'memory': '64Mi'}, {'restartPolicy': 'Always'})])
    assert cap.pod_requests(sidecar, 'x')['cpu_m'] == 150 and cap.pod_requests(sidecar, 'x')['memory_mi'] == 192
    heavy_init = pod([('app', base)], [('migrate', {'cpu': '1', 'memory': '1Gi'}, {})])
    result = cap.pod_requests(heavy_init, 'x')
    assert result['cpu_m'] == 1000 and result['memory_mi'] == 1024 and result['init'] == ['migrate']


def test_unbounded_container_is_rejected_not_assumed_zero():
    with pytest.raises(ValueError, match='unbounded'):
        cap.pod_requests({'containers': [{'name': 'app', 'resources': {}}]}, 'x')
    limits_only = {'containers': [{'name': 'a', 'resources': {'limits': {'cpu': '1', 'memory': '1Gi'}}}]}
    assert cap.pod_requests(limits_only, 'x')['cpu_m'] == 1000  # requests default to limits


def test_hpa_max_replicas_sets_peak_replicas(rendered):
    docs = copy.deepcopy(rendered[0])
    for doc in docs:
        if doc['kind'] == 'HorizontalPodAutoscaler' and doc['metadata']['name'] == 'frontend':
            doc['spec']['maxReplicas'] = 2
    workloads, _ = cap.derive_workloads(docs)
    assert next(w for w in workloads if w['name'] == 'frontend')['replicas'] == 2


@pytest.mark.parametrize('missing', ['finops-service', 'infrastructure-service', 'aiops-service'])
def test_dropping_a_platform_capability_is_rejected(rendered, missing):
    docs = [d for d in rendered[0] if not (d['kind'] == 'Deployment' and d['metadata']['name'] == missing)]
    with pytest.raises(ValueError, match='missing required workloads'):
        cap.build_inventory(docs, rendered[1])


def test_dropping_drift_or_migrations_is_rejected(rendered):
    with pytest.raises(ValueError, match='terraform-drift'):
        cap.build_inventory([d for d in rendered[0] if d['kind'] != 'CronJob'], rendered[1])
    with pytest.raises(ValueError, match='migration'):
        cap.build_inventory([d for d in rendered[0] if d['kind'] != 'Job'], rendered[1])


def test_tenant_quota_required_and_split(rendered):
    with pytest.raises(ValueError, match='ResourceQuota'):
        cap.derive_tenant([d for d in rendered[1] if d['kind'] != 'ResourceQuota'])
    tenant = cap.derive_tenant(rendered[1])
    assert tenant['quota'] == dict(pods=4, cpu_m=400, memory_mi=512)


def test_non_forbid_cronjob_doubles_concurrent_drift_demand(rendered):
    docs = copy.deepcopy(rendered[0])
    next(d for d in docs if d['kind'] == 'CronJob')['spec']['concurrencyPolicy'] = 'Allow'
    _, jobs = cap.derive_workloads(docs)
    assert next(j for j in jobs if j['kind'] == 'CronJob')['replicas'] == 2


# --- placement safety -------------------------------------------------------
def node(zone='a'):
    return dict(zone=zone, pinned=[])


LIMITS = dict(cpu_m=1000, memory_mi=1000, pods=10, pod_ips=10, baseline_cpu_m=400)


def pods_of(name, count, cpu=100, spread=None):
    return [dict(name=name, group=name, cpu_m=cpu, memory_mi=10, host_network=False, spread=spread or [])
            for _ in range(count)]


def test_required_spread_blocks_colocation_when_other_domain_is_full():
    spread = [('node', 1)]
    full = dict(zone='b', pinned=[dict(name='ds', cpu_m=990, memory_mi=1, host_network=True)])
    assert cap.place(pods_of('ha', 2, spread=spread), [node('a'), node('b')], LIMITS)['feasible']
    # Both replicas fit on node a by resources alone, but maxSkew 1 against the empty-but-full node b forbids it.
    assert not cap.place(pods_of('ha', 2, spread=spread), [node('a'), full], LIMITS)['feasible']
    assert cap.place(pods_of('plain', 2), [node('a'), full], LIMITS)['feasible']


def test_pod_ip_and_slot_exhaustion_blocks_placement():
    limits = dict(LIMITS, pod_ips=1)
    assert not cap.place(pods_of('a', 3), [node(), node()][:1], limits)['feasible']
    assert not cap.place(pods_of('a', 3), [node()], dict(LIMITS, pods=2))['feasible']


def test_sustained_flex_baseline_is_distinct_from_allocatable():
    assert cap.place(pods_of('a', 5), [node()], LIMITS)['feasible']  # 500m allocatable
    assert not cap.place(pods_of('a', 5), [node()], LIMITS, cpu_key='baseline_cpu_m')['feasible']  # 400m baseline


def test_daemonset_overhead_is_subtracted_per_node():
    heavy = dict(name='ds', cpu_m=950, memory_mi=1, host_network=True)
    assert not cap.place(pods_of('a', 1, cpu=100), [dict(zone='a', pinned=[heavy])], LIMITS)['feasible']


def test_search_exhaustion_fails_closed(monkeypatch):
    monkeypatch.setattr(cap, 'SEARCH_STEP_LIMIT', 1)
    result = cap.place(pods_of('a', 4), [node(), node()], LIMITS)
    assert not result['feasible'] and 'exhausted' in result['reasons'][0]


# --- candidate scenarios ----------------------------------------------------
def test_three_m7i_flex_workers_match_prior_demand_and_fail_flex_and_outage(report):
    c = candidate(report, 'm7i-flex.large', 3)
    steady = c['fit']['scenarios']['steady']
    assert steady['demand']['cpu_m'] == 4910 and steady['feasible']
    assert c['fit']['scenarios']['migration_with_old_release']['demand']['cpu_m'] == 5110
    assert not c['fit']['scenarios']['sustained_flex_cpu']['feasible']  # 4910m vs 2400m baseline floor
    assert not c['fit']['scenarios']['one_node_unavailable']['feasible']
    assert c['quota']['status'] == 'CURRENT_8_VCPU' and c['disposition'] == 'REJECTED'


def test_two_small_nodes_fail_memory_and_c7i_half_memory_fails(report):
    assert 'steady' in candidate(report, 'm7i-flex.large', 2)['fit']['failed']
    assert 'steady' in candidate(report, 'c7i-flex.large', 3)['fit']['failed']
    assert 'steady' in candidate(report, 't3.small', 7)['fit']['failed']


def test_all_app_surge_is_not_an_admitted_mode(report):
    scenario = candidate(report, 'm7i-flex.large', 3)['fit']['scenarios']['simultaneous_all_app_surge_NOT_ADMITTED']
    assert scenario['required'] is False and not scenario['feasible']


def test_no_candidate_is_ever_go_and_verdict_stays_no_go(report):
    assert report['deployment_verdict'] == 'NO-GO'
    assert all(c['eligibility'] == 'PROVISIONAL_UNVERIFIED' for c in report['candidates'])
    assert all(c['disposition'] != 'GO' for c in report['candidates'])
    assert any('eligibility:account_feature_credit_coverage_unverified' in c['rejection_reasons'] for c in report['candidates'])


# --- quota ------------------------------------------------------------------
def test_quota_includes_tenant_and_operator_overhead():
    assert cap.quota(3, 'm7i-flex.large')['required_vcpu'] == 8
    assert cap.quota(3, 'm7i-flex.large')['status'] == 'CURRENT_8_VCPU'
    assert cap.quota(3, 'm7i-flex.large', operator_vcpu=2)['status'] == 'PENDING_16_VCPU_ONLY'
    assert cap.quota(4, 'm7i-flex.large')['pending_quota_is_unapproved']
    assert cap.quota(7, 'm7i-flex.large', operator_vcpu=2)['status'] == 'EXCEEDS_PENDING_QUOTA'


def test_pending_quota_candidates_are_flagged_unapproved(report):
    pending = candidate(report, 'm7i-flex.large', 4)
    assert 'quota:requires_unapproved_pending_16_vcpu_increase' in pending['rejection_reasons']
    assert all(c['quota']['required_vcpu'] <= 16 for c in report['candidates'])


def test_operator_overhead_removes_current_quota_candidates(rendered):
    result = cap.evaluate(*rendered, RATES, operator_placement='in_account', operator_vcpu=2, operator_hourly_usd='0.05',
                          witness_hourly_usd='0.01', shapes=['m7i-flex.large'])
    assert not any(c['quota']['status'] == 'CURRENT_8_VCPU' and c['workers'] == 3 for c in result['candidates'])


# --- budget -----------------------------------------------------------------
def test_budget_windows_and_reserve_arithmetic(report):
    windows = candidate(report, 'm7i-flex.large', 3)['cost']['windows']
    assert set(windows) == {'24h', '48h', '96h', '108h'}
    assert windows['24h']['stress_with_18pct_tax'] == '43.06'
    assert windows['96h']['stress_with_18pct_tax'] == '115.58'
    assert windows['96h']['credits_remaining_stress_tax'] == '78.95'
    assert report['deployment_allowance_usd'] == '144.53' and report['protected_reserve_usd'] == '50'


def test_budget_flags_reserve_breach_at_96_hours(report):
    big = candidate(report, 'm7i-flex.large', 7)['cost']
    assert big['windows']['24h']['reserve_protected_stress_tax']
    assert not big['windows']['96h']['reserve_protected_stress_tax'] and not big['all_windows_protect_reserve']
    assert 'budget:reserve_not_protected_in_all_24_48_96h_windows' in candidate(report, 'm7i-flex.large', 7)['rejection_reasons']


@pytest.mark.parametrize('credits,reserve', [(cap.D('194.68'), cap.D('50')), (cap.D('194.53'), cap.D('25'))])
def test_budget_envelope_cannot_be_widened(credits, reserve):
    with pytest.raises(ValueError, match='194.53'):
        cap.budget(RATES, 'm7i-flex.large', 3, credits, reserve)


@pytest.mark.parametrize('bad', ['NaN', '-1', 'Infinity'])
def test_invalid_rates_rejected(bad):
    rates = copy.deepcopy(RATES)
    rates[0]['usd'] = bad
    with pytest.raises((ValueError, ArithmeticError)):
        cap.budget(rates, 'm7i-flex.large', 3)


def test_unverified_price_status_is_explicit(report):
    assert candidate(report, 'm7i-flex.xlarge', 2)['cost']['price_status'] == 'DERIVED_2X_LARGE_UNVERIFIED'
    assert 'eligibility:shape_not_in_documented_free_plan_list' in candidate(report, 'm7i-flex.xlarge', 2)['rejection_reasons']
    assert candidate(report, 'm7i-flex.large', 3)['cost']['price_status'].endswith('NOT_REVERIFIED')


# --- release/evidence binding -----------------------------------------------
def rag_run(cpus, phase):
    result = ({'queries': 40, 'succeeded': 40, 'quality_failures': 0, 'capacity_rejected': 0, 'success_p95_ms': 120.0}
              if phase == 'concurrent' else {'backend': 'onnx', 'queries': 20, 'rss_mib': 300.0, 'p95_ms': 90.0, 'median_ms': 40.0,
                                             'quality': 'PASS'})
    return dict(phase=phase, cpu_max=cap.RAG_CPU_MAX[cpus], fixture_sha256='1' * 64, verifier_sha256='2' * 64,
                startup_config_ms=900.0, wall_ms=2000.0, errors=[], results=[result],
                cgroup=dict(usage_usec=10, nr_throttled=0, throttled_usec=0, memory_peak_bytes=5))


FRONTEND = dict(status='MEASURED', failures=0, non_2xx=0, requests=300, concurrency=4, p95_ms=40.0, throughput_rps=90.0,
                peak_cpu_percent_of_one_core=30.0, peak_memory_mib=120.0, samples=5)


ART = Path(tempfile.mkdtemp(prefix='cap-evidence-'))


def seal(value):
    """Write each conforming artifact file from the (possibly mutated) measurement and record its real hash."""
    (ART / 'evidence').mkdir(exist_ok=True)
    rag = value['measurements'].get('aiops_rag') or {}
    for name, item in value['artifacts'].items():
        if item.get('path') != f'evidence/{name}.json' or not (name == 'frontend' or name.startswith('rag-')):
            continue
        if name == 'frontend':
            data = value['measurements']['frontend']
        else:
            cpus, phase = name[4:].rsplit('-', 1)
            if phase not in rag.get(cpus, {}):
                continue
            data = rag[cpus][phase]
        raw = json.dumps(data).encode()
        (ART / item['path']).write_bytes(raw)
        item['sha256'] = hashlib.sha256(raw).hexdigest()


def check(value, **kwargs):
    return cap.validate_benchmark_evidence(value, artifact_root=ART, **kwargs)


def evidence(mutate=None, **release):
    services = ('aiops-rag', 'frontend')
    image_id = 'sha256:' + 'f' * 64
    value = dict(
        release=dict(dict(run_id='46601095177', run_attempt='3', revision=REV, contract_sha256=SHA), **release),
        contract_signature=dict(verified=True, tool='cosign verify-blob', contract_sha256=SHA, bundle_sha256='3' * 64),
        provenance={s: dict(image_id=image_id) for s in services}, image_identity_verified=True,
        identities={s: dict(image=f'ghcr.io/o/r/{s}@sha256:' + 'e' * 64, image_id=image_id, platform='linux/amd64') for s in services},
        helpers={h: bench.sha256_file(ROOT / h) for h in cap.EVIDENCE_HELPERS},
        artifacts={**{f'rag-{c}-{p}': dict(path=f'evidence/rag-{c}-{p}.json', sha256='5' * 64)
                      for c in cap.RAG_CPUS for p in cap.RAG_PHASES}, 'frontend': dict(path='evidence/frontend.json', sha256='5' * 64)},
        measurements=dict(aiops_rag={c: {p: rag_run(c, p) for p in cap.RAG_PHASES} for c in cap.RAG_CPUS}, frontend=dict(FRONTEND)))
    if mutate:
        mutate(value)
    seal(value)
    return value


def test_evidence_must_match_signed_release():
    assert check(evidence())
    assert (cap.EXPECTED_RUN_ID, cap.EXPECTED_RUN_ATTEMPT) == ('46601095177', '3')
    for bad in (dict(run_id='1'), dict(run_attempt='2'), dict(revision='c' * 40), dict(contract_sha256='d' * 64)):
        with pytest.raises(ValueError):
            check(evidence(**bad))
    with pytest.raises(ValueError):  # callers cannot rebind the pinned release
        check(evidence(revision='c' * 40), revision='c' * 40)


def test_boolean_only_evidence_is_rejected():
    boolean_only = dict(release=evidence()['release'], contract_signature_verified=True, image_identity_verified=True)
    with pytest.raises(ValueError):
        check(boolean_only)


@pytest.mark.parametrize('mutate', [
    lambda e: e['contract_signature'].update(bundle_sha256='x'),
    lambda e: e['identities']['frontend'].update(image_id='sha256:' + '0' * 64),
    lambda e: e['identities']['frontend'].update(platform='linux/arm64'),
    lambda e: e['identities'].pop('frontend'),
    lambda e: e.update(image_identity_verified=False),
    lambda e: e['helpers'].pop('scripts/batch-12-rag-benchmark.py'),
    lambda e: e['artifacts']['frontend'].update(path='/etc/passwd'),
    lambda e: e['artifacts']['frontend'].update(path='evidence/../x'),
    lambda e: e['artifacts']['frontend'].update(path='other/frontend.json'),
    lambda e: e['artifacts'].pop('rag-0.25-concurrent'),
    lambda e: e['measurements']['aiops_rag'].pop('0.4'),
    lambda e: e['measurements']['aiops_rag']['0.25'].pop('sequential'),
    lambda e: e['measurements']['aiops_rag']['0.8']['concurrent'].update(errors=['OOM']),
    lambda e: e['measurements']['aiops_rag']['0.8']['concurrent'].update(cpu_max='max 100000'),
    lambda e: e['measurements']['aiops_rag']['0.8']['concurrent']['results'][0].update(capacity_rejected=1),
    lambda e: e['measurements']['aiops_rag']['0.8']['concurrent']['results'][0].update(succeeded=39),
    lambda e: e['measurements']['aiops_rag']['0.4']['sequential'].update(results=[]),
    lambda e: e['measurements']['aiops_rag']['0.4']['sequential'].update(fixture_sha256='9' * 64),
    lambda e: e['measurements']['aiops_rag']['0.4']['sequential']['cgroup'].update(memory_peak_bytes=0),
    lambda e: e['measurements']['frontend'].update(status='BLOCKED'),
    lambda e: e['measurements']['frontend'].update(failures=1),
    lambda e: e['measurements']['frontend'].update(p95_ms=None),
    lambda e: e['measurements']['frontend'].update(peak_memory_mib=None),
    lambda e: e['measurements']['frontend'].update(peak_cpu_percent_of_one_core=None),
])
def test_incomplete_or_mismatched_evidence_is_rejected(mutate):
    with pytest.raises(ValueError):
        check(evidence(mutate))


def test_bound_evidence_still_leaves_no_go(rendered):
    result = cap.evaluate(*rendered, RATES, **OP, benchmark_evidence=evidence(), artifact_root=ART, shapes=['m7i-flex.large'])
    assert result['deployment_verdict'] == 'NO-GO' and result['benchmark_evidence'].startswith('BOUND')


# --- benchmark release verification ------------------------------------------
class FakeRelease(dict):
    def __init__(self, manifest):
        super().__init__(verify_contract=self.contract, verify_manifest=self.manifest_check)
        self.manifest, self.calls = manifest, []

    def contract(self, *args):
        self.calls.append('contract')
        return self.manifest

    def manifest_check(self, *args, **kwargs):
        self.calls.append(('manifest', kwargs))


def good_manifest(**changes):
    value = dict(revision=REV, run_id='46601095177', run_attempt='3', publication=dict(scope='synthetic-portfolio-only'))
    value.update(changes)
    return value


def verify(manifest, **overrides):
    args = dict(contract='c', bundle='b', contract_sha256=SHA, repository='o/r', revision=REV,
                run_id='46601095177', run_attempt='3', profile='portfolio')
    args.update(overrides)
    release = FakeRelease(manifest)
    return bench.verify_release(*args.values(), release=release), release


def test_good_release_verifies_contract_then_every_image():
    manifest, release = verify(good_manifest())
    assert manifest['revision'] == REV and release.calls[0] == 'contract' and release.calls[1][1] == {'portfolio': True}


@pytest.mark.parametrize('override', [dict(run_id='46601095178'), dict(run_attempt='2'), dict(revision='abc'),
                                      dict(revision='a' * 40), dict(contract_sha256='b' * 64), dict(profile='bogus')])
def test_wrong_invocation_is_rejected_before_any_verification(override):
    release = FakeRelease(good_manifest())
    args = dict(contract='c', bundle='b', contract_sha256=SHA, repository='o/r', revision=REV,
                run_id='46601095177', run_attempt='3', profile='portfolio')
    args.update(override)
    with pytest.raises(ValueError):
        bench.verify_release(*args.values(), release=release)
    assert release.calls == []


@pytest.mark.parametrize('changes', [dict(run_id='1'), dict(run_attempt='2')])
def test_contract_run_or_attempt_mismatch_rejected(changes):
    with pytest.raises(ValueError, match='mismatch'):
        verify(good_manifest(**changes))


def test_profile_mismatch_rejected():
    manifest = good_manifest()
    del manifest['publication']
    with pytest.raises(ValueError, match='profile'):
        verify(manifest)


def test_signature_failure_propagates_and_stops():
    release = FakeRelease(good_manifest())
    release['verify_contract'] = lambda *a: (_ for _ in ()).throw(RuntimeError('cosign verify-blob failed'))
    with pytest.raises(RuntimeError):
        bench.verify_release('c', 'b', SHA, 'o/r', REV, '46601095177', '3', release=release)


def image_manifest():
    digest = 'ghcr.io/o/r/{}@sha256:' + 'e' * 64
    return dict(images={'frontend': digest.format('frontend'), 'aiops-rag': digest.format('aiops-rag')},
                provenance={s: dict(image_id='sha256:' + 'f' * 64) for s in ('frontend', 'aiops-rag')},
                revision=REV, run_id='46601095177', run_attempt='3')


def fake_docker(id_value='sha256:' + 'f' * 64, platform='linux/amd64', digests=True):
    def run(*args):
        if args[0] == 'pull':
            return ''
        if '{{.Os}}' in args[3]:
            return f'{platform} {id_value}'
        return args[-1] if digests else ''
    return run


def test_image_identity_bound_to_signed_id_platform_and_digest():
    identities = bench.verify_images(image_manifest(), run=fake_docker())
    assert set(identities) == {'frontend', 'aiops-rag'}
    for bad in (fake_docker(id_value='sha256:' + '0' * 64), fake_docker(platform='linux/arm64'), fake_docker(digests=False)):
        with pytest.raises(ValueError):
            bench.verify_images(image_manifest(), run=bad)


def test_tag_references_are_refused_before_pull():
    manifest = image_manifest()
    manifest['images']['frontend'] = 'ghcr.io/o/r/frontend:latest'
    with pytest.raises(ValueError, match='digest'):
        bench.verify_images(manifest, run=fake_docker())


def test_evidence_lists_unmeasured_services_and_round_trips_validation(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / 'evidence').mkdir()
    base = evidence()
    manifest = dict(image_manifest(), images=dict(image_manifest()['images'], postgres='ghcr.io/o/r/postgres@sha256:' + '1' * 64))
    identities = {s: dict(image=manifest['images'][s], image_id='sha256:' + 'f' * 64, platform='linux/amd64') for s in manifest['images']}
    rag = base['measurements']['aiops_rag']
    files = {'frontend': Path('evidence/frontend.json')}
    files['frontend'].write_text(json.dumps(FRONTEND))
    for c in cap.RAG_CPUS:
        for p in cap.RAG_PHASES:
            files[f'rag-{c}-{p}'] = Path(f'evidence/rag-{c}-{p}.json')
            files[f'rag-{c}-{p}'].write_text(json.dumps(rag[c][p]))
    result = bench.assemble_evidence(manifest, SHA, identities, rag, dict(FRONTEND), bundle_sha256='3' * 64, artifacts=files)
    assert 'postgres' in result['not_measured']['services'] and 'frontend' not in result['not_measured']['services']
    assert result['verdict'].endswith('NO_GO') and result['image_identity_verified']
    result['provenance'] = {s: dict(image_id='sha256:' + 'f' * 64) for s in manifest['images']}
    result['identities'] = identities
    assert cap.validate_benchmark_evidence(result, artifact_root=tmp_path)
    partial = bench.assemble_evidence(manifest, SHA, {'frontend': {}}, rag, dict(FRONTEND), bundle_sha256='3' * 64, artifacts=files)
    assert not partial['image_identity_verified']


# --- frontend load ----------------------------------------------------------
REAL_SLEEP = time.sleep


def fast_sleep(monkeypatch):
    monkeypatch.setattr(bench.time, 'sleep', lambda seconds: REAL_SLEEP(min(seconds, 0.002)))


class FrontendDocker:
    NET = 'cloudforge-capacity-frontend'

    def __init__(self, **overrides):
        self.calls = []
        self.overrides = overrides

    def container_info(self):
        info = dict(Id='cid', NetworkSettings=dict(Networks={self.NET: dict(IPAddress='172.30.0.2')}, Ports={}),
                    HostConfig=dict(PortBindings={}))
        info.update(self.overrides.get('container', {}))
        return info

    def network_info(self):
        info = dict(Name=self.NET, Internal=True, IPAM=dict(Config=[dict(Subnet='172.30.0.0/16')]),
                    Containers={'cid': dict(IPv4Address='172.30.0.2/16')})
        info.update(self.overrides.get('network', {}))
        return info

    def __call__(self, *args):
        self.calls.append(args)
        if args[0] == 'run':
            return 'cid'
        if args[0] == 'inspect':
            return json.dumps(self.container_info())
        if args[:2] == ('network', 'inspect'):
            return json.dumps(self.network_info())
        if args[0] == 'stats':
            return json.dumps(dict(CPUPerc='12.5%', MemUsage='100MiB / 512MiB'))
        return ''


def run_frontend(probe, docker=None):
    docker = docker or FrontendDocker()
    result = bench.frontend_load('ghcr.io/o/r/frontend@sha256:' + 'e' * 64, requests=8, run=docker, probe=probe)
    return result, docker


def test_frontend_runs_on_internal_network_without_published_port(monkeypatch):
    fast_sleep(monkeypatch)
    result, docker = run_frontend(lambda url, timeout: (REAL_SLEEP(0.05), 200)[1])
    run_call = next(c for c in docker.calls if c[0] == 'run')
    assert ('network', 'create', '--internal', 'cloudforge-capacity-frontend') in docker.calls
    assert '-p' not in run_call and '--network' in run_call and 'cloudforge-capacity-frontend' in run_call
    assert ('network', 'rm', 'cloudforge-capacity-frontend') in docker.calls and ('rm', '-f', 'cid') in docker.calls
    assert result['status'] == 'MEASURED' and result['non_2xx'] == 0


@pytest.mark.parametrize('code', [500, 404, 0, 302])
def test_non_2xx_is_never_ready_or_success(monkeypatch, code):
    fast_sleep(monkeypatch)
    result, _ = run_frontend(lambda url, timeout: code)
    assert result['status'] == 'BLOCKED'  # 5xx/404/refused/redirect never counts as readiness


def test_failed_request_or_missing_metric_fails_the_measurement(monkeypatch):
    fast_sleep(monkeypatch)
    answers = iter([200] + [200, 500] * 10)
    result, _ = run_frontend(lambda url, timeout: next(answers))
    assert result['status'] == 'FAILED' and result['failures'] > 0
    docker = FrontendDocker()
    docker_no_stats = lambda *a: (_ for _ in ()).throw(RuntimeError('no stats')) if a[0] == 'stats' else docker(*a)
    result, _ = run_frontend(lambda url, timeout: 200, docker_no_stats)
    assert result['status'] == 'FAILED' and 'peak_memory_mib' in result['reason']


# --- workflow ---------------------------------------------------------------
def test_workflow_is_manual_read_only_and_bound_to_signed_run():
    text = (ROOT / '.github/workflows/aws-capacity-benchmark.yml').read_text()
    workflow = yaml.safe_load(text)
    assert list(workflow[True]) == ['push', 'workflow_dispatch']
    push = workflow[True]['push']  # narrow pre-merge trigger: one branch, only the six Batch 15 files, no tags
    assert push['branches'] == ['feat/batch-15-aws-capacity'] and set(push) == {'branches', 'paths'}
    assert len(push['paths']) == 6 and all('*' not in path for path in push['paths'])
    assert 'pull_request_target' not in text and 'secrets.' not in text
    assert workflow['permissions'] == {'contents': 'read', 'actions': 'read', 'packages': 'read'}
    assert workflow['env']['RELEASE_RUN_ID'] == '46601095177' and workflow['env']['RELEASE_RUN_ATTEMPT'] == '3'
    for forbidden in ('id-token', 'packages: write', 'contents: write', 'docker push', 'cosign sign', 'terraform', 'aws '):
        assert forbidden not in text
    assert 'verify-release' in text and 'verify-images' in text and '--pull never' in text
    assert '--network none' in text and '--read-only' in text and '--cap-drop ALL' in text
    assert not any('${{ inputs.' in line for step in workflow['jobs']['benchmark']['steps']
                   for line in step.get('run', '').splitlines())  # inputs only via env


def test_workflow_matrix_fixtures_and_readable_mounts():
    text = (ROOT / '.github/workflows/aws-capacity-benchmark.yml').read_text()
    assert 'for cpus in 0.8 0.4 0.25' in text and 'for phase in sequential concurrent' in text
    assert 'path: release-src' in text and f'ref: {cap.EXPECTED_REVISION}' in text
    assert 'release-src/scripts/verify-rag-release.py' in text and 'release-src/services/aiops-service/app/fixtures' in text
    assert 'chmod -R a+rX' in text and 'install -m 0644' in text and '$PWD/services' not in text
    assert f'RELEASE_REVISION: {cap.EXPECTED_REVISION}' in text and f'RELEASE_CONTRACT_SHA256: {cap.EXPECTED_CONTRACT_SHA256}' in text
    assert '--bundle' in text and '--rag-dir evidence' in text


def test_rag_benchmark_requires_phase_readable_mounts_and_fails_on_capacity_rejection():
    text = (ROOT / 'scripts/batch-12-rag-benchmark.py').read_text()
    assert 'sequential|concurrent' in text and 'os.access(mount, os.R_OK)' in text and 'EmbeddingCapacityRejected' in text
    assert 'fixture_sha256' in text and 'cpu.max' in text


# --- batch 15 review regressions ----------------------------------------------
def test_sustained_cpu_deducts_system_reservations():
    for shape, spec in cap.SHAPES.items():
        limits = cap.node_budget(shape)
        assert limits['baseline_cpu_m'] == int(spec['vcpu'] * 1000 * spec['baseline']) - (limits and spec['vcpu'] * 1000 - limits['cpu_m'])
        assert limits['baseline_cpu_m'] < int(spec['vcpu'] * 1000 * spec['baseline'])


def test_sustained_rolling_migration_and_node_loss_are_required_scenarios(report):
    fit = candidate(report, 'm7i-flex.large', 6)['fit']
    for key in ('sustained_rolling_update', 'sustained_migration_with_old_release', 'sustained_one_node_unavailable'):
        assert key in fit['scenarios'] and key in fit['failed']  # 6 x 400m baseline cannot sustain the portfolio


def test_degraded_ha_is_reported_apart_from_strict_pass(report):
    fit = candidate(report, 'm7i-flex.large', 3)['fit']
    strict, degraded = fit['scenarios']['one_node_unavailable'], fit['scenarios']['one_node_unavailable_degraded_ha']
    assert degraded['required'] is False and degraded['strict_pass'] == strict['feasible']
    assert 'one_node_unavailable_degraded_ha' not in fit['failed']
    assert all('degraded_ha_addons' not in row for row in strict['per_node'].values())


def tiny_inventory(**changes):
    inv = dict(apps=[], drift=[], migrations=[dict(name='m', kind='Job', replicas=1, cpu_m=1, memory_mi=1, host_network=False, spread=[])],
               tenant=dict(name='t', replicas=1, cpu_m=1, memory_mi=1, host_network=False, spread=[]),
               budgets=dict(daemonsets=[], ha_addons=[], singletons=[], monitoring=[]))
    inv.update(changes)
    return inv


def test_strict_node_loss_failure_is_not_masked_by_degraded_acceptance():
    ha = dict(name='coredns', kind='x', replicas=2, cpu_m=300, memory_mi=10, host_network=False, spread=[])
    inv = tiny_inventory(budgets=dict(daemonsets=[], ha_addons=[ha], singletons=[], monitoring=[]))
    out = cap.run_scenarios(inv, [node('a'), node('b')], dict(LIMITS, cpu_m=500), 'cpu_m')
    assert not out['one_node_unavailable']['feasible']  # two 300m replicas cannot share one 500m survivor
    degraded = out['one_node_unavailable_degraded_ha']
    assert degraded['feasible'] and degraded['required'] is False and not degraded['strict_pass']


def job(name, cpu, replicas=1):
    return dict(name=name, kind='Job', replicas=replicas, cpu_m=cpu, memory_mi=10, host_network=False, spread=[])


def test_every_migration_job_is_evaluated_not_just_the_largest():
    # The by-memory "largest" job is tiny; a different job (larger CPU, parallel pods) is what overflows the node.
    inv = tiny_inventory(migrations=[dict(job('small', 10), memory_mi=500), job('wide', 400, replicas=3)])
    out = cap.run_scenarios(inv, [node('a')], LIMITS, 'cpu_m')['migration_with_old_release']
    assert not out['feasible'] and out['per_job']['small']['feasible'] and not out['per_job']['wide']['feasible']


def test_job_parallelism_completions_and_spread_are_derived(rendered):
    docs = copy.deepcopy(rendered[0])
    migrate = next(d for d in docs if d['kind'] == 'Job')
    migrate['spec'].update(parallelism=3, completions=2)
    migrate['spec']['template']['spec']['topologySpreadConstraints'] = [
        dict(maxSkew=1, topologyKey='kubernetes.io/hostname', whenUnsatisfiable='DoNotSchedule')]
    _, jobs = cap.derive_workloads(docs)
    derived = next(j for j in jobs if j['name'] == migrate['metadata']['name'])
    assert derived['replicas'] == 2 and derived['spread'] == [('node', 1)]
    migrate['spec']['parallelism'] = 0
    with pytest.raises(ValueError, match='parallelism'):
        cap.derive_workloads(docs)


@pytest.mark.parametrize('field,value', [('affinity', {'podAntiAffinity': {}}), ('nodeSelector', {'x': 'y'}), ('nodeName', 'n1'),
                                         ('runtimeClassName', 'kata')])
def test_unsupported_scheduling_assumptions_fail_closed(rendered, field, value):
    docs = copy.deepcopy(rendered[0])
    next(d for d in docs if d['kind'] == 'Job')['spec']['template']['spec'][field] = value
    with pytest.raises(ValueError, match='unsupported|Unsupported'):
        cap.derive_workloads(docs)


def test_unsupported_hard_topology_key_and_min_domains_fail_closed():
    for constraint in (dict(maxSkew=1, topologyKey='example.com/rack', whenUnsatisfiable='DoNotSchedule'),
                       dict(maxSkew=1, topologyKey='topology.kubernetes.io/zone', whenUnsatisfiable='DoNotSchedule', minDomains=3)):
        with pytest.raises(ValueError, match='topology'):
            cap.spread_rules({'topologySpreadConstraints': [constraint]})
    assert cap.spread_rules({'topologySpreadConstraints': [dict(maxSkew=1, topologyKey='example.com/rack', whenUnsatisfiable='ScheduleAnyway')]}) == []


def test_pod_overhead_is_added_to_effective_requests():
    spec = pod([('app', {'cpu': '100m', 'memory': '128Mi'})])
    spec['overhead'] = {'cpu': '250m', 'memory': '120Mi'}
    result = cap.pod_requests(spec, 'x')
    assert result['cpu_m'] == 350 and result['memory_mi'] == 248
    with_init = dict(pod([('app', {'cpu': '100m', 'memory': '128Mi'})], [('i', {'cpu': '1', 'memory': '1Gi'}, {})]), overhead=spec['overhead'])
    assert cap.pod_requests(with_init, 'x')['cpu_m'] == 1250


def tenant_docs(pods, cpu, memory):
    return [dict(kind='ResourceQuota', spec=dict(hard={'pods': pods, 'requests.cpu': cpu, 'requests.memory': memory}))]


def test_uneven_tenant_quota_is_split_exactly_not_rounded_up():
    tenant = cap.derive_tenant(tenant_docs('3', '400m', '512Mi'))
    assert sorted(tenant['pod_requests'], reverse=True) == [(134, 171), (133, 171), (133, 170)]
    assert sum(c for c, _ in tenant['pod_requests']) == 400 and sum(m for _, m in tenant['pod_requests']) == 512
    pods = cap.expand([tenant])
    assert sorted((p['cpu_m'], p['memory_mi']) for p in pods) == sorted(tenant['pod_requests'])


@pytest.mark.parametrize('pods,cpu,memory', [('0', '1', '1Gi'), ('-1', '1', '1Gi'), ('2', '-1', '1Gi'), ('2', '1', '-5Mi'),
                                             ('x', '1', '1Gi'), ('1.5', '1', '1Gi')])
def test_negative_or_invalid_tenant_quota_inputs_rejected(pods, cpu, memory):
    with pytest.raises(ValueError):
        cap.derive_tenant(tenant_docs(pods, cpu, memory))


@pytest.mark.parametrize('kwargs', [dict(), dict(operator_placement='somewhere'), dict(operator_placement='in_account', operator_vcpu=2),
                                    dict(operator_placement='in_account', operator_vcpu=0, operator_hourly_usd='0.1'),
                                    dict(operator_placement='separate_account', operator_vcpu=2),
                                    dict(operator_placement='separate_account', operator_vcpu=-1),
                                    dict(operator_placement='separate_account', operator_hourly_usd='-1'),
                                    dict(operator_placement='separate_account', witness_hourly_usd='NaN')])
def test_operator_placement_and_costs_must_be_explicit_and_nonnegative(rendered, kwargs):
    merged = dict(operator_placement='separate_account', operator_vcpu=0, operator_hourly_usd='0', witness_hourly_usd='0')
    if not kwargs:
        merged = {}
    else:
        merged.update(kwargs)
    with pytest.raises(ValueError):
        cap.evaluate(*rendered, RATES, **merged)
    with pytest.raises(ValueError):
        cap.quota(3, 'm7i-flex.large', operator_vcpu=-1)


def test_operator_and_witness_cost_are_added_to_every_window(rendered):
    base = cap.evaluate(*rendered, RATES, **OP, shapes=['m7i-flex.large'])
    extra = cap.evaluate(*rendered, RATES, operator_placement='in_account', operator_vcpu=2, operator_hourly_usd='0.10',
                         witness_hourly_usd='0.02', shapes=['m7i-flex.large'])
    low, high = candidate(base, 'm7i-flex.large', 3)['cost'], candidate(extra, 'm7i-flex.large', 3)['cost']
    assert cap.D(high['hourly_usd']) - cap.D(low['hourly_usd']) == cap.D('0.12')
    assert cap.D(high['windows']['96h']['expected_with_teardown']) - cap.D(low['windows']['96h']['expected_with_teardown']) > cap.D('11')
    assert '108h' in candidate(base, 'm7i-flex.large', 4)['cost']['windows']
    assert extra['operator'] == dict(placement='in_account', vcpu=2, operator_hourly_usd='0.10', witness_hourly_usd='0.02')


def test_fixtures_are_labelled_provisional_and_reviewed_inputs_are_supported(rendered, tmp_path):
    fixture = cap.evaluate(*rendered, RATES, **OP, shapes=['m7i-flex.large'])
    assert fixture['input_source'] == 'PROVISIONAL_TEST_FIXTURE' and any('provisional test fixtures' in b for b in fixture['blockers'])
    path = tmp_path / 'reviewed.json'
    path.write_text(json.dumps(dict(review=dict(reviewer='r', source='render@rev'), app_docs=rendered[0], tenant_docs=rendered[1]), default=str))
    docs = cap.load_reviewed_inputs(path)
    reviewed = cap.evaluate(*docs, RATES, **OP, shapes=['m7i-flex.large'], input_label=cap.REVIEWED_LABEL)
    assert reviewed['input_source'] == cap.REVIEWED_LABEL and not any('provisional test fixtures' in b for b in reviewed['blockers'])
    path.write_text(json.dumps(dict(app_docs=[], tenant_docs=[])))
    with pytest.raises(ValueError, match='review'):
        cap.load_reviewed_inputs(path)


def test_capability_labels_do_not_claim_placement(report):
    for name, entry in report['platform_capabilities'].items():
        assert entry['status'] == 'RENDERED_PRESENT_PLACEMENT_PER_CANDIDATE_ONLY' and entry['workloads'], name
    assert 'placed' not in json.dumps(report['platform_capabilities'])
    assert report['deployment_verdict'] == 'NO-GO'


# --- batch 15 finalisation regressions ----------------------------------------
def test_synthetic_frontend_env_is_loopback_secure_and_random():
    env = bench.synthetic_frontend_env()
    urls = {k: v for k, v in env.items() if k.endswith('_URL')}
    assert len(urls) == 7 and all(v.startswith('http://127.0.0.1:') for v in urls.values())
    assert env['CLOUDFORGE_PUBLIC_ORIGIN'] == 'https://benchmark.invalid' and env['CLOUDFORGE_AUTH_COOKIE_SECURE'] == 'true'
    secret = env['CLOUDFORGE_SESSION_SECRET']
    assert len(bytes.fromhex(secret)) == 32 and secret != bench.synthetic_frontend_env()['CLOUDFORGE_SESSION_SECRET']


def test_frontend_uses_env_file_keeps_hardening_and_labels_scope(monkeypatch):
    fast_sleep(monkeypatch)
    result, docker = run_frontend(lambda url, timeout: (REAL_SLEEP(0.05), 200)[1])
    run_call = next(c for c in docker.calls if c[0] == 'run')
    assert '--env-file' in run_call and not any('SESSION_SECRET' in str(a) for a in run_call)  # secret never in argv
    for flag in bench.FRONTEND_FLAGS:
        assert flag in run_call
    assert '--internal' in next(c for c in docker.calls if c[0] == 'network')
    assert result['scope'].startswith('unauthenticated /login only') and result['path'] == '/login'
    assert not Path(run_call[run_call.index('--env-file') + 1]).exists()  # removed afterwards


def test_failure_keeps_sanitized_diagnostics_without_secret(monkeypatch):
    fast_sleep(monkeypatch)
    captured = {}

    class Leaky(FrontendDocker):
        def __call__(self, *args):
            if args[0] == 'run':
                captured['secret'] = Path(args[args.index('--env-file') + 1]).read_text().split('CLOUDFORGE_SESSION_SECRET=')[1].split()[0]
            if args[0] == 'logs':
                return f"boot ok\nCLOUDFORGE_SESSION_SECRET={captured['secret']}\nAuthorization: Bearer abc\n" + 'A' * 64
            return super().__call__(*args)

    result, _ = run_frontend(lambda url, timeout: 500, Leaky())
    assert result['status'] == 'BLOCKED' and 'boot ok' in result['logs']
    assert captured['secret'] not in result['logs'] and 'Bearer abc' not in result['logs'] and 'A' * 32 not in result['logs']


def test_sanitizer_bounds_output():
    assert len(bench.sanitize_diagnostics('x ' * 5000)) <= 2000


def test_artifact_hash_tamper_and_content_mismatch_are_rejected():
    value = evidence()
    (ART / value['artifacts']['frontend']['path']).write_text('{"tampered": true}')
    with pytest.raises(ValueError, match='hash'):
        check(value)
    value = evidence()
    value['artifacts']['frontend']['sha256'] = '0' * 64
    with pytest.raises(ValueError, match='hash'):
        check(value)
    value = evidence()
    altered = dict(FRONTEND, p95_ms=1.0)  # file and hash agree with each other but not with the embedded measurement
    raw = json.dumps(altered).encode()
    (ART / 'evidence/frontend.json').write_bytes(raw)
    value['artifacts']['frontend']['sha256'] = hashlib.sha256(raw).hexdigest()
    with pytest.raises(ValueError, match='differs'):
        check(value)


def test_helper_hashes_are_recomputed_from_real_files(tmp_path):
    value = evidence()
    value['helpers']['scripts/aws-capacity-benchmark.py'] = '6' * 64
    with pytest.raises(ValueError, match='Helper'):
        check(value)
    value = evidence()
    with pytest.raises(OSError):  # missing helper file under another root
        cap.validate_benchmark_evidence(value, artifact_root=ART, helper_root=tmp_path)


def test_artifact_symlink_and_unexpected_names_are_rejected():
    value = evidence()
    link = ART / 'evidence/frontend.json'
    target = ART / 'evidence/real.json'
    target.write_bytes(link.read_bytes())
    link.unlink()
    link.symlink_to(target)
    with pytest.raises(ValueError):
        check(value)
    link.unlink()
    value = evidence(lambda e: e['artifacts'].update(extra=dict(path='evidence/extra.json', sha256='7' * 64)))
    with pytest.raises(ValueError):
        check(value)


@pytest.mark.parametrize('mutate', [
    lambda e: e['measurements']['aiops_rag']['0.8']['sequential']['results'][0].update(quality='FAIL'),
    lambda e: e['measurements']['aiops_rag']['0.8']['sequential']['results'][0].pop('p95_ms'),
    lambda e: e['measurements']['aiops_rag']['0.8']['sequential']['results'][0].update(rss_mib=2048.0),
    lambda e: e['measurements']['aiops_rag']['0.4']['sequential']['results'][0].update(p95_ms=9000.0),
    lambda e: e['measurements']['aiops_rag']['0.4']['concurrent']['results'][0].update(success_p95_ms=9000.0),
    lambda e: e['measurements']['aiops_rag']['0.25']['concurrent']['results'][0].update(quality_failures=1),
    lambda e: e['measurements']['aiops_rag']['0.25']['concurrent']['cgroup'].update(memory_peak_bytes=2 * 1024 ** 3),
])
def test_rag_sequential_and_concurrent_quality_and_metrics_are_enforced(mutate):
    with pytest.raises(ValueError):
        check(evidence(mutate))


def test_evaluate_requires_artifact_root_for_evidence(rendered):
    with pytest.raises(ValueError, match='artifact_root'):
        cap.evaluate(*rendered, RATES, **OP, benchmark_evidence=evidence(), shapes=['m7i-flex.large'])


def test_evidence_only_cli_validates_and_rejects(tmp_path, monkeypatch):
    import subprocess
    import sys
    monkeypatch.chdir(tmp_path)
    value = evidence()
    (tmp_path / 'evidence').mkdir()
    for item in value['artifacts'].values():
        (tmp_path / item['path']).write_bytes((ART / item['path']).read_bytes())
    (tmp_path / 'evidence/benchmark-evidence.json').write_text(json.dumps(value))
    script = str(ROOT / 'scripts/aws-capacity-validation.py')
    command = [sys.executable, '-I', script, '--validate-evidence-only', '--benchmark-evidence', 'evidence/benchmark-evidence.json']
    ok = subprocess.run(command, capture_output=True, text=True, cwd=tmp_path)
    assert ok.returncode == 0 and 'NO-GO' in ok.stdout
    (tmp_path / 'evidence/frontend.json').write_text('{}')
    bad = subprocess.run(command, capture_output=True, text=True, cwd=tmp_path)
    assert bad.returncode == 2 and 'NO-GO' in bad.stderr


def test_workflow_validates_evidence_before_upload_and_keeps_failure_diagnostics():
    workflow = yaml.safe_load((ROOT / '.github/workflows/aws-capacity-benchmark.yml').read_text())
    steps = workflow['jobs']['benchmark']['steps']
    runs = [s.get('run', '') for s in steps]
    validate = next(i for i, r in enumerate(runs) if '--validate-evidence-only' in r)
    uploads = [i for i, s in enumerate(steps) if str(s.get('uses', '')).startswith('actions/upload-artifact')]
    final = next(i for i in uploads if not steps[i].get('if'))
    assert validate < final and steps[final]['with']['name'] == 'aws-capacity-benchmark-evidence'
    diagnostics = next(steps[i] for i in uploads if steps[i].get('if') == 'failure()')
    assert diagnostics['with']['path'] == 'evidence/frontend.json'


def test_tenant_even_split_is_marked_unverified_and_never_a_pass(report, rendered):
    assert cap.derive_tenant(rendered[1])['distribution'] == 'ASSUMED_EVEN_SPLIT_UNVERIFIED'
    assert all(c['tenant_distribution'] == 'ASSUMED_EVEN_SPLIT_UNVERIFIED'
               and 'tenant:quota_distribution_unverified' in c['rejection_reasons'] for c in report['candidates'])
    assert any('Tenant pod-shape distribution is unverified' in b for b in report['blockers'])
    assert any('assumption, not proof of schedulability' in x for x in report['limitations'])
    assert all(c['disposition'] != 'GO' for c in report['candidates'])


def test_platform_capabilities_are_the_original_four_and_rag_is_supporting(report):
    assert len(report['platform_capabilities']) == 4 and 'aiops-rag' not in report['platform_capabilities']
    assert report['supporting_functionality']['aiops-rag']['workloads'] == ['aiops-service']


# --- benchmark path confinement and internal transport ---------------------------------------------------------

@pytest.fixture
def staging(monkeypatch):
    base = Path(tempfile.mkdtemp(prefix='bench-ws-'))
    base.chmod(0o700)
    monkeypatch.setenv('GITHUB_ACTIONS', 'true')
    monkeypatch.setenv('RUNNER_TEMP', str(base))
    return base


def test_benchmark_valid_paths_round_trip(staging):
    out = staging / 'manifest.json'
    bench.write_json(str(out), {'a': 1})
    assert bench.read_json(str(out)) == {'a': 1}
    assert bench.sha256_file(str(out)) == hashlib.sha256(out.read_bytes()).hexdigest()


def test_benchmark_rag_matrix_reads_confined_directory(staging):
    for cpus in bench.RAG_CPUS:
        for phase in bench.RAG_PHASES:
            (staging / f'rag-{cpus}-{phase}.json').write_text('{}')
    matrix, files = bench.load_rag_matrix(str(staging))
    assert set(matrix) == set(bench.RAG_CPUS) and len(files) == 6


@pytest.mark.parametrize('bad', ['../etc/passwd', 'a/../../b', '/etc/passwd', '/proc/self/environ', '-x'])
def test_benchmark_rejects_traversal_and_unauthorized_paths(staging, bad):
    with pytest.raises(ValueError):
        bench.read_json(bad)
    with pytest.raises(ValueError):
        bench.write_json(bad, {})


def test_benchmark_rejects_symlink_escape_read_and_write(staging):
    outside = Path(tempfile.mkdtemp(prefix='bench-outside-'))
    secret = outside / 'secret.json'
    secret.write_text('{"k": 1}')
    (staging / 'link.json').symlink_to(secret)
    (staging / 'linkdir').symlink_to(outside)
    for target in (staging / 'link.json', staging / 'linkdir' / 'secret.json'):
        with pytest.raises((ValueError, OSError)):
            bench.read_json(str(target))
        with pytest.raises((ValueError, OSError)):
            bench.write_json(str(target), {'x': 1})
    assert secret.read_text() == '{"k": 1}'


def test_benchmark_rejects_symlinked_rag_file_and_cli_output(staging):
    outside = Path(tempfile.mkdtemp(prefix='bench-outside-'))
    (outside / 'o.json').write_text('{}')
    (staging / 'rag-0.8-sequential.json').symlink_to(outside / 'o.json')
    with pytest.raises((ValueError, OSError)):
        bench.load_rag_matrix(str(staging))
    (staging / 'm.json').write_text('{}')
    (staging / 'out.json').symlink_to(outside / 'o.json')
    assert bench.main(['verify-images', '--manifest', str(staging / 'm.json'), '--output', str(staging / 'out.json')]) == 2
    assert (outside / 'o.json').read_text() == '{}'


@pytest.mark.parametrize('address,ok', [('172.18.0.2', True), ('10.0.0.5', True), ('127.0.0.1', False), ('8.8.8.8', False),
                                        ('169.254.169.254', False), ('0.0.0.0', False), ('evil.example', False), ('172.18.0.2/x', False)])
def test_frontend_probe_only_targets_internal_addresses(address, ok):
    assert bench.internal_address(address) is ok


def test_unauthorized_output_rejected_before_any_docker_call(staging, monkeypatch):
    manifest = staging / 'm.json'
    bench.write_json(str(manifest), image_manifest())
    calls = []
    monkeypatch.setattr(bench, 'docker', lambda *a: calls.append(a) or '')
    monkeypatch.setattr(bench, 'verify_images', lambda m: calls.append('verify') or {})
    monkeypatch.setattr(bench, 'frontend_load', lambda image: calls.append('load') or dict(status='MEASURED'))
    ok = bench.main(['verify-images', '--manifest', str(manifest), '--output', str(staging / 'ids.json')])
    assert ok == 0 and calls == ['verify'] and (staging / 'ids.json').exists()  # valid input and mocked success pass
    calls.clear()
    other = Path(tempfile.mkdtemp(prefix='bench-other-'))
    other.chmod(0o755)  # not an owner-only staging tree
    for command in ('verify-images', 'frontend-load'):
        for bad in ('/etc/cloudforge-x.json', str(other / 'out.json'), str(staging / 'missing-dir' / 'o.json'), '../x.json'):
            assert bench.main([command, '--manifest', str(manifest), '--output', bad]) == 2
    assert calls == [] and not (other / 'out.json').exists()


def test_verify_release_rejects_unauthorized_contract_or_bundle_before_verifier(staging, monkeypatch):
    good = staging / 'c.json'
    good.write_text('{}')
    called = []
    monkeypatch.setattr(bench, 'verify_release', lambda *a, **k: called.append(a) or {'images': {}})
    args = lambda c, b: ['verify-release', '--contract', c, '--bundle', b, '--contract-sha256', SHA, '--repository', 'o/r',
                         '--revision', REV, '--run-id', '1', '--run-attempt', '1', '--output', str(staging / 'o.json')]
    assert bench.main(args(str(good), str(good))) == 0 and called[0][:2] == (str(good), str(good))
    called.clear()
    secret_dir = Path.home() / '.cloudforge-rotation'
    for bad in ('/etc/hostname', str(secret_dir / 'c.json'), '../c.json', str(staging / 'missing.json')):
        assert bench.main(args(bad, str(good))) == 2
        assert bench.main(args(str(good), bad)) == 2
    assert called == []


def test_sensitive_directories_are_not_benchmark_roots(staging, monkeypatch):
    for name in ('.cloudforge-rotation', '.ssh', '.aws'):
        hidden = staging / name
        hidden.mkdir()
        (hidden / 'f.json').write_text('{}')
        with pytest.raises(ValueError):
            bench.read_json(str(hidden / 'f.json'))
        with pytest.raises(ValueError):
            bench.write_json(str(hidden / 'o.json'), {})
    monkeypatch.setenv('HOME', str(staging))
    with pytest.raises(ValueError):
        bench.read_json(str(Path.home() / '.cloudforge-rotation' / 'x.json'))
    assert Path.home() / '.cloudforge-rotation' not in bench.benchmark_roots()


def test_hardlinked_input_and_output_rejected(staging):
    src = staging / 'a.json'
    src.write_text('{}')
    link = staging / 'b.json'
    os.link(src, link)
    with pytest.raises(ValueError):
        bench.read_json(str(src))
    with pytest.raises(ValueError):
        bench.write_json(str(link), {'x': 1})
    assert src.read_text() == '{}'


class FakeConnection:
    seen = []

    def __init__(self, host, port, timeout=None):
        self.seen.append(('init', host, port))
        self.status = FakeConnection.status

    def request(self, method, path, headers=None):
        self.seen.append((method, path))

    def getresponse(self):
        return type('R', (), {'status': self.status})()

    def close(self):
        pass


def run_default_probe(monkeypatch, status, docker=None):
    FakeConnection.seen, FakeConnection.status = [], status
    fast_sleep(monkeypatch)
    monkeypatch.setattr(bench.http.client, 'HTTPConnection', FakeConnection)
    for name in ('HTTP_PROXY', 'http_proxy', 'ALL_PROXY'):
        monkeypatch.setenv(name, 'http://evil.invalid:8080')
    docker = docker or FrontendDocker()
    return bench.frontend_load('ghcr.io/o/r/frontend@sha256:' + 'e' * 64, requests=4, run=docker), docker


def test_default_probe_goes_direct_to_container_ignoring_proxy_env(monkeypatch):
    result, _ = run_default_probe(monkeypatch, 200)
    assert result['status'] == 'MEASURED'
    assert {c for c in FakeConnection.seen if c[0] == 'init'} == {('init', '172.30.0.2', 3000)}
    assert {c for c in FakeConnection.seen if c[0] != 'init'} == {('GET', '/login')}


@pytest.mark.parametrize('status', [301, 302, 307, 308])
def test_redirects_are_not_followed_and_count_as_failure(monkeypatch, status):
    result, _ = run_default_probe(monkeypatch, status)
    assert result['status'] == 'BLOCKED' and len(FakeConnection.seen) <= 2 * 60 + 2  # never followed to a Location


def test_probe_refuses_other_target_or_path(monkeypatch):
    seen = []
    def probe_spy(url, timeout):
        seen.append(url)
        return 200
    fast_sleep(monkeypatch)
    result, _ = run_frontend(probe_spy)
    assert set(seen) == {'http://172.30.0.2:3000/login'}
    with pytest.raises(ValueError):
        bench.frontend_load('img@sha256:' + 'e' * 64, path='/admin', run=FrontendDocker(), probe=probe_spy)
    with pytest.raises(ValueError):
        bench.frontend_load('img@sha256:' + 'e' * 64, network='bridge --privileged', run=FrontendDocker(), probe=probe_spy)


@pytest.mark.parametrize('overrides', [
    dict(container=dict(NetworkSettings=dict(Networks={'cloudforge-capacity-frontend': dict(IPAddress='172.30.0.2'),
                                                       'bridge': dict(IPAddress='172.17.0.2')}, Ports={}))),
    dict(container=dict(NetworkSettings=dict(Networks={'other': dict(IPAddress='172.30.0.2')}, Ports={}))),
    dict(container=dict(NetworkSettings=dict(Networks={'cloudforge-capacity-frontend': dict(IPAddress='172.30.0.2')},
                                             Ports={'3000/tcp': [dict(HostPort='3000')]}))),
    dict(container=dict(HostConfig=dict(PortBindings={'3000/tcp': [dict(HostPort='3000')]}))),
    dict(network=dict(Internal=False)),
    dict(network=dict(Containers={'cid': dict(IPv4Address='172.30.0.2/16'), 'rogue': dict(IPv4Address='172.30.0.3/16')})),
    dict(network=dict(Containers={'rogue': dict(IPv4Address='172.30.0.2/16')})),
    dict(network=dict(Name='other')),
    dict(network=dict(IPAM=dict(Config=[dict(Subnet='10.9.0.0/16')]))),
    dict(container=dict(NetworkSettings=dict(Networks={'cloudforge-capacity-frontend': dict(IPAddress='8.8.8.8')}, Ports={}))),
])
def test_network_membership_and_isolation_are_verified_before_probing(overrides):
    docker = FrontendDocker(**overrides)
    result = bench.frontend_load('img@sha256:' + 'e' * 64, run=docker, probe=lambda *a: pytest.fail('probed'))
    assert result['status'] == 'BLOCKED' and ('network', 'rm', docker.NET) in docker.calls
