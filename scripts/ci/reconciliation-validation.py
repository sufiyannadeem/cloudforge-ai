#!/usr/bin/env python3
"""Portable offline phase orchestration through the existing fail-closed launcher.

Preview is the default. A plan hash establishes integrity, not owner/release approval.
No network fallback, seccomp exception, unisolated payload or old success receipt reuse.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import time
import uuid
import xml.etree.ElementTree as ET
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from secure_paths import private_directory, confined_file, relative_parts
from review_workspace import write_review_text

ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = runpy.run_path(str(ROOT/'scripts/ci/batch119-isolated-launcher.py'))
REVIEW = runpy.run_path(str(ROOT/'scripts/ci/reconciliation-evidence.py'))
BINARIES = frozenset(('/inputs/rust/bin/cargo', '/inputs/runtime/usr/bin/cmake',
                      '/inputs/runtime/usr/bin/ctest', '/inputs/runtime/usr/bin/python3'))
CTEST_TEST_NAME_RE = re.compile(r'^[A-Za-z0-9_.:/-]{1,200}$')


def _parse_ctest_policy(phase):
    argv = phase['argv']
    if 'expected_tests' not in phase:
        raise ValueError('CTest phase requires explicit expected_tests inventory')
    expected = phase['expected_tests']
    if (not isinstance(expected, list) or not expected or
            any(not isinstance(t, str) or not CTEST_TEST_NAME_RE.fullmatch(t) for t in expected) or
            len(set(expected)) != len(expected)):
        raise ValueError('Invalid expected_tests inventory')

    test_dir = None
    seen_no_tests_error = False
    output_on_failure = False
    parallel = None

    i = 1
    while i < len(argv):
        tok = argv[i]
        if tok == '--test-dir':
            if test_dir is not None or i + 1 >= len(argv):
                raise ValueError('Duplicate or incomplete --test-dir')
            val = argv[i + 1]
            if not isinstance(val, str) or not val.startswith('/work/') or val.startswith('-'):
                raise ValueError('CTest --test-dir must be under /work/')
            relative_parts(val[len('/work/'):])
            test_dir = val
            i += 2
        elif tok == '--no-tests=error':
            if seen_no_tests_error:
                raise ValueError('Duplicate --no-tests=error')
            seen_no_tests_error = True
            i += 1
        elif tok == '--output-on-failure':
            if output_on_failure:
                raise ValueError('Duplicate --output-on-failure')
            output_on_failure = True
            i += 1
        elif tok in ('-j', '--parallel'):
            if parallel is not None or i + 1 >= len(argv):
                raise ValueError('Duplicate or incomplete parallel option')
            val = argv[i + 1]
            if not re.fullmatch(r'[1-9][0-9]?', val) or not 1 <= int(val) <= 16:
                raise ValueError('Invalid CTest parallel count')
            parallel = int(val)
            i += 2
        else:
            raise ValueError(f'Disallowed or unrecognized CTest argument: {tok}')

    if test_dir is None:
        raise ValueError('CTest requires --test-dir under /work/')
    if not seen_no_tests_error:
        raise ValueError('CTest requires --no-tests=error')

    return {
        'test_dir': test_dir,
        'output_on_failure': output_on_failure,
        'parallel': parallel,
        'expected_tests': list(expected),
    }


def validate(plan, inputs):
    if set(plan) != {'schema_version', 'purpose', 'image_id', 'image_digest', 'files', 'phases'}:
        raise ValueError('Exact offline validation plan schema required')
    if plan['schema_version'] != 1 or plan['purpose'] != 'offline-validation':
        raise ValueError('Unsupported plan purpose')
    if plan['image_id'] != LAUNCHER['IMAGE_ID'] or plan['image_digest'] != LAUNCHER['IMAGE_DIGEST']:
        raise ValueError('Unreviewed runtime image')
    phases = plan['phases']
    if not isinstance(phases, list) or not 0 < len(phases) <= 32:
        raise ValueError('Bounded nonempty phase inventory required')
    names = set()
    for phase in phases:
        keys = set(phase)
        if not {'name', 'budget_seconds', 'argv'} <= keys or not keys <= {'name', 'budget_seconds', 'argv', 'expected_tests'}:
            raise ValueError('Invalid phase')
        if not re.fullmatch('[a-z0-9][a-z0-9-]{0,63}', phase['name']):
            raise ValueError('Invalid phase')
        if phase['name'] in names or type(phase['budget_seconds']) not in (int, float) or not 0 < phase['budget_seconds'] <= 1200:
            raise ValueError('Duplicate phase or invalid budget')
        names.add(phase['name'])
        argv = phase['argv']
        if not isinstance(argv, list) or not argv or argv[0] not in BINARIES:
            raise ValueError('Explicit approved offline tool required; no shell commands')
        if any(not isinstance(x, str) or not x or len(x) > 4096 or any(ord(c) < 32 for c in x) for x in argv):
            raise ValueError('Invalid argv')
        if argv[0].endswith('/cargo'):
            if not {'--offline', '--locked'} <= set(argv):
                raise ValueError('Cargo requires offline locked resolution')
            if any(x.startswith('--no-offline') or x == '--offline=false' for x in argv):
                raise ValueError('Conflicting Cargo offline option')
        if argv[0].endswith('/ctest'):
            _parse_ctest_policy(phase)
        elif 'expected_tests' in phase:
            raise ValueError('expected_tests is only valid for CTest phases')
    root = private_directory(inputs)
    observed = set()
    for path in root.rglob('*'):
        if path.is_symlink():
            raise ValueError('Symlink in execution input tree')
        if path.is_file():
            observed.add(path.relative_to(root).as_posix())
        elif not path.is_dir():
            raise ValueError('Special execution input denied')
    if observed != {item['path'] for item in plan['files']}:
        raise ValueError('Execution input tree must exactly match the manifest')
    return REVIEW['inventory'](inputs, plan['files'])


def _verify_junit_xml(xml_text, expected_tests):
    if '<!DOCTYPE' in xml_text.upper() or '<!ENTITY' in xml_text.upper():
        return False, 'unsafe_xml_declaration'
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return False, 'invalid_junit_xml'
    if root.tag != 'testsuite':
        return False, 'invalid_junit_root'
    try:
        tests_count = int(root.attrib.get('tests', '-1'))
        failures = int(root.attrib.get('failures', '-1'))
        errors = int(root.attrib.get('errors', '0'))
        disabled = int(root.attrib.get('disabled', '0'))
        skipped = int(root.attrib.get('skipped', '0'))
    except ValueError:
        return False, 'invalid_junit_counts'
    if tests_count != len(expected_tests) or failures != 0 or errors != 0 or disabled != 0 or skipped != 0:
        return False, 'junit_counts_mismatch'
    cases = root.findall('testcase')
    if len(cases) != len(expected_tests):
        return False, 'junit_testcase_count_mismatch'
    seen = []
    for case in cases:
        if case.attrib.get('status') != 'run':
            return False, 'junit_testcase_not_run'
        if case.find('failure') is not None or case.find('error') is not None or case.find('skipped') is not None:
            return False, 'junit_testcase_failed_or_skipped'
        seen.append(case.attrib.get('name'))
    if len(set(seen)) != len(expected_tests) or set(seen) != set(expected_tests):
        return False, 'junit_testcase_names_mismatch'
    return True, None


def _execute_ctest_phase(phase, exec_step):
    policy = _parse_ctest_policy(phase)
    budget = float(phase['budget_seconds'])
    t_start = time.monotonic()
    expected = policy['expected_tests']
    selection_regex = '^(' + '|'.join(re.escape(t) for t in expected) + ')$'

    # Step 1: Runner-owned discovery via --show-only=json-v1 (stdout JSON only, never source reports).
    discover_argv = [
        '/inputs/runtime/usr/bin/ctest',
        '--test-dir', policy['test_dir'],
        '--show-only=json-v1',
        '-R', selection_regex,
    ]
    d_rc, d_out, d_err = exec_step(discover_argv, budget)
    if d_rc != 0:
        return {
            'name': phase['name'],
            'returncode': d_rc,
            'output_sha256': hashlib.sha256((d_out + d_err).encode()).hexdigest(),
            'completed': d_rc != 124,
            'expected_tests_verified': False,
            'error': 'ctest_discovery_failed',
        }
    try:
        info = REVIEW['strict_json'](d_out.encode('utf-8'))
    except (ValueError, UnicodeError):
        return {
            'name': phase['name'],
            'returncode': 8,
            'output_sha256': hashlib.sha256((d_out + d_err).encode()).hexdigest(),
            'completed': True,
            'expected_tests_verified': False,
            'error': 'ctest_discovery_invalid_json',
        }
    if not isinstance(info, dict) or info.get('kind') != 'ctestInfo' or not isinstance(info.get('tests'), list):
        return {
            'name': phase['name'],
            'returncode': 8,
            'output_sha256': hashlib.sha256((d_out + d_err).encode()).hexdigest(),
            'completed': True,
            'expected_tests_verified': False,
            'error': 'ctest_discovery_schema_mismatch',
        }
    discovered = []
    for t in info['tests']:
        if not isinstance(t, dict) or not isinstance(t.get('name'), str):
            return {
                'name': phase['name'],
                'returncode': 8,
                'output_sha256': hashlib.sha256((d_out + d_err).encode()).hexdigest(),
                'completed': True,
                'expected_tests_verified': False,
                'error': 'ctest_discovery_invalid_test_entry',
            }
        if any(isinstance(p, dict) and p.get('name') == 'DISABLED' and p.get('value') for p in t.get('properties', [])):
            return {
                'name': phase['name'],
                'returncode': 8,
                'output_sha256': hashlib.sha256((d_out + d_err).encode()).hexdigest(),
                'completed': True,
                'expected_tests_verified': False,
                'error': 'ctest_expected_test_disabled',
            }
        discovered.append(t['name'])
    if not discovered or len(discovered) != len(set(discovered)) or set(discovered) != set(expected):
        missing = [t for t in expected if t not in set(discovered)]
        return {
            'name': phase['name'],
            'returncode': 8,
            'output_sha256': hashlib.sha256((d_out + d_err).encode()).hexdigest(),
            'completed': True,
            'expected_tests_verified': False,
            'missing_expected_tests': missing,
            'error': 'ctest_expected_tests_discovery_mismatch',
        }

    # Step 2: Runner-owned CTest execution with --no-tests=error, exact -R selection, and fresh JUnit output.
    rem = max(0.1, budget - (time.monotonic() - t_start))
    junit_path = f'/work/tmp/ctest-{uuid.uuid4().hex}.xml'
    prep_rc, p_out, p_err = exec_step(
        ['/bin/sh', '-c', '[ -d /work/tmp ] && [ ! -L /work/tmp ] && rm -f "$1"', 'cf-prep', junit_path],
        min(5.0, rem),
    )
    if prep_rc != 0:
        return {
            'name': phase['name'],
            'returncode': prep_rc,
            'output_sha256': hashlib.sha256((p_out + p_err).encode()).hexdigest(),
            'completed': prep_rc != 124,
            'expected_tests_verified': False,
            'error': 'ctest_junit_prep_failed',
        }

    rem = max(0.1, budget - (time.monotonic() - t_start))
    run_argv = [
        '/inputs/runtime/usr/bin/ctest',
        '--test-dir', policy['test_dir'],
        '--output-on-failure',
        '--no-tests=error',
        '-R', selection_regex,
        '--output-junit', junit_path,
    ]
    if policy['parallel'] is not None:
        run_argv.extend(['-j', str(policy['parallel'])])
    e_rc, e_out, e_err = exec_step(run_argv, rem)
    out_hash = hashlib.sha256((e_out + e_err).encode()).hexdigest()
    if e_rc != 0:
        exec_step(['/bin/rm', '-f', junit_path], 5.0)
        return {
            'name': phase['name'],
            'returncode': e_rc,
            'output_sha256': out_hash,
            'completed': e_rc != 124,
            'expected_tests_verified': False,
            'error': 'ctest_execution_failed',
        }

    j_rc, j_out, _ = exec_step(['/bin/cat', junit_path], 5.0)
    exec_step(['/bin/rm', '-f', junit_path], 5.0)
    if j_rc != 0:
        return {
            'name': phase['name'],
            'returncode': 8,
            'output_sha256': out_hash,
            'completed': True,
            'expected_tests_verified': False,
            'error': 'ctest_junit_missing',
        }
    ok_xml, xml_err = _verify_junit_xml(j_out, expected)
    summary_ok = f'100% tests passed, 0 tests failed out of {len(expected)}' in e_out
    if not ok_xml or not summary_ok:
        return {
            'name': phase['name'],
            'returncode': 8,
            'output_sha256': out_hash,
            'completed': True,
            'expected_tests_verified': False,
            'error': xml_err or 'ctest_summary_mismatch',
        }

    return {
        'name': phase['name'],
        'returncode': 0,
        'output_sha256': out_hash,
        'completed': True,
        'discovered_tests': len(discovered),
        'expected_tests_verified': True,
    }


def execute(plan, inputs, ledger, runner=None, *, sh=subprocess.run):
    validate(plan, inputs)
    ledger = Path(ledger)
    private_directory(ledger.parent)
    if ledger.is_symlink():
        raise ValueError('Symlinked ledger denied')
    if ledger.exists():
        confined_file(ledger.parent, ledger.name)
    total_budget = sum(p['budget_seconds'] for p in plan['phases'])
    remaining = LAUNCHER['TOTAL_BUDGET'] - LAUNCHER['cumulative'](ledger)
    if total_budget > remaining:
        raise ValueError('Cumulative execution budget exceeded')

    callback_executed = False
    recorded = []

    def run_phases(exec_step):
        nonlocal callback_executed, recorded
        callback_executed = True
        results = []
        for phase in plan['phases']:
            if phase['argv'][0].endswith('/ctest'):
                entry = _execute_ctest_phase(phase, exec_step)
            else:
                rc, out, err = exec_step(phase['argv'], phase['budget_seconds'])
                entry = {
                    'name': phase['name'],
                    'returncode': rc,
                    'output_sha256': hashlib.sha256((out + err).encode()).hexdigest(),
                    'completed': rc != 124,
                }
            results.append(entry)
            if entry['returncode'] != 0:
                break
        recorded = results
        return results

    if runner is None:
        LAUNCHER['run_session']('validation-session', str(inputs), run_phases, total_budget, ledger=ledger, sh=sh)
    else:
        ret = runner('validation-session', str(inputs), run_phases, total_budget, ledger=ledger)
        if not callback_executed:
            rc = ret[0] if isinstance(ret, tuple) and len(ret) >= 1 and isinstance(ret[0], int) else 1
            out = ret[1] if isinstance(ret, tuple) and len(ret) >= 2 else ''
            recorded = [{
                'name': plan['phases'][0]['name'],
                'returncode': rc if rc != 0 else 1,
                'output_sha256': hashlib.sha256(str(out).encode()).hexdigest(),
                'completed': False,
                'error': 'session_runner_did_not_execute_phases',
            }]

    all_completed = (
        callback_executed
        and len(recorded) == len(plan['phases'])
        and all(r.get('completed', False) for r in recorded)
    )
    all_zero = all_completed and all(r['returncode'] == 0 for r in recorded)
    return {
        'status': 'EXECUTED_NOT_RELEASE_APPROVAL',
        'session_boundary': 'host_orchestrated_confined_container',
        'phases': recorded,
        'all_requested_phases_completed': all_completed,
        'all_exit_codes_zero': all_zero,
        'release_authorization': False,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan', type=Path, required=True)
    parser.add_argument('--plan-sha256', required=True)
    parser.add_argument('--inputs', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--ledger', type=Path)
    parser.add_argument('--execute', action='store_true')
    args = parser.parse_args(argv)
    raw = REVIEW['verified_bytes'](args.plan, args.plan_sha256)
    plan = REVIEW['strict_json'](raw)
    inputs = private_directory(args.inputs)
    verified = validate(plan, inputs)
    if args.execute:
        if args.ledger is None:
            parser.error('Explicit private ledger is required for execution')
        result = execute(plan, inputs, args.ledger)
    else:
        result = {'status': 'PLAN_PREVIEW_ONLY', 'inventory': verified, 'phases': plan['phases'], 'executed': False}
    write_review_text(args.output, json.dumps({'plan_sha256': args.plan_sha256,
                      'result': result, 'release_authorization': False}, sort_keys=True, indent=2) + '\n')
    print('Offline validation review receipt written; no release authorization granted.')


if __name__ == '__main__':
    main()
