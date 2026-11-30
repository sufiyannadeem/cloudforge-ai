"""Offline TLS-context wiring; real CSI certificates/SANs still need live acceptance."""
import json
import ssl
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from . import inference_client

BODY=json.dumps({'evidence':[{'signal':'latency','state':'degraded'}]})


def test_inference_ca_is_separate_and_hostname_verification_preserved(monkeypatch,tmp_path):
    key=tmp_path/'key';key.write_bytes(b'nonfunctional-fixture-'+b'x'*40)
    monkeypatch.setenv('AI_INTERNAL_KEY_FILE',str(key))
    monkeypatch.setenv('APP_ENV','production')
    monkeypatch.setenv('AI_INFERENCE_CA_FILE','/fixture/inference-ca')
    monkeypatch.setenv('SSL_CERT_FILE','/fixture/monitoring-ca')
    context=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    create=Mock(return_value=context);monkeypatch.setattr(inference_client.ssl,'create_default_context',create)
    result=dict(status='success',provider='gemini',model='gemini-2.5-flash',
                content=json.dumps(dict(assessment='degraded',confidence='low',citations=[0])))
    class Reply:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self,limit):assert limit==8193;return json.dumps(result).encode()
    def build(*handlers):
        assert handlers[1]._context is context
        assert context.check_hostname and context.verify_mode==ssl.CERT_REQUIRED
        assert handlers[0]().redirect_request(None,None,None,None,None,None) is None
        def send(request,timeout):
            assert request.full_url=='https://ai-inference.cloudforge.svc.cluster.local:8443/v1/infer'
            assert json.loads(request.data)==json.loads(BODY)
            return Reply()
        return SimpleNamespace(open=send)
    monkeypatch.setattr(inference_client.urllib.request,'build_opener',build)
    assert inference_client.infer_aggregates(BODY).status=='success'
    create.assert_called_once_with(cafile='/fixture/inference-ca')


@pytest.mark.parametrize('missing',[True,False])
def test_missing_or_invalid_private_ca_blocks_without_disclosure(monkeypatch,missing,caplog):
    monkeypatch.setenv('APP_ENV','production')
    if missing:monkeypatch.delenv('AI_INFERENCE_CA_FILE',raising=False)
    else:monkeypatch.setenv('AI_INFERENCE_CA_FILE','/missing/ca')
    monkeypatch.setattr(inference_client.ssl,'create_default_context',Mock(side_effect=OSError('DSN=secret-canary')))
    send=Mock(side_effect=AssertionError('No request without valid CA'))
    monkeypatch.setattr(inference_client.urllib.request,'build_opener',send)
    result=inference_client.infer_aggregates(BODY)
    assert result.status=='blocked' and 'canary' not in str(result) and 'canary' not in caplog.text
    send.assert_not_called()
