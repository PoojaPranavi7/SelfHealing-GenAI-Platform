from fastapi import FastAPI
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from starlette.requests import Request
from starlette.responses import Response

from application.api.health import healthz, readyz
from application.rate_limiting.limiter import CallerRateLimiter


def _handle_rate_limit_exceeded(request: Request, exc: Exception) -> Response:
    """Turn SlowAPI's rate-limit error into its 429 response."""

    if not isinstance(exc, RateLimitExceeded):
        raise exc
    return _rate_limit_exceeded_handler(request, exc)


def register_rate_limit_middleware(app: FastAPI) -> None:
    """Apply SlowAPI to every route except the process health probes."""

    limiter: CallerRateLimiter = app.state.limiter
    limiter.exempt(healthz)
    limiter.exempt(readyz)
    app.add_exception_handler(RateLimitExceeded, _handle_rate_limit_exceeded)
    app.add_middleware(SlowAPIMiddleware)
