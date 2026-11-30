"""Public failures contain only stable text and a server-generated reference."""
import logging
from uuid import uuid4
from fastapi import HTTPException

logger = logging.getLogger("cloudforge.safe_errors")

def safe_failure() -> str:
    reference = uuid4().hex
    # Never log exception messages, traceback, request bodies or arbitrary identifiers.
    logger.warning("Operation failed reference=%s", reference)
    return f"Operation failed (reference: {reference})"

def safe_exception(status_code: int) -> HTTPException:
    detail = safe_failure()
    reference = detail.removesuffix(")").rsplit(" ", 1)[-1]
    return HTTPException(status_code=status_code, detail=detail,
                         headers={"X-Correlation-ID": reference})


class _SafeErrors:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started = False

        async def track(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, track)
        except Exception:
            if started:
                # The transport must abort a partial response without exposing its cause.
                raise RuntimeError(safe_failure()) from None
            from fastapi.responses import JSONResponse
            error = safe_exception(500)
            await JSONResponse({"detail": error.detail}, status_code=500, headers=error.headers)(scope, receive, send)


def install_safe_errors(app) -> None:
    from fastapi.exceptions import RequestValidationError
    from fastapi.responses import JSONResponse

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request, _error):
        # Validation errors can embed raw request values, field names and messages.
        return JSONResponse({"detail": "Invalid request"}, status_code=422)

    app.add_middleware(_SafeErrors)
