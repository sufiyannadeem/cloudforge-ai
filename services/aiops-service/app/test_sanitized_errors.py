from types import SimpleNamespace
import re
from unittest.mock import Mock
import pytest
from fastapi import HTTPException
from . import remediation_routes, anomaly_routes
from .safe_errors import safe_failure

CANARY = 'postgresql://secret-user:canary-password@private-db/internal?token=canary-token'

@pytest.mark.parametrize('error,status', [(PermissionError,409),(LookupError,404),(ValueError,409),(RuntimeError,502)])
def test_remediation_errors_never_echo_exception(monkeypatch, caplog, error, status):
    service=SimpleNamespace(remediations=SimpleNamespace(get=lambda _:SimpleNamespace(incident_id='incident')),verify=Mock(side_effect=error(CANARY)))
    monkeypatch.setattr(remediation_routes,'service',service)
    with pytest.raises(HTTPException) as caught:
        remediation_routes.verify_remediation('incident','proposal',{'actor':'operator'})
    exc=caught.value
    assert exc.status_code==status
    assert re.fullmatch('[a-f0-9]{32}',exc.headers['X-Correlation-ID'])
    assert CANARY not in str(exc.detail)+caplog.text
    assert 'Traceback' not in caplog.text
    assert exc.headers['X-Correlation-ID'] in caplog.text


def test_anomaly_errors_and_references_are_sanitized(monkeypatch,caplog):
    monkeypatch.setattr(anomaly_routes.anomaly_detection_service,'evaluate',Mock(side_effect=RuntimeError(CANARY)))
    with pytest.raises(HTTPException) as caught:
        anomaly_routes.get_anomaly_summary('service',15,30)
    assert CANARY not in str(caught.value.detail)+caplog.text
    first_failure = safe_failure()
    second_failure = safe_failure()
    assert first_failure != second_failure


def test_unhandled_api_error_is_sanitized(monkeypatch,caplog):
    import asyncio
    from fastapi import FastAPI
    from .safe_errors import install_safe_errors
    try:
        import httpx
    except ImportError:
        import httpx2 as httpx
    app=FastAPI()
    @app.get("/failure")
    async def fail():
        raise RuntimeError(CANARY)
    install_safe_errors(app)
    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://fixture.invalid") as client:
            return await client.get("/failure")
    response=asyncio.run(run())
    assert response.status_code==500
    assert CANARY not in response.text+caplog.text
    assert response.headers["x-correlation-id"] in response.text
    assert 'Traceback' not in caplog.text
