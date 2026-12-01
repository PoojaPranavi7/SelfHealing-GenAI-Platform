import asyncio
import logging
import threading
import time
from collections.abc import Callable, Coroutine
from contextvars import ContextVar
from typing import Any, TypeVar, cast

import redis.asyncio
import redis.exceptions
from limits import RateLimitItem, WindowStats, parse
from limits.aio.storage import RedisStorage
from limits.aio.strategies import FixedWindowRateLimiter as AsyncFixedWindowRateLimiter
from limits.storage import Storage
from limits.strategies import FixedWindowRateLimiter
from prometheus_client import Counter
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.extension import StrOrCallableStr
from slowapi.wrappers import Limit
from starlette.requests import Request

from application.config import Settings, get_settings

logger = logging.getLogger(__name__)

# One caller identity per request task. Set before SlowAPI reads the limit string.
_caller_key: ContextVar[str] = ContextVar(
    "genai_rate_limit_caller", default="ip:unknown"
)

THROTTLE_KEY_PREFIX = "throttle:"
THROTTLE_TTL_SECONDS = 15 * 60

RATE_LIMITER_FAILED_OPEN = Counter(
    "genai_rate_limiter_failed_open_total",
    "Requests allowed because the rate limiter could not reach Redis.",
)

_REDIS_UNAVAILABLE = (
    redis.exceptions.ConnectionError,
    redis.exceptions.TimeoutError,
    redis.exceptions.BusyLoadingError,
    TimeoutError,
    ConnectionError,
    OSError,
)

T = TypeVar("T")


def caller_key(request: Request) -> str:
    """Rate-limit by API key when the caller sent one, otherwise by client IP."""

    api_key = request.headers.get("x-api-key")
    if api_key:
        key = f"key:{api_key}"
    else:
        client = request.client
        host = client.host if client is not None else "unknown"
        key = f"ip:{host}"
    _caller_key.set(key)
    return key


def limit_for_caller() -> str:
    """Return the per-minute budget for the caller bound on this request."""

    settings = get_settings()
    if _caller_key.get().startswith("key:"):
        return f"{settings.rate_limit_per_key_per_minute}/minute"
    return f"{settings.rate_limit_per_ip_per_minute}/minute"


def throttle_redis_key(api_key: str) -> str:
    """Redis key written by the throttle workflow for one API key."""

    return f"{THROTTLE_KEY_PREFIX}{api_key}"


def record_fail_open(exc: BaseException) -> None:
    """Count and log a rate-limiter fail-open. The reason is the Redis error."""

    reason = f"{type(exc).__name__}: {exc}"
    RATE_LIMITER_FAILED_OPEN.inc()
    logger.warning({"event": "rate_limiter_failed_open", "reason": reason})


class _FailOpenFixedWindow(FixedWindowRateLimiter):
    """SlowAPI's fixed-window strategy, backed by an asyncio Redis client.

    SlowAPI invokes the strategy synchronously. Commands run on the loop that
    owns the ``redis.asyncio`` client. A connection failure allows the request.
    """

    def __init__(
        self,
        async_strategy: AsyncFixedWindowRateLimiter,
        loop: asyncio.AbstractEventLoop,
        storage: Storage,
    ) -> None:
        super().__init__(storage)
        self._async_strategy = async_strategy
        self._loop = loop

    def hit(self, item: RateLimitItem, *identifiers: str, cost: int = 1) -> bool:
        try:
            return self._run(self._async_strategy.hit(item, *identifiers, cost=cost))
        except _REDIS_UNAVAILABLE as exc:
            record_fail_open(exc)
            return True

    def get_window_stats(self, item: RateLimitItem, *identifiers: str) -> WindowStats:
        try:
            return self._run(self._async_strategy.get_window_stats(item, *identifiers))
        except _REDIS_UNAVAILABLE as exc:
            record_fail_open(exc)
            return WindowStats(time.time(), 0)

    def _run(self, coro: Coroutine[Any, Any, T]) -> T:
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(timeout=2.0)


class CallerRateLimiter(Limiter):
    """SlowAPI limiter that selects the budget from the caller before checking."""

    def __init__(
        self,
        async_strategy: AsyncFixedWindowRateLimiter,
        loop: asyncio.AbstractEventLoop,
        redis: redis.asyncio.Redis,
    ) -> None:
        limits: list[StrOrCallableStr] = [limit_for_caller]
        super().__init__(
            key_func=caller_key,
            application_limits=limits,
            headers_enabled=True,
            strategy="fixed-window",
            storage_uri="memory://",
        )
        storage = self._storage
        if not isinstance(storage, Storage):
            raise TypeError("fixed-window storage must be synchronous")
        self._limiter = _FailOpenFixedWindow(async_strategy, loop, storage)
        self._loop = loop
        self._redis = redis

    async def _exists(self, api_key: str) -> int:
        return int(await self._redis.exists(throttle_redis_key(api_key)))

    def _throttled(self, api_key: str) -> bool:
        try:
            found = asyncio.run_coroutine_threadsafe(
                self._exists(api_key),
                self._loop,
            ).result(timeout=2.0)
        except _REDIS_UNAVAILABLE as exc:
            record_fail_open(exc)
            return False
        return found > 0

    def _check_request_limit(
        self,
        request: Request,
        endpoint_func: Callable[..., Any] | None,
        in_middleware: bool = True,
    ) -> None:
        api_key = request.headers.get("x-api-key")
        if api_key and self._throttled(api_key):
            logger.warning({"event": "api_key_throttled"})
            item = parse("1/15minutes")
            request.state.view_rate_limit = (item, [throttle_redis_key(api_key)])
            raise RateLimitExceeded(
                Limit(
                    limit=item,
                    key_func=lambda: "throttle",
                    scope=None,
                    per_method=False,
                    methods=None,
                    error_message="throttled",
                    exempt_when=None,
                    cost=1,
                    override_defaults=False,
                )
            )
        caller_key(request)
        super()._check_request_limit(request, endpoint_func, in_middleware)


async def open_redis(url: str) -> redis.asyncio.Redis:
    """Open a ``redis.asyncio`` client. The connection itself waits for a command."""

    return redis.asyncio.Redis.from_url(
        url,
        socket_connect_timeout=0.2,
        socket_timeout=0.2,
        retry=Retry(NoBackoff(), 0),
    )


def _async_redis_uri(url: str) -> str:
    if url.startswith("async+"):
        return url
    return f"async+{url}"


async def _async_fixed_window(
    url: str,
) -> tuple[redis.asyncio.Redis, AsyncFixedWindowRateLimiter]:
    client = await open_redis(url)
    storage = RedisStorage(
        _async_redis_uri(url),
        implementation="redispy",
        connection_pool=cast(Any, client.connection_pool),
    )
    return client, AsyncFixedWindowRateLimiter(storage)


def build_limiter(settings: Settings) -> CallerRateLimiter:
    """Build a per-caller limiter stored in Redis."""

    loop = asyncio.new_event_loop()
    threading.Thread(
        target=loop.run_forever,
        name="genai-rate-limiter",
        daemon=True,
    ).start()
    redis, async_strategy = asyncio.run_coroutine_threadsafe(
        _async_fixed_window(settings.redis_url),
        loop,
    ).result(timeout=5)
    return CallerRateLimiter(async_strategy, loop, redis)
