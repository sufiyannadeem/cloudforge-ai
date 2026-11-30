from unittest.mock import Mock
from types import SimpleNamespace
import re
import pytest
from fastapi import HTTPException
from . import finops_optimization_routes as routes

CANARY='postgresql://secret-user:canary-password@private-db/internal?token=canary-token'

@pytest.mark.parametrize('operation,status',[('kubernetes',502),('aws',400),('all',502)])
def test_optimization_errors_have_safe_correlated_details(monkeypatch,caplog,operation,status):
    service=SimpleNamespace(**{'analyze_'+operation:Mock(side_effect=RuntimeError(CANARY))})
    monkeypatch.setattr(routes,'service',service)
    with pytest.raises(HTTPException) as caught:
        if operation=='kubernetes':routes.analyze_kubernetes_optimization()
        elif operation=='aws':routes.analyze_aws_optimization(None)
        else:routes.analyze_all_optimization(None)
    exc=caught.value
    assert exc.status_code==status
    assert re.fullmatch('[a-f0-9]{32}',exc.headers['X-Correlation-ID'])
    assert CANARY not in str(exc.detail)+caplog.text
    assert exc.headers['X-Correlation-ID'] in caplog.text
    assert 'Traceback' not in caplog.text


def test_production_docs_disabled_but_probes_registered(monkeypatch):
    # Reevaluate app construction; do not start lifespan or touch external systems.
    import importlib
    from . import main
    monkeypatch.setenv('APP_ENV','production')
    try:
        app=importlib.reload(main).app
        paths={getattr(route, "path", None) for route in app.routes}
        assert not {'/docs','/redoc','/openapi.json'} & paths
        assert {'/health','/ready'} <= paths
    finally:
        monkeypatch.delenv('APP_ENV',raising=False)
        importlib.reload(main)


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
