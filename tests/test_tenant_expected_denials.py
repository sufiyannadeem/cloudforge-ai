"""Narrow test expectations only. Production denial classifier is unchanged."""
import hashlib,json,runpy,sys
from pathlib import Path
from types import SimpleNamespace
import pytest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
LIVE=runpy.run_path(str(ROOT/'scripts/verify-tenant-acceptance.py'))

OVERLAPPING_EXPECTATIONS={
 ('cloudforge-tenant-workloads','missing-required-volume'):frozenset({'tenant-only-bounded-tmp-volume','tenant-only-tmp-mount'}),
 ('cloudforge-tenant-namespaces','absent-labels'):frozenset({'tenant-namespace-binding','tenant-restricted-namespace'}),
 ('cloudforge-tenant-services','missing-service-selector'):frozenset({'tenant-service-project-selector','tenant-service-identity'}),
 ('cloudforge-tenant-services','missing-service-identity-labels'):frozenset({'tenant-service-identity','tenant-service-environment-immutable'}),
}


def expected_messages(case,policy,expectation):
    if isinstance(expectation,str):messages=frozenset({expectation})
    elif isinstance(expectation,frozenset) and all(isinstance(x,str) for x in expectation):messages=expectation
    else:raise ValueError('Invalid exact semantic expectation')
    if not messages:raise ValueError('Empty semantic expectation')
    audited=OVERLAPPING_EXPECTATIONS.get((policy,case))
    if audited is not None:
        if messages!=audited:raise ValueError('Expectation differs from audited violated-rule set')
    elif len(messages)!=1:raise ValueError('Multi-rule expectation is not audited for this exact case/policy')
    return messages


def require_expected_denial(gate,response,case,policy,expectation):
    # Parse the SAME response only. Never repeat an API request or bypass the classifier.
    for message in sorted(expected_messages(case,policy,expectation)):
        try:gate.admission_denial(response,message,policy)
        except ValueError:continue
        return message
    raise ValueError('No exact audited policy/binding/message denial for regression '+case)


SEQUENCE83_STDERR='The namespaces "cf-11111111-1111-4111-8111-111111111111" is invalid: : ValidatingAdmissionPolicy \'cloudforge-tenant-namespaces\' with binding \'cloudforge-tenant-namespaces\' denied request: tenant-namespace-binding\n'
SEQUENCE80_STDERR='The namespaces "cf-11111111-1111-4111-8111-111111111111" is invalid: : ValidatingAdmissionPolicy \'cloudforge-tenant-namespaces\' with binding \'cloudforge-tenant-namespaces\' denied request: tenant-restricted-namespace\n'
SEQUENCE83_STDERR_SHA256='6772973a48e0dd236395ff962db0da99e5a6e2b78ff8580153f62e66daf3432b'


def response(text=SEQUENCE83_STDERR,code=1):return SimpleNamespace(returncode=code,stderr=text,stdout='')

def accepted(text=SEQUENCE83_STDERR,code=1,case='absent-labels',policy='cloudforge-tenant-namespaces',expectation=None):
    if expectation is None:expectation=OVERLAPPING_EXPECTATIONS[('cloudforge-tenant-namespaces','absent-labels')]
    return require_expected_denial(LIVE['LiveGate']('unit-only'),response(text,code),case,policy,expectation)


def test_exact_retained_sequence83_is_accepted_as_namespace_binding():
    assert hashlib.sha256(SEQUENCE83_STDERR.encode()).hexdigest()==SEQUENCE83_STDERR_SHA256
    assert accepted()=='tenant-namespace-binding'


def test_other_legitimate_rule_is_accepted_using_exact_retained_sequence80():
    assert accepted(SEQUENCE80_STDERR)=='tenant-restricted-namespace'


@pytest.mark.parametrize('change',['wrong-policy','wrong-binding','unrelated-message','cel-error','mixed-cel-error','warning-only'])
def test_retained_response_variants_do_not_pass(change):
    text=SEQUENCE83_STDERR
    if change=='wrong-policy':text=text.replace('cloudforge-tenant-namespaces','cloudforge-tenant-services')
    if change=='wrong-binding':text=text.replace("with binding 'cloudforge-tenant-namespaces'","with binding 'unknown-binding'")
    if change=='unrelated-message':text=text.replace('tenant-namespace-binding','tenant-service-identity')
    if change=='cel-error':text=text.replace('tenant-namespace-binding',"expression 'x' resulted in error: no such key: labels")
    if change=='mixed-cel-error':text=text.rstrip()+", expression 'x' resulted in error: no such key: labels\n"
    if change=='warning-only':text='Error from server (Forbidden): unrelated quota failure\nWarning: '+text
    with pytest.raises(ValueError):accepted(text)


@pytest.mark.parametrize('code',[0,2,130,-9])
def test_exact_text_does_not_override_transport_exit(code):
    with pytest.raises(ValueError):accepted(code=code)


def test_sets_are_narrow_case_policy_specific_and_not_expandable():
    for args in [
      ('other-case','cloudforge-tenant-namespaces',frozenset({'tenant-namespace-binding','tenant-restricted-namespace'})),
      ('absent-labels','cloudforge-tenant-services',frozenset({'tenant-namespace-binding','tenant-restricted-namespace'})),
      ('absent-labels','cloudforge-tenant-namespaces',frozenset({'tenant-namespace-binding','tenant-restricted-namespace','tenant-service-identity'})),
      ('absent-labels','cloudforge-tenant-namespaces','tenant-restricted-namespace'),
    ]:
        with pytest.raises(ValueError):expected_messages(*args)


def test_single_rule_case_cannot_use_other_legitimate_namespace_denial():
    with pytest.raises(ValueError):accepted(case='missing-enforce',expectation='tenant-restricted-namespace')


def test_matcher_never_issues_api_requests_and_evidence_metadata_is_json_safe():
    gate=LIVE['LiveGate']('unit-only')
    def forbidden(*a,**k):raise AssertionError('Parsing must not issue requests')
    gate.kubectl=forbidden
    expected=OVERLAPPING_EXPECTATIONS[('cloudforge-tenant-namespaces','absent-labels')]
    matched=require_expected_denial(gate,response(),'absent-labels','cloudforge-tenant-namespaces',expected)
    assert json.loads(json.dumps({'expected_messages':sorted(expected),'matched_message':matched}))['matched_message']=='tenant-namespace-binding'
