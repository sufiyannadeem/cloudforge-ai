"""Synthetic adversarial tests; never reuse private execution receipts or make network calls."""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import runpy
import sys
import tarfile
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
E = runpy.run_path(str(ROOT/'scripts/ci/reconciliation-evidence.py'))
V = runpy.run_path(str(ROOT/'scripts/ci/reconciliation-validation.py'))


def private(tmp_path):
    tmp_path.chmod(0o700)
    return tmp_path


def test_inventory_reuses_hash_not_filename_and_rejects_tamper(tmp_path):
    root = private(tmp_path)
    for name in ('one', 'renamed'):
        (root/name).write_bytes(b'input')
    records = [{'path': n, 'bytes': 5, 'sha256': E['sha'](b'input')} for n in ('one','renamed')]
    result = E['inventory'](root, records)
    assert result['unique_objects'] == 1 and result['files'][1]['duplicate_of'] == 'one'
    (root/'renamed').write_bytes(b'other')
    with pytest.raises(ValueError, match='integrity'):
        E['inventory'](root, records)


@pytest.mark.parametrize('name', ['../escape', '/absolute', 'a/../b', 'a\\b', 'a//b'])
def test_inventory_confines_input_paths(tmp_path, name):
    with pytest.raises((ValueError, FileNotFoundError)):
        E['inventory'](private(tmp_path), [{'path':name,'sha256':'a'*64,'bytes':1}])


def test_inventory_rejects_symlink_and_hardlink(tmp_path):
    root = private(tmp_path)
    (root/'original').write_bytes(b'x')
    (root/'link').symlink_to(root/'original')
    with pytest.raises(ValueError):
        E['inventory'](root,[{'path':'link','bytes':1,'sha256':E['sha'](b'x')}])
    os.link(root/'original',root/'hard')
    with pytest.raises(ValueError):
        E['inventory'](root,[{'path':'hard','bytes':1,'sha256':E['sha'](b'x')}])


def test_strict_json_and_schema_exclude_instance_values():
    with pytest.raises(ValueError,match='Duplicate'):
        E['strict_json'](b'{"id":1,"id":2}')
    schema = E['structural_schema']({'owner':'private-value','account_map':{'123456789012':'private-value'}})
    assert 'private-value' not in json.dumps(schema) and '123456789012' not in json.dumps(schema)


def test_aliases_transitive_and_raw_records_preserved():
    records = [{'id':'A','aliases':['B'],'affected':[{'package':'one'}]},
               {'id':'C','aliases':['B'],'affected':[{'package':'two'}]}]
    result = E['advisory_groups'](records)
    assert len(result)==1 and result[0]['aliases']==['A','B','C']
    assert result[0]['records']==records and result[0]['applicability']=='REQUIRES_REVIEW'
    with pytest.raises(ValueError):
        E['advisory_groups']([records[0],records[0]])


def archive(root, names):
    path=root/'input.tar'
    with tarfile.open(path,'w') as out:
        for name, raw, mode in names:
            item=tarfile.TarInfo(name);item.size=len(raw);item.mode=mode
            out.addfile(item,io.BytesIO(raw))
    return path,E['sha'](path.read_bytes())


def test_archive_exact_modes_and_crlf_view(tmp_path):
    root=private(tmp_path);path,digest=archive(root,[('source/data.txt',b'a\r\n',0o644)])
    entries=[{'path':'data.txt','mode':'100644','git_blob':E['git_blob'](b'a\n')}]
    with pytest.raises(ValueError,match='mismatch'):
        E['archive_bindings'](path,digest,entries)
    result=E['archive_bindings'](path,digest,entries,crlf_paths=['data.txt'])
    assert result['git_content_bound'] and not result['publisher_signature_verified']
    assert result['files'][0]['raw_sha256']==E['sha'](b'a\r\n')
    entries[0]['mode']='100755'
    with pytest.raises(ValueError):
        E['archive_bindings'](path,digest,entries,crlf_paths=['data.txt'])
    assert not (root/'source').exists()


@pytest.mark.parametrize('name',['source/../escape','source/a\\b','/source/a'])
def test_archive_path_attack_denied(tmp_path,name):
    root=private(tmp_path);path,digest=archive(root,[(name,b'x',0o644)])
    with pytest.raises(ValueError):
        E['archive_bindings'](path,digest,[])


def test_archive_duplicate_missing_and_unexpected_denied(tmp_path):
    root=private(tmp_path);path,digest=archive(root,[('src/a',b'x',0o644),('src/a',b'x',0o644)])
    entry={'path':'a','mode':'100644','git_blob':E['git_blob'](b'x')}
    with pytest.raises(ValueError,match='Duplicate'):
        E['archive_bindings'](path,digest,[entry])
    path,digest=archive(root,[('src/a',b'x',0o644)])
    with pytest.raises(ValueError,match='Unexpected'):
        E['archive_bindings'](path,digest,[])
    with pytest.raises(ValueError,match='Missing'):
        E['archive_bindings'](path,digest,[entry,dict(entry,path='missing')])


def test_tree_identity_matches_git(tmp_path):
    blob=E['git_blob'](b'hello\n')
    body=('100644 a\0').encode()+bytes.fromhex(blob)
    expected=hashlib.sha1(b'tree '+str(len(body)).encode()+b'\0'+body).hexdigest()
    assert E['tree_hash']([('a','100644',blob)])==expected
    with pytest.raises(ValueError):
        E['tree_hash']([('../a','100644',blob)])


def test_exact_patch_draft_does_not_mutate_preimage():
    raw=b'int guard = 0;\n';files={'src/a.cc':raw}
    ops=[{'path':'src/a.cc','sha256':E['sha'](raw),'replacements':[{'before':'guard = 0','after':'guard = 1','count':1}]}]
    result=E['patch_draft'](files,ops)
    assert '+int guard = 1;' in result['patch'] and files['src/a.cc']==raw
    assert result['security_fixed'] is False
    ops[0]['replacements'][0]['count']=2
    with pytest.raises(ValueError,match='Ambiguous'):
        E['patch_draft'](files,ops)


@pytest.mark.parametrize('version,requirement,expected',[
 ('1.2.3','^1.2',True),('2.0.0','^1.2',False),('0.2.9','0.2',True),
 ('0.3.0','0.2',False),('0.0.3','^0.0.3',True),('0.0.4','^0.0.3',False),
 ('0.8.0','0',True),('1.0.0','0',False),('1.2.9','~1.2',True),
 ('1.3.0','~1.2',False),('1.2.3','>=1.2.0, <2.0.0',True)])
def test_cargo_stable_semver(version,requirement,expected):
    assert E['satisfies'](version,requirement) is expected


@pytest.mark.parametrize('requirement',['1.*','1.2.3 || 2.0.0','>=1','1.2.3-beta'])
def test_unknown_semver_never_guesses_pass(requirement):
    with pytest.raises(ValueError):
        E['satisfies']('1.2.3',requirement)


def test_cargo_draft_preserves_inventory_and_requires_old_checksum():
    raw=('version = 3\n\n[[package]]\nname = "safe"\nversion = "1.0.0"\nchecksum = "'+'a'*64+'"\n').encode()
    updates=[{'name':'safe','from_version':'1.0.0','to_version':'1.0.1','from_sha256':'a'*64,'to_sha256':'b'*64}]
    result=E['cargo_draft'](raw,updates)
    assert result['status']=='PROPOSED_NOT_SOLVER_VERIFIED'
    report=E['cargo_review'](result['lock_draft'].encode(),[{'name':'safe','requirement':'=1.0.1','sha256':'b'*64}])
    assert not report['solver_executed']
    updates[0]['from_sha256']='c'*64
    with pytest.raises(ValueError):
        E['cargo_draft'](raw,updates)


def wheel(root,tamper=False):
    import csv
    files={'sample.py':b'pass\n','sample-1.0.dist-info/METADATA':b'Name: sample\nVersion: 1.0\n'}
    record=''.join(name+',sha256='+base64.urlsafe_b64encode(hashlib.sha256(raw).digest()).decode().rstrip('=')+','+str(len(raw))+'\n' for name,raw in files.items())
    record+='sample-1.0.dist-info/RECORD,,\n';path=root/'sample.whl'
    with zipfile.ZipFile(path,'w') as z:
        for name,raw in files.items():z.writestr(name,raw if not tamper or name!='sample.py' else b'bad\n')
        z.writestr('sample-1.0.dist-info/RECORD',record)
    return path,E['sha'](path.read_bytes())


def test_wheel_record_and_code_inventory_without_import(tmp_path):
    root=private(tmp_path);path,digest=wheel(root)
    result=E['wheel_inventory'](path,digest)
    assert result['record_verified'] and result['imported'] is False and 'sample.py' in result['members']
    path,digest=wheel(root,tamper=True)
    with pytest.raises(ValueError,match='integrity'):
        E['wheel_inventory'](path,digest)


def test_python_selection_checks_active_dependency_and_pins():
    doc={'info':{'name':'sample','version':'1.0','requires_dist':['missing>=1; python_version >= "3.12"']},
         'urls':[{'filename':'sample.whl','url':'https://files.pythonhosted.org/packages/sample.whl','digests':{'sha256':'a'*64}}]}
    selected=[{'name':'sample','version':'1.0','filename':'sample.whl','sha256':'a'*64}]
    target={'python_version':'3.12','python_full_version':'3.12.1','sys_platform':'linux','platform_machine':'x86_64'}
    with pytest.raises(ValueError,match='closure'):
        E['python_selection']([doc],selected,target)
    doc['info']['requires_dist']=['missing>=1; python_version < "3.0"']
    result=E['python_selection']([doc],selected,target)
    assert '--hash=sha256:' in result['lock_draft'] and not result['installed']


def test_receipt_does_not_turn_historical_booleans_into_release_authority():
    result=E['review_receipt']({'source':'synthetic'},{'historical_claim':True})
    assert not result['approval_granted'] and result['provenance_claim']=='LOCAL_DERIVATION_ONLY'


def plan(root):
    (root/'input').write_bytes(b'x')
    return {'schema_version':1,'purpose':'offline-validation','image_id':V['LAUNCHER']['IMAGE_ID'],
            'image_digest':V['LAUNCHER']['IMAGE_DIGEST'],
            'files':[{'path':'input','sha256':E['sha'](b'x'),'bytes':1}],
            'phases':[{'name':'cargo-metadata','budget_seconds':10,'argv':['/inputs/rust/bin/cargo','metadata','--offline','--locked']}]}


def test_execution_plan_requires_pinned_runtime_offline_and_no_shell(tmp_path):
    root=private(tmp_path);p=plan(root);V['validate'](p,root)
    p['phases'][0]['argv']=['/bin/sh','-c','true']
    with pytest.raises(ValueError,match='no shell'):
        V['validate'](p,root)
    p=plan(root);p['image_id']='sha256:'+'a'*64
    with pytest.raises(ValueError,match='runtime'):
        V['validate'](p,root)
    p=plan(root);p['phases'][0]['argv'].remove('--locked')
    with pytest.raises(ValueError,match='offline locked'):
        V['validate'](p,root)


def test_orchestrator_reports_actual_failure_and_stops(tmp_path):
    root=private(tmp_path);p=plan(root);p['phases'].append(dict(p['phases'][0],name='second'))
    calls=[]
    def runner(*args,**kwargs):calls.append(args);return 3,'synthetic failure'
    result=V['execute'](p,root,root/'ledger',runner)
    assert len(calls)==1 and result['phases'][0]['returncode']==3
    assert not result['all_requested_phases_completed'] and not result['all_exit_codes_zero']
    assert result['release_authorization'] is False


def test_cli_exclusive_output_and_request_integrity(tmp_path):
    root=private(tmp_path);request=root/'request.json';raw=json.dumps({'files':[]}).encode();request.write_bytes(raw)
    output=root/'review.json'
    args=['inventory','--root',str(root),'--request',str(request),'--request-sha256',E['sha'](raw),'--output',str(output)]
    E['main'](args)
    assert json.loads(output.read_text())['release_authorization'] is False
    with pytest.raises(FileExistsError):E['main'](args)
    request.write_text('{}')
    with pytest.raises(ValueError,match='integrity'):E['main'](args)


def test_recovered_schemas_are_valid_and_do_not_grant_approval():
    import jsonschema
    schemas=list((ROOT/'deploy/readiness/schemas').glob('*.schema.json'))
    assert len(schemas)==30
    for path in schemas:
        schema=json.loads(path.read_bytes());jsonschema.Draft202012Validator.check_schema(schema)
        assert 'Structure only' in schema['description']


def test_frontend_copy_keeps_security_floors():
    text=(ROOT/'frontend/Dockerfile').read_text()
    assert text.count('COPY --chown=nextjs:nodejs runtime/tls-relay.mjs /app/tls-relay.mjs')==1
    for package in ['libcrypto3>=3.5.10-r0','libssl3>=3.5.10-r0','busybox>=1.37.0-r32']:
        assert package in text


def test_git_metadata_binding_rejects_tree_tamper():
    blob=E['git_blob'](b'x');root=E['tree_hash']([('file','100644',blob)])
    commit={'sha':'a'*40,'tree':{'sha':root}}
    tree={'sha':root,'truncated':False,'tree':[{'path':'file','mode':'100644','type':'blob','sha':blob}]}
    result=E['git_metadata_binding'](commit,tree,'a'*40)
    assert result['metadata_tree_binding_verified'] and not result['local_publisher_key_verification']
    tree['tree'][0]['sha']='b'*40
    with pytest.raises(ValueError,match='serialization'):
        E['git_metadata_binding'](commit,tree,'a'*40)


def test_component_absence_is_scoped_and_never_a_waiver():
    result=E['component_absence']({'members':['pip/_vendor/setuptools/pkg_resources.py']},['setuptools/wheel.py','setuptools/pkg_resources.py'])
    assert result['absent_modules']==['setuptools/wheel.py']
    assert result['present_modules']==['setuptools/pkg_resources.py']
    assert not result['formal_gate_acceptance'] and not result['vulnerability_suppressed']


def test_plan_rejects_uninventoried_execution_payload(tmp_path):
    root=private(tmp_path);p=plan(root);(root/'unlisted').write_text('not reviewed')
    with pytest.raises(ValueError,match='exactly match'):
        V['validate'](p,root)


def test_recovered_abseil_recipes_are_unbound_and_preserve_death_tests():
    draft=json.loads((ROOT/'ci/reconciliation/abseil-backport.recipe.template.json').read_bytes())
    tests=json.loads((ROOT/'ci/reconciliation/abseil-tests.recipe.template.json').read_bytes())
    assert sum(len(x['replacements']) for x in draft['operations'])==8
    assert all(x['sha256'] is None for x in draft['operations'])
    assert len(tests['expected_tests'])==3
    for name in tests['expected_tests']:
        assert name in tests['operations'][0]['replacements'][0]['after']


def test_python_runtime_requirement_is_checked():
    doc={'info':{'name':'sample','version':'1.0','requires_python':'<3.12','requires_dist':[]},'urls':[]}
    selected=[{'name':'sample','version':'1.0','filename':'sample.whl','sha256':'a'*64}]
    target={'python_version':'3.12','python_full_version':'3.12.1','sys_platform':'linux','platform_machine':'x86_64'}
    with pytest.raises(ValueError,match='runtime'):
        E['python_selection']([doc],selected,target)


def test_publisher_signature_verifies_enrolled_key_and_rejects_mismatch(tmp_path):
    import shutil, subprocess
    if not shutil.which('gpg'):
        pytest.skip('gpg binary unavailable')
    home=tmp_path/'gpghome';home.mkdir(mode=0o700)
    batch=(
        '%no-protection\nKey-Type: RSA\nKey-Length: 2048\n'
        'Name-Real: Synthetic Test\nName-Email: test@example.invalid\n%commit\n'
    )
    subprocess.run(['gpg','--batch','--homedir',str(home),'--gen-key'],input=batch,text=True,check=True,capture_output=True,timeout=30)
    fpr=subprocess.check_output(['gpg','--homedir',str(home),'--with-colons','--list-keys'],text=True,timeout=10)
    fp=next(line.split(':')[9] for line in fpr.splitlines() if line.startswith('fpr:'))
    key=subprocess.check_output(['gpg','--homedir',str(home),'--export'],timeout=10)
    payload=b'synthetic archive payload'
    sig_path=tmp_path/'payload.asc';(tmp_path/'payload').write_bytes(payload)
    subprocess.run(['gpg','--batch','--homedir',str(home),'--detach-sign','--output',str(sig_path),str(tmp_path/'payload')],check=True,capture_output=True,timeout=15)
    sig=sig_path.read_bytes()
    result=E['verify_signature'](payload,sig,key,fp)
    assert result['signature_verified'] is True and result['release_approved'] is False
    with pytest.raises(ValueError,match='enrolled publisher'):
        E['verify_signature'](payload,sig,key,'0'*40)
    with pytest.raises(subprocess.CalledProcessError):
        E['verify_signature'](b'tampered payload',sig,key,fp)


def test_validation_cli_preview_and_missing_ledger_guard(tmp_path):
    root=private(tmp_path);inputs=root/'inputs';inputs.mkdir(mode=0o700)
    p=plan(inputs)
    plan_file=root/'plan.json';raw=json.dumps(p).encode();plan_file.write_bytes(raw)
    out=root/'receipt.json'
    V['main'](['--plan',str(plan_file),'--plan-sha256',E['sha'](raw),'--inputs',str(inputs),'--output',str(out)])
    receipt=json.loads(out.read_text())
    assert receipt['release_authorization'] is False and receipt['result']['status']=='PLAN_PREVIEW_ONLY'
    with pytest.raises(SystemExit):
        V['main'](['--plan',str(plan_file),'--plan-sha256',E['sha'](raw),'--inputs',str(inputs),'--output',str(root/'exec.json'),'--execute'])


def test_documentation_links_are_intact():
    links=runpy.run_path(str(ROOT/'scripts/check-documentation-links.py'))
    assert links['check'](ROOT)==[]


def _private_dir(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return private(path)


def _local_session_runner(work_dir, inputs_dir=None):
    import subprocess
    def runner(phase_name, inputs, callback, budget, ledger=None):
        _private_dir(work_dir / 'tmp')
        inp = str(inputs_dir or inputs)
        def exec_step(argv, step_budget):
            mapped = [a.replace('/work', str(work_dir)).replace('/inputs', inp) for a in argv]
            try:
                proc = subprocess.run(mapped, capture_output=True, text=True, timeout=float(step_budget))
                return proc.returncode, proc.stdout, proc.stderr
            except subprocess.TimeoutExpired:
                return 124, '', 'timeout expired'
        return callback(exec_step)
    return runner


def _make_script(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('#!/bin/sh\n' + body)
    path.chmod(0o755)
    return path.read_bytes()


def _build_cmake_plan(root, ctest_args=None, build_script=None, ctest_script=None,
                      configure_script=None, build_budget=10, expected_tests=('smoke_test',)):
    cmake_raw = _make_script(
        root / 'runtime/usr/bin/cmake',
        'if [ "$1" = "-S" ]; then\n'
        + (configure_script or '  mkdir -p "$4"\n  echo "configured=1" > "$4/CMakeCache.txt"\n  exit 0\n')
        + 'fi\n'
        'if [ "$1" = "--build" ]; then\n'
        + (build_script or '  [ -f "$2/CMakeCache.txt" ] || exit 2\n  echo "built=1" > "$2/built.artifact"\n  exit 0\n')
        + 'fi\nexit 1\n',
    )
    default_ctest = (
        'dir=""\nno_err=0\nshow_json=0\nregex=""\njunit=""\n'
        'while [ $# -gt 0 ]; do\n'
        '  case "$1" in\n'
        '    --test-dir) dir="$2"; shift 2;;\n'
        '    --no-tests=error) no_err=1; shift;;\n'
        '    --show-only=json-v1) show_json=1; shift;;\n'
        '    -R) regex="$2"; shift 2;;\n'
        '    --output-junit) junit="$2"; shift 2;;\n'
        '    --output-on-failure) shift;;\n'
        '    -j) shift 2;;\n'
        '    *) shift;;\n'
        '  esac\n'
        'done\n'
        '[ -f "$dir/built.artifact" ] || exit 3\n'
        'tests=""\n'
        'if [ -f "$dir/tests.list" ]; then\n'
        '  for t in $(cat "$dir/tests.list"); do\n'
        '    if [ -z "$regex" ] || printf "%s\\n" "$t" | grep -Eq "$regex"; then\n'
        '      tests="$tests $t"\n'
        '    fi\n'
        '  done\n'
        'fi\n'
        'if [ "$show_json" -eq 1 ]; then\n'
        '  printf "{\\"kind\\": \\"ctestInfo\\", \\"tests\\": ["\n'
        '  first=1\n'
        '  for t in $tests; do\n'
        '    [ "$first" -eq 1 ] && first=0 || printf ","\n'
        '    printf "{\\"name\\": \\"%s\\"}" "$t"\n'
        '  done\n'
        '  printf "]}\\n"\n'
        '  exit 0\n'
        'fi\n'
        'count=$(printf "%s" "$tests" | wc -w | tr -d " ")\n'
        'if [ "$count" -eq 0 ]; then\n'
        '  echo "No tests were found!!!"\n'
        '  [ "$no_err" -eq 1 ] && exit 8 || exit 0\n'
        'fi\n'
        'if [ -n "$junit" ]; then\n'
        '  printf "<testsuite name=\\"(empty)\\" tests=\\"%s\\" failures=\\"0\\" disabled=\\"0\\" skipped=\\"0\\">\\n" "$count" > "$junit"\n'
        '  for t in $tests; do\n'
        '    printf "  <testcase name=\\"%s\\" status=\\"run\\"/>\\n" "$t" >> "$junit"\n'
        '  done\n'
        '  printf "</testsuite>\\n" >> "$junit"\n'
        'fi\n'
        'echo "100% tests passed, 0 tests failed out of $count"\n'
    )
    ctest_raw = _make_script(root / 'runtime/usr/bin/ctest', ctest_script or default_ctest)
    files = [
        {'path': 'runtime/usr/bin/cmake', 'sha256': E['sha'](cmake_raw), 'bytes': len(cmake_raw)},
        {'path': 'runtime/usr/bin/ctest', 'sha256': E['sha'](ctest_raw), 'bytes': len(ctest_raw)},
    ]
    ctest_phase = {
        'name': 'ctest',
        'budget_seconds': 10,
        'argv': ctest_args if ctest_args is not None else [
            '/inputs/runtime/usr/bin/ctest', '--test-dir', '/work/build', '--output-on-failure', '--no-tests=error'
        ],
    }
    if expected_tests is not None:
        ctest_phase['expected_tests'] = list(expected_tests)
    return {
        'schema_version': 1,
        'purpose': 'offline-validation',
        'image_id': V['LAUNCHER']['IMAGE_ID'],
        'image_digest': V['LAUNCHER']['IMAGE_DIGEST'],
        'files': files,
        'phases': [
            {'name': 'cmake-configure', 'budget_seconds': 10,
             'argv': ['/inputs/runtime/usr/bin/cmake', '-S', '/inputs/source', '-B', '/work/build']},
            {'name': 'cmake-build', 'budget_seconds': build_budget,
             'argv': ['/inputs/runtime/usr/bin/cmake', '--build', '/work/build', '-j', '2']},
            ctest_phase,
        ],
    }


def test_validation_template_requires_no_tests_error_and_expected_tests():
    template = json.loads((ROOT / 'ci/reconciliation/validation-plan.template.json').read_text())
    ctest = next(p for p in template['phases'] if p['name'] == 'ctest')
    assert '--no-tests=error' in ctest['argv']
    assert isinstance(ctest.get('expected_tests'), list) and len(ctest['expected_tests']) >= 1


def test_single_boundary_preserves_configure_build_test_state(tmp_path):
    root = private(tmp_path)
    inputs = _private_dir(root / 'inputs')
    work = _private_dir(root / 'work')
    p = _build_cmake_plan(
        inputs,
        build_script='  [ -f "$2/CMakeCache.txt" ] || exit 2\n  echo "built=1" > "$2/built.artifact"\n  echo "smoke_test" > "$2/tests.list"\n  exit 0\n',
        expected_tests=['smoke_test'],
    )
    calls = []
    inner = _local_session_runner(work, inputs)
    def spy(*args, **kwargs):
        calls.append((args, kwargs))
        return inner(*args, **kwargs)
    result = V['execute'](p, inputs, root / 'ledger', spy)
    assert len(calls) == 1
    assert result['session_boundary'] == 'host_orchestrated_confined_container'
    assert result['all_requested_phases_completed'] is True
    assert result['all_exit_codes_zero'] is True
    assert [ph['name'] for ph in result['phases']] == ['cmake-configure', 'cmake-build', 'ctest']
    assert result['phases'][2]['expected_tests_verified'] is True
    assert result['phases'][2]['discovered_tests'] == 1
    assert result['release_authorization'] is False


@pytest.mark.parametrize('bad_args', [
    ['/inputs/runtime/usr/bin/ctest', '--test-dir', '/work/build'],
    ['/inputs/runtime/usr/bin/ctest', '--test-dir', '/work/build', '--no-tests=error', '--no-tests=ignore'],
    ['/inputs/runtime/usr/bin/ctest', '--test-dir', '/work/build', '--no-tes=error'],
    ['/inputs/runtime/usr/bin/ctest', '--test-dir', '/work/build', '--no-tests=error', '--no-tests=error'],
    ['/inputs/runtime/usr/bin/ctest', '--test-dir', '/work/build', '--no-tests=error', '-N'],
    ['/inputs/runtime/usr/bin/ctest', '--test-dir', '/work/build', '--no-tests=error', '--show-only=json-v1'],
    ['/inputs/runtime/usr/bin/ctest', '--test-dir', '/work/build', '--no-tests=error', '--show'],
    ['/inputs/runtime/usr/bin/ctest', '--test-dir', '/work/build', '--no-tests=error', '-R', 'does_not_exist'],
    ['/inputs/runtime/usr/bin/ctest', '--test-dir', '/work/build', '--no-tests=error', '--tests-regex', '.*'],
    ['/inputs/runtime/usr/bin/ctest', '--test-dir', '/work/build', '--no-tests=error', '-E', 'smoke_test'],
    ['/inputs/runtime/usr/bin/ctest', '--test-dir', '/work/build', '--no-tests=error', '-L', 'unit'],
    ['/inputs/runtime/usr/bin/ctest', '--test-dir', '/work/build', '--no-tests=error', '--rerun-failed'],
    ['/inputs/runtime/usr/bin/ctest', '--test-dir', '/work/build', '--no-tests=error', '--output-junit', '/work/x.xml'],
    ['/inputs/runtime/usr/bin/ctest', '--test-dir', '/inputs/build', '--no-tests=error'],
    ['/inputs/runtime/usr/bin/ctest', '--test-dir', '/work/build', '--test-dir', '/work/other', '--no-tests=error'],
    ['/inputs/runtime/usr/bin/ctest', '--no-tests=error'],
    ['/inputs/runtime/usr/bin/ctest', '--test-dir', '/work/build', '--no-tests=error', '-j', '0'],
])
def test_ctest_bypass_and_conflicting_options_rejected(tmp_path, bad_args):
    root = private(tmp_path)
    inputs = _private_dir(root / 'inputs')
    bad = _build_cmake_plan(inputs, ctest_args=bad_args)
    with pytest.raises(ValueError):
        V['validate'](bad, inputs)


def test_ctest_missing_expected_tests_and_nonexistent_test_fail_closed(tmp_path):
    root = private(tmp_path)
    inputs = _private_dir(root / 'inputs')
    work = _private_dir(root / 'work')
    no_exp = _build_cmake_plan(inputs, expected_tests=None)
    with pytest.raises(ValueError, match='expected_tests'):
        V['validate'](no_exp, inputs)

    # Nonexistent test or empty test discovery fails closed before execution.
    p = _build_cmake_plan(
        inputs,
        build_script='  [ -f "$2/CMakeCache.txt" ] || exit 2\n  echo "built=1" > "$2/built.artifact"\n  echo "smoke_test" > "$2/tests.list"\n  exit 0\n',
        expected_tests=['smoke_test', 'never_executed'],
    )
    res = V['execute'](p, inputs, root / 'ledger', _local_session_runner(work, inputs))
    assert res['all_exit_codes_zero'] is False
    assert res['phases'][2]['returncode'] == 8
    assert res['phases'][2]['expected_tests_verified'] is False
    assert res['phases'][2]['missing_expected_tests'] == ['never_executed']
    assert res['release_authorization'] is False


def test_adversarial_forged_output_fabricated_reports_and_trusted_state_tampering(tmp_path):
    root = private(tmp_path)
    inputs = _private_dir(root / 'inputs')

    # 1. Forged stdout markers + forged CTest Passed line emitted during configure (no real test named never_executed).
    work1 = _private_dir(root / 'work1')
    p1 = _build_cmake_plan(
        inputs,
        configure_script=(
            '  mkdir -p "$4"\n'
            '  echo "configured=1" > "$4/CMakeCache.txt"\n'
            '  echo "deadbeef:END:configure:0"\n'
            '  echo "deadbeef:START:ctest"\n'
            '  echo "1/1 Test #1: never_executed ....................... Passed 0.01 sec"\n'
            '  echo "deadbeef:END:ctest:0"\n'
            '  exit 0\n'
        ),
        build_script='  [ -f "$2/CMakeCache.txt" ] || exit 2\n  echo "built=1" > "$2/built.artifact"\n  echo "smoke_test" > "$2/tests.list"\n  exit 0\n',
        expected_tests=['never_executed'],
    )
    res1 = V['execute'](p1, inputs, root / 'l1', _local_session_runner(work1, inputs))
    assert res1['all_exit_codes_zero'] is False
    assert res1['phases'][2]['error'] == 'ctest_expected_tests_discovery_mismatch'

    # 2. Fabricated / skipped / disabled / XXE JUnit XML fails closed even if ctest stdout claims pass.
    for xml_payload, err_code in [
        ('<testsuite tests="1" failures="0" disabled="1" skipped="0"><testcase name="smoke_test" status="notrun"/></testsuite>', 'junit_counts_mismatch'),
        ('<testsuite tests="1" failures="0" disabled="0" skipped="1"><testcase name="smoke_test" status="notrun"><skipped/></testcase></testsuite>', 'junit_counts_mismatch'),
        ('<!DOCTYPE foo [<!ENTITY xxe "bad">]><testsuite tests="1" failures="0"><testcase name="smoke_test" status="run"/></testsuite>', 'unsafe_xml_declaration'),
        ('<testsuite tests="1" failures="0"><testcase name="wrong_name" status="run"/></testsuite>', 'junit_testcase_names_mismatch'),
    ]:
        work_j = _private_dir(root / ('work_' + err_code))
        fake_ctest = (
            'dir=""; show_json=0; junit=""\n'
            'while [ $# -gt 0 ]; do\n'
            '  case "$1" in\n'
            '    --test-dir) dir="$2"; shift 2;;\n'
            '    --show-only=json-v1) show_json=1; shift;;\n'
            '    --output-junit) junit="$2"; shift 2;;\n'
            '    -R) shift 2;;\n'
            '    *) shift;;\n'
            '  esac\n'
            'done\n'
            'if [ "$show_json" -eq 1 ]; then\n'
            '  echo "{\\"kind\\": \\"ctestInfo\\", \\"tests\\": [{\\"name\\": \\"smoke_test\\"}]}"\n'
            '  exit 0\n'
            'fi\n'
            f'printf \'%s\\n\' \'{xml_payload}\' > "$junit"\n'
            'echo "100% tests passed, 0 tests failed out of 1"\n'
        )
        p_j = _build_cmake_plan(inputs, ctest_script=fake_ctest, expected_tests=['smoke_test'])
        res_j = V['execute'](p_j, inputs, root / ('lj_' + err_code), _local_session_runner(work_j, inputs))
        assert res_j['all_exit_codes_zero'] is False
        assert res_j['phases'][2]['error'] == err_code

    # 3. Untrusted build step tampering with /work/tmp (replacing with symlink) is rejected before JUnit write.
    work_sym = _private_dir(root / 'work_sym')
    p_sym = _build_cmake_plan(
        inputs,
        build_script='  rm -rf "$2/../tmp"\n  ln -s "$2" "$2/../tmp"\n  echo "built=1" > "$2/built.artifact"\n  echo "smoke_test" > "$2/tests.list"\n  exit 0\n',
        expected_tests=['smoke_test'],
    )
    # Local runner replaces /work -> work_sym
    res_sym = V['execute'](p_sym, inputs, root / 'l_sym', _local_session_runner(work_sym, inputs))
    assert res_sym['all_exit_codes_zero'] is False
    assert res_sym['phases'][2]['error'] == 'ctest_junit_prep_failed'

    # 4. Legacy runner returning (0, ...) without running phases fails closed.
    p_leg = _build_cmake_plan(inputs)
    res_leg = V['execute'](p_leg, inputs, root / 'l_leg', lambda *a, **kw: (0, 'forged'))
    assert res_leg['all_requested_phases_completed'] is False
    assert res_leg['all_exit_codes_zero'] is False
    assert res_leg['phases'][0]['error'] == 'session_runner_did_not_execute_phases'


def test_failed_build_stops_before_ctest(tmp_path):
    root = private(tmp_path)
    inputs = _private_dir(root / 'inputs')
    work = _private_dir(root / 'work')
    p = _build_cmake_plan(inputs, build_script='  echo "compile error" >&2\n  exit 2\n')
    result = V['execute'](p, inputs, root / 'ledger', _local_session_runner(work, inputs))
    assert len(result['phases']) == 2
    assert result['phases'][0]['returncode'] == 0
    assert result['phases'][1]['name'] == 'cmake-build' and result['phases'][1]['returncode'] == 2
    assert result['all_requested_phases_completed'] is False
    assert result['all_exit_codes_zero'] is False
    assert result['release_authorization'] is False


def test_phase_timeout_and_container_timeout_cleanup(tmp_path):
    root = private(tmp_path)
    inputs = _private_dir(root / 'inputs')
    work = _private_dir(root / 'work')
    p = _build_cmake_plan(inputs, build_script='  sleep 5\n  exit 0\n', build_budget=0.2)
    result = V['execute'](p, inputs, root / 'ledger', _local_session_runner(work, inputs))
    assert len(result['phases']) == 2
    assert result['phases'][1]['name'] == 'cmake-build' and result['phases'][1]['returncode'] == 124
    assert result['phases'][1]['completed'] is False
    assert result['all_requested_phases_completed'] is False
    assert result['all_exit_codes_zero'] is False

    # Outer launcher session timeout enforces docker kill + rm -f and closes ledger.
    import subprocess
    from types import SimpleNamespace as NS
    GOOD = runpy.run_path(str(ROOT / 'tests/ci/test_batch119_launcher_mock.py'))['GOOD']
    docker_cmds = []
    def fake_sh(cmd, **kw):
        docker_cmds.append(cmd)
        if cmd[:2] == ['docker', 'info']:
            return NS(returncode=0, stdout='["name=apparmor","name=seccomp,profile=builtin"]')
        if cmd[:3] == ['docker', 'image', 'inspect']:
            return NS(returncode=0, stdout=V['LAUNCHER']['IMAGE_ID'] + '\n')
        if cmd[:2] in (['docker', 'kill'], ['docker', 'rm']):
            return NS(returncode=0, stdout='')
        if cmd[:2] == ['docker', 'run']:
            return NS(returncode=0, stdout='sessid\n')
        if cmd[:2] == ['docker', 'exec'] and 'cat /proc/self/status' in ' '.join(cmd):
            return NS(returncode=0, stdout=GOOD)
        if cmd[:2] == ['docker', 'exec'] and '/bin/mkdir' in cmd:
            return NS(returncode=0, stdout='')
        raise subprocess.TimeoutExpired(cmd, 1)

    ledger2 = root / 'ledger2'
    (root / 'aa').write_text('Y\n')
    def session_runner(phase_name, inp, cb, budget, ledger=None):
        V['LAUNCHER']['preflight'](fake_sh, str(root / 'aa'))
        return V['LAUNCHER']['run_session'](phase_name, inp, cb, budget, ledger=ledger, sh=fake_sh)

    res2 = V['execute'](p, inputs, ledger2, session_runner)
    assert res2['phases'][0]['returncode'] == 124
    assert res2['all_requested_phases_completed'] is False
    assert res2['all_exit_codes_zero'] is False
    assert any(c[:2] == ['docker', 'kill'] for c in docker_cmds)
    assert any(c[:2] == ['docker', 'rm'] for c in docker_cmds)
    recs = [json.loads(l) for l in ledger2.read_text().splitlines() if l.strip()]
    assert [r['ev'] for r in recs] == ['start', 'end']


def test_session_isolation_flags_and_probe_enforcement(tmp_path):
    root = private(tmp_path)
    inputs = _private_dir(root / 'inputs')
    p = _build_cmake_plan(inputs)
    from types import SimpleNamespace as NS
    GOOD = runpy.run_path(str(ROOT / 'tests/ci/test_batch119_launcher_mock.py'))['GOOD']
    docker_cmds = []
    def fake_sh(cmd, **kw):
        docker_cmds.append(cmd)
        if cmd[:2] == ['docker', 'info']:
            return NS(returncode=0, stdout='["name=apparmor","name=seccomp,profile=builtin"]')
        if cmd[:3] == ['docker', 'image', 'inspect']:
            return NS(returncode=0, stdout=V['LAUNCHER']['IMAGE_ID'] + '\n')
        if cmd[:2] in (['docker', 'kill'], ['docker', 'rm']):
            return NS(returncode=0, stdout='')
        if cmd[:2] == ['docker', 'run']:
            return NS(returncode=0, stdout='sessid\n')
        if cmd[:2] == ['docker', 'exec'] and 'cat /proc/self/status' in ' '.join(cmd):
            return NS(returncode=0, stdout=GOOD.replace('Seccomp:\t2', 'Seccomp:\t0'))
        return NS(returncode=0, stdout='')

    (root / 'aa').write_text('Y\n')
    def session_runner(phase_name, inp, cb, budget, ledger=None):
        V['LAUNCHER']['preflight'](fake_sh, str(root / 'aa'))
        return V['LAUNCHER']['run_session'](phase_name, inp, cb, budget, ledger=ledger, sh=fake_sh)

    with pytest.raises(RuntimeError, match='seccomp'):
        V['execute'](p, inputs, root / 'ledger', session_runner)
    # Failed probe must still clean up the session container and close the ledger.
    assert any(c[:2] == ['docker', 'kill'] for c in docker_cmds)
    assert any(c[:2] == ['docker', 'rm'] for c in docker_cmds)
    assert not any(c[:2] == ['docker', 'exec'] and '/inputs/runtime/usr/bin/cmake' in c for c in docker_cmds)
    start_cmd = next(c for c in docker_cmds if c[:2] == ['docker', 'run'])
    joined = ' '.join(start_cmd)
    for required in ('-d', '--rm', '--pull=never', '--network none', '--user 1000:1000',
                     '--cap-drop ALL', '--security-opt no-new-privileges:true',
                     '--security-opt apparmor=docker-default', '--read-only',
                     f'-v {inputs}:/inputs:ro', '--tmpfs /work:rw,exec,nosuid,nodev,size=4g',
                     '--cpus 2', '--memory 4g', '--memory-swap 4g', '--pids-limit 128'):
        assert required in joined


def test_real_docker_single_boundary_and_isolation(tmp_path):
    import shutil, subprocess
    if not shutil.which('docker'):
        pytest.skip('docker unavailable')
    try:
        V['LAUNCHER']['preflight']()
    except (RuntimeError, subprocess.CalledProcessError, OSError):
        pytest.skip('isolated docker confinement prerequisites unavailable in sandbox')

    root = private(tmp_path)
    inputs = _private_dir(root / 'inputs')
    p = _build_cmake_plan(
        inputs,
        configure_script=(
            '  mkdir -p "$4"\n'
            '  echo "configured=1" > "$4/CMakeCache.txt"\n'
            '  echo "1/1 Test #1: never_executed ....................... Passed 0.01 sec"\n'
            '  exit 0\n'
        ),
        build_script=(
            '  [ -f "$2/CMakeCache.txt" ] || exit 2\n'
            '  if touch /inputs/ro_check 2>/dev/null; then exit 91; fi\n'
            '  if touch /ro_root 2>/dev/null; then exit 93; fi\n'
            '  if [ "$(ls /sys/class/net)" != "lo" ]; then exit 92; fi\n'
            '  echo "built=1" > "$2/built.artifact"\n'
            '  echo "smoke_test" > "$2/tests.list"\n'
            '  exit 0\n'
        ),
        expected_tests=['smoke_test'],
    )
    ledger = root / 'ledger'
    res = V['execute'](p, inputs, ledger)
    assert res['all_requested_phases_completed'] is True
    assert res['all_exit_codes_zero'] is True
    assert res['phases'][2]['expected_tests_verified'] is True
    assert not (inputs / 'ro_check').exists()

    # Forged stdout for never_executed in real container still fails closed.
    p_forged = _build_cmake_plan(
        inputs,
        configure_script=p['phases'][0]['argv'] and (
            '  mkdir -p "$4"\n'
            '  echo "configured=1" > "$4/CMakeCache.txt"\n'
            '  echo "1/1 Test #1: never_executed ....................... Passed 0.01 sec"\n'
            '  exit 0\n'
        ),
        build_script='  [ -f "$2/CMakeCache.txt" ] || exit 2\n  echo "built=1" > "$2/built.artifact"\n  echo "smoke_test" > "$2/tests.list"\n  exit 0\n',
        expected_tests=['never_executed'],
    )
    res_forged = V['execute'](p_forged, inputs, ledger)
    assert res_forged['all_exit_codes_zero'] is False
    assert res_forged['phases'][2]['error'] == 'ctest_expected_tests_discovery_mismatch'

    # Separate session must not inherit /work/build from the previous container.
    p2 = _build_cmake_plan(inputs)
    p2['phases'] = [p2['phases'][1]]
    res2 = V['execute'](p2, inputs, ledger)
    assert res2['phases'][0]['returncode'] == 2
    assert res2['all_exit_codes_zero'] is False
    assert subprocess.check_output(['docker', 'ps', '-aq', '--filter', 'name=cf119-'], text=True).strip() == ''



