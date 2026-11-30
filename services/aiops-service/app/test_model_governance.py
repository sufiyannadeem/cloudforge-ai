"""All provider/Secrets Manager traffic is mocked. No production model approved."""
import asyncio
from datetime import datetime, timedelta, timezone
import json
import sqlite3
from types import SimpleNamespace
from unittest.mock import Mock

import httpx2 as httpx
import pytest
from . import model_contract, gemini_provider, inference_main
from .ai_provider import AIProvider
from .legacy_usage import UsageLedger

PROMPT='{"evidence":[{"signal":"latency","state":"unknown"}]}'

@pytest.fixture
def approved_contract_fixture(monkeypatch,tmp_path):
    contract={'schema_version':1,'approved':True,'reviewed_by':'synthetic-test-reviewer',
              'approved_until':(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),
              'request_model':'gemini-synthetic-model','response_versions':['gemini-synthetic-model-001']}
    path=tmp_path/'contract.json';path.write_text(json.dumps(contract))
    monkeypatch.setattr(model_contract,'CONTRACT_PATH',path)
    for key,value in {'AI_PROVIDER':'gemini','AI_MODEL':contract['request_model'],
        'AI_WORKLOAD':'inference','AI_DISCLOSURE_APPROVED':'true','AI_TERMS_APPROVED':'true',
        'AI_BILLING_MODE':'free_only','AI_LEDGER_HOST':'offline.invalid',
        'AI_GEMINI_SECRET_ARN':'arn:aws:secretsmanager:eu-west-1:123456789012:secret:cloudforge/prod/ai-inference/key-Abc123'}.items():
        monkeypatch.setenv(key,value)
    for key in ('AWS_ACCESS_KEY_ID','AWS_SECRET_ACCESS_KEY','AWS_PROFILE'):monkeypatch.delenv(key,raising=False)
    return contract

@pytest.fixture
def mocked_provider(monkeypatch,approved_contract_fixture):
    response={'modelVersion':approved_contract_fixture['response_versions'][0],
              'candidates':[{'finishReason':'STOP','content':{'parts':[{'text':json.dumps(
                  {'assessment':'insufficient_evidence','confidence':'low','citations':[0]})}]}}]}
    calls=[]
    class Response:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self,limit):return json.dumps(response).encode()
    def open_request(request,timeout):
        calls.append(request)
        assert json.loads(request.data)['contents'][0]['parts'][0]['text']==json.dumps(json.loads(PROMPT))
        return Response()
    monkeypatch.setattr('boto3.client',lambda *a,**kw:SimpleNamespace(get_secret_value=lambda **kw:{'SecretString':'{"api_key":"synthetic-only"}'}))
    monkeypatch.setattr('urllib.request.build_opener',lambda *a:SimpleNamespace(open=open_request))
    return response,calls


def test_approved_identity_reports_actual_version(mocked_provider):
    result=AIProvider().analyze('private runbook must stay local',PROMPT)
    assert result.status=='success'
    assert result.model=='gemini-synthetic-model-001'
    assert len(mocked_provider[1])==1

@pytest.mark.parametrize('identity',[None,'','unknown-model','gemini-synthetic-model-002',
    'gemini-synthetic-model-001 ',['gemini-synthetic-model-001'],{},1,True,
    'models/gemini-synthetic-model-001','gemini-synthetic-model-001\n','x'*129])
def test_missing_substituted_and_malformed_versions_block(mocked_provider,identity):
    response,calls=mocked_provider
    if identity is None:response.pop('modelVersion')
    else:response['modelVersion']=identity
    result=AIProvider().analyze('',PROMPT)
    assert result.status=='blocked' and result.content is None
    assert len(calls)==1 # No fallback/retry.


def test_contradictory_model_identity_blocks(mocked_provider):
    mocked_provider[0]['model']='substituted-model'
    assert AIProvider().analyze('',PROMPT).status=='blocked'


def test_pending_source_contract_cannot_be_enabled_by_flags(monkeypatch):
    from pathlib import Path
    monkeypatch.setattr(model_contract,'CONTRACT_PATH',Path(model_contract.__file__).with_name('gemini-model-contract.json'))
    for key,value in {'AI_PROVIDER':'gemini','AI_MODEL':'gemini-2.5-flash','AI_WORKLOAD':'inference',
        'AI_DISCLOSURE_APPROVED':'true','AI_TERMS_APPROVED':'true','AI_BILLING_MODE':'free_only',
        'AI_LEDGER_HOST':'offline.invalid'}.items():monkeypatch.setenv(key,value)
    deny=Mock(side_effect=AssertionError('No external I/O permitted'))
    monkeypatch.setattr('boto3.client',deny);monkeypatch.setattr('urllib.request.build_opener',deny)
    assert not AIProvider().enabled
    assert AIProvider().analyze('',PROMPT).status=='blocked'
    deny.assert_not_called()

@pytest.mark.parametrize('change',[{'approved':False},{'approved_until':'2000-01-01T00:00:00Z'},
    {'approved_until':'malformed'},{'response_versions':[]},{'response_versions':['*']},
    {'reviewed_by':None},{'schema_version':True}])
def test_invalid_or_expired_approval_denies_io(approved_contract_fixture,monkeypatch,change):
    contract={**approved_contract_fixture,**change};model_contract.CONTRACT_PATH.write_text(json.dumps(contract))
    deny=Mock(side_effect=AssertionError('No I/O'))
    monkeypatch.setattr('boto3.client',deny)
    assert not AIProvider().enabled
    assert AIProvider().analyze('',PROMPT).status=='blocked'
    deny.assert_not_called()


def test_disabled_provider_has_no_io(mocked_provider,monkeypatch):
    monkeypatch.setenv('AI_PROVIDER','disabled')
    assert AIProvider().analyze('',PROMPT).status=='disabled'
    assert mocked_provider[1]==[]


def test_spent_reservation_retained_on_model_rejection(mocked_provider,monkeypatch,tmp_path):
    mocked_provider[0]['modelVersion']='substituted-model'
    monkeypatch.setattr('app.workload_policy.validate_workload',lambda:None)
    monkeypatch.setattr(inference_main,'verify_request',lambda *a:{'nonce':'synthetic','body':'digest','exp':123})
    ledger=UsageLedger(str(tmp_path/'reservations.db'));seen=set()
    def reserve(nonce,*args):
        if nonce in seen:return False
        ledger.reserve(100);seen.add(nonce);return True
    monkeypatch.setattr(inference_main,'reserve_request',reserve)
    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=inference_main.app),base_url='https://fixture.invalid') as client:
            first=await client.post('/v1/infer',content=PROMPT,headers={'X-CloudForge-Identity':'synthetic'})
            replay=await client.post('/v1/infer',content=PROMPT,headers={'X-CloudForge-Identity':'synthetic'})
            return first,replay
    first,replay=asyncio.run(run())
    assert first.json()['status']=='blocked' and replay.status_code==429
    assert len(mocked_provider[1])==1
    with sqlite3.connect(ledger.path) as db:assert db.execute('SELECT sum(paise) FROM usage').fetchone()==(100,)


def test_disabled_worker_does_not_reserve_or_contact_provider(monkeypatch):
    monkeypatch.setenv('AI_PROVIDER','disabled')
    monkeypatch.setattr(inference_main,'verify_request',lambda *a:{'nonce':'synthetic','body':'digest','exp':123})
    reserve=Mock(side_effect=AssertionError('Disabled worker must not reserve'))
    monkeypatch.setattr(inference_main,'reserve_request',reserve)
    deny=Mock(side_effect=AssertionError('No external provider'))
    monkeypatch.setattr('boto3.client',deny);monkeypatch.setattr('urllib.request.build_opener',deny)
    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=inference_main.app),base_url='https://fixture.invalid') as client:
            return await client.post('/v1/infer',content=PROMPT,headers={'X-CloudForge-Identity':'synthetic'})
    assert asyncio.run(run()).json()['status']=='blocked'
    reserve.assert_not_called();deny.assert_not_called()


def test_duplicate_identity_fields_rejected():
    with pytest.raises(ValueError):json.loads('{"modelVersion":"approved","modelVersion":"substituted"}',object_pairs_hook=model_contract.unique_object)
