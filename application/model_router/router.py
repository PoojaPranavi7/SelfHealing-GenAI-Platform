from collections.abc import Awaitable, Callable
from typing import TypedDict, TypeVar

import pybreaker

from application.config import get_settings
from application.observability.metrics import gateway_boundary
from application.observability.tracing import observe_generation, router_status
from application.providers.base import BaseProvider
from application.providers.types import GenerationRequest, GenerationResponse
from application.resilience.retries import with_retries
from application.resilience.timeouts import run_with_timeout


class ProviderAttempt(TypedDict):
    """One failed provider call recorded before the router tries the next."""

    provider: str
    exc_type: str
    msg: str


class AllProvidersFailedError(Exception):
    """Every provider in the static order failed."""

    def __init__(self, attempts: list[ProviderAttempt]) -> None:
        self.attempts = attempts
        names = ", ".join(attempt["provider"] for attempt in attempts) or "none"
        super().__init__(f"all providers failed: {names}")


class ModelRouter:
    """Try providers in the given order. Open breakers are skipped."""

    def __init__(
        self,
        providers: list[BaseProvider],
        breakers: dict[str, pybreaker.CircuitBreaker],
    ) -> None:
        self._providers = list(providers)
        self._breakers = breakers

    @property
    def providers(self) -> list[BaseProvider]:
        """Providers in the static order used for fallback."""

        return list(self._providers)

    @property
    def breakers(self) -> dict[str, pybreaker.CircuitBreaker]:
        """Live breaker for each provider name. The health poller shares these."""

        return self._breakers

    async def generate(self, request: GenerationRequest) -> GenerationResponse:
        """Return the first successful generation in static provider order."""

        return await observe_generation(
            span_name="ModelRouter.generate",
            request=request,
            provider="",
            boundary=gateway_boundary(),
            call=lambda: self._generate(request),
            status_for=router_status,
        )

    async def _generate(self, request: GenerationRequest) -> GenerationResponse:
        attempts: list[ProviderAttempt] = []
        timeout_s = get_settings().request_timeout_s
        for provider in self._providers:
            breaker = self._breakers[provider.name]
            if breaker.current_state == pybreaker.STATE_OPEN:
                continue
            try:
                return await _call_provider(provider, breaker, request, timeout_s)
            except Exception as exc:  # noqa: BLE001
                attempts.append(
                    {
                        "provider": provider.name,
                        "exc_type": type(exc).__name__,
                        "msg": str(exc),
                    }
                )
        raise AllProvidersFailedError(attempts)


async def _call_provider(
    provider: BaseProvider,
    breaker: pybreaker.CircuitBreaker,
    request: GenerationRequest,
    timeout_s: float,
) -> GenerationResponse:
    async def attempt() -> GenerationResponse:
        return await run_with_timeout(provider.generate(request), timeout_s)

    retried = with_retries(attempt)
    return await _run_under_breaker(breaker, retried)


T = TypeVar("T")


async def _run_under_breaker(
    breaker: pybreaker.CircuitBreaker,
    fn: Callable[[], Awaitable[T]],
) -> T:
    # pybreaker 1.4 call_async is Tornado-only. Run the coroutine, then report
    # the outcome through CircuitBreaker.call so the failure counter still moves.
    try:
        result = await fn()
    except Exception as exc:
        _record_failure(breaker, exc)
        raise
    _record_success(breaker)
    return result


def _record_success(breaker: pybreaker.CircuitBreaker) -> None:
    breaker.call(lambda: None)


def _record_failure(breaker: pybreaker.CircuitBreaker, exc: Exception) -> None:
    def fail() -> None:
        raise exc

    breaker.call(fail)
