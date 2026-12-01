import logging
import sqlite3
import uuid
from decimal import Decimal
from typing import cast

import redis.asyncio
import structlog
from pydantic import field_serializer

from application.config import Settings
from application.cost_calculator.pricing import CostCalculator, PricingTable
from application.model_router.router import ModelRouter
from application.observability.logging import current_request_id
from application.providers.base import BaseProvider
from application.providers.mock import FailureMode, MockProvider
from application.providers.types import GenerationRequest, GenerationResponse
from application.rate_limiting import limiter as rate_limiter
from application.resilience.circuit_breaker import make_breaker
from application.safety.injection import detect_injection
from application.token_tracking.counter import (
    SQLITE_USAGE_EVENTS_DDL,
    SqliteUsageEventWriter,
    TokenCounter,
)

logger = logging.getLogger(__name__)

_FAILURE_MODES = frozenset({"healthy", "always_fail", "slow", "rate_limit"})


class GatewayResponse(GenerationResponse):
    """One completed generation, with the request id and the cost estimate."""

    request_id: str
    cost_usd: Decimal

    @field_serializer("cost_usd", when_used="json")
    def serialize_cost_usd(self, cost_usd: Decimal) -> str:
        return format(cost_usd, "f")


class GatewayService:
    """Run injection classification, provider fallback, costing, and usage recording."""

    def __init__(
        self,
        router: ModelRouter,
        token_counter: TokenCounter,
        cost_calc: CostCalculator,
    ) -> None:
        self._router = router
        self._token_counter = token_counter
        self._cost_calc = cost_calc

    @property
    def router(self) -> ModelRouter:
        """Router whose providers and breakers the health poller shares."""

        return self._router

    async def handle(self, req: GenerationRequest, api_key: str) -> GatewayResponse:
        """Generate once, record the estimate, and return it. Injection is logged only."""

        request_id = req.request_id or current_request_id() or str(uuid.uuid4())
        req = req.model_copy(update={"request_id": request_id})
        tokens = structlog.contextvars.bind_contextvars(request_id=request_id)
        try:
            return await self._handle(req, api_key, request_id)
        finally:
            structlog.contextvars.reset_contextvars(**tokens)

    async def _handle(
        self,
        req: GenerationRequest,
        api_key: str,
        request_id: str,
    ) -> GatewayResponse:
        findings = detect_injection(req.prompt)
        if findings:
            logger.warning(
                {
                    "event": "injection_flagged",
                    "request_id": request_id,
                    "patterns": [finding.pattern for finding in findings],
                }
            )
        logger.debug("generation", extra={"prompt": req.prompt})
        generated = await self._router.generate(req)
        cost_usd = self._cost_calc.estimate(
            generated.provider,
            generated.model,
            generated.input_tokens,
            generated.output_tokens,
        )
        await self._token_counter.record(
            generated.provider,
            generated.model,
            api_key,
            generated.input_tokens,
            generated.output_tokens,
            cost_usd,
        )
        return GatewayResponse(
            **generated.model_dump(),
            request_id=request_id,
            cost_usd=cost_usd,
        )


def build_router(settings: Settings) -> ModelRouter:
    """Build the static mock-provider router described by settings."""

    providers = _mock_providers(settings.mock_provider_chain)
    breakers = {provider.name: make_breaker(provider.name) for provider in providers}
    return ModelRouter(providers, breakers)


def build_gateway(
    settings: Settings,
    redis: redis.asyncio.Redis,
    usage_connection: sqlite3.Connection,
) -> GatewayService:
    """Assemble the gateway from the pricing file, Redis, and the usage table."""

    usage_connection.executescript(SQLITE_USAGE_EVENTS_DDL)
    return GatewayService(
        build_router(settings),
        TokenCounter(redis, SqliteUsageEventWriter(usage_connection)),
        CostCalculator(PricingTable.load(settings.pricing_path)),
    )


async def open_gateway(
    settings: Settings,
) -> tuple[GatewayService, redis.asyncio.Redis, sqlite3.Connection]:
    """Open Redis and the usage database, then build the gateway."""

    redis = await rate_limiter.open_redis(settings.redis_url)
    connection = sqlite3.connect(":memory:")
    try:
        gateway = build_gateway(settings, redis, connection)
    except Exception:
        connection.close()
        await redis.aclose()
        raise
    return gateway, redis, connection


async def close_gateway_resources(
    redis: redis.asyncio.Redis,
    usage_connection: sqlite3.Connection,
) -> None:
    """Release the Redis client and usage connection opened for the gateway."""

    try:
        await redis.aclose()
    finally:
        usage_connection.close()


def _mock_providers(chain: str) -> list[BaseProvider]:
    providers: list[BaseProvider] = []
    seen: set[str] = set()
    for raw in chain.split(","):
        item = raw.strip()
        if not item:
            continue
        name, mode = _parse_provider(item)
        if name in seen:
            raise ValueError(f"duplicate provider name: {name}")
        seen.add(name)
        provider = MockProvider(failure_mode=mode)
        provider.name = name
        providers.append(provider)
    return providers


def _parse_provider(item: str) -> tuple[str, FailureMode]:
    if ":" in item:
        name, mode = item.split(":", 1)
        name = name.strip()
        mode = mode.strip()
    else:
        name = item
        mode = item
    if mode not in _FAILURE_MODES:
        raise ValueError(f"unknown failure mode: {mode}")
    if not name:
        raise ValueError(f"provider name is missing in {item}")
    return name, cast(FailureMode, mode)
