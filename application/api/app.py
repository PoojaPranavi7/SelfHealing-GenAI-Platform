from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from application.api.generate import register_generate_api
from application.api.health import liveness_router, readiness_router
from application.api.middleware import register_rate_limit_middleware
from application.config import get_settings
from application.gateway.service import close_gateway_resources, open_gateway
from application.health_checks.scheduler import HealthScheduler
from application.observability.logging import (
    RequestIdMiddleware,
    configure_logging,
)
from application.observability.tracing import init_telemetry, shutdown_telemetry
from application.rate_limiting.limiter import build_limiter


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Construct the gateway from settings and poll provider health until shutdown."""

    init_telemetry(app, app.state.settings)
    try:
        gateway, redis, usage = await open_gateway(app.state.settings)
        app.state.gateway = gateway
        scheduler = HealthScheduler(gateway.router.providers, gateway.router.breakers)
        app.state.health_scheduler = scheduler
        await scheduler.start()
        try:
            yield
        finally:
            await scheduler.stop()
            await close_gateway_resources(redis, usage)
    finally:
        shutdown_telemetry()


def create_app() -> FastAPI:
    """Build the API with health, rate limits, and single-shot generation."""

    configure_logging()
    app = FastAPI(lifespan=_lifespan)
    settings = get_settings()
    app.state.settings = settings
    app.state.limiter = build_limiter(settings)
    register_rate_limit_middleware(app)
    app.add_middleware(RequestIdMiddleware)
    app.include_router(liveness_router)
    app.include_router(readiness_router)
    register_generate_api(app)
    return app
