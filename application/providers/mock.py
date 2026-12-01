import asyncio
import time
from typing import Literal

from application.providers.base import (
    BaseProvider,
    ProviderError,
    ProviderRateLimitError,
)
from application.providers.types import (
    GenerationRequest,
    GenerationResponse,
    ProviderHealth,
)

FailureMode = Literal["healthy", "always_fail", "slow", "rate_limit"]

_FAILURE_MODES = frozenset({"healthy", "always_fail", "slow", "rate_limit"})


class MockProvider(BaseProvider):
    """In-process provider that returns a fixed response or injects a failure."""

    name = "mock"

    def __init__(
        self,
        failure_mode: FailureMode = "healthy",
        slow_seconds: float = 5.0,
    ) -> None:
        if failure_mode not in _FAILURE_MODES:
            raise ValueError(f"unknown failure mode: {failure_mode}")
        self.failure_mode: FailureMode = failure_mode
        self.slow_seconds = slow_seconds

    async def _generate(self, request: GenerationRequest) -> GenerationResponse:
        """Return a deterministic completion, or raise for the active failure mode."""

        started = time.perf_counter()
        await self._apply_failure_mode()
        return _completion(request, _elapsed_ms(started), self.name)

    async def health(self) -> ProviderHealth:
        """Report health for the active failure mode without raising."""

        started = time.perf_counter()
        if self.failure_mode == "slow":
            await asyncio.sleep(self.slow_seconds)
        elapsed_ms = _elapsed_ms(started)
        if self.failure_mode in {"healthy", "slow"}:
            return ProviderHealth(healthy=True, latency_ms=elapsed_ms, detail=None)
        if self.failure_mode == "always_fail":
            return ProviderHealth(
                healthy=False,
                latency_ms=elapsed_ms,
                detail="mock failure",
            )
        return ProviderHealth(healthy=False, latency_ms=elapsed_ms, detail="rate limit")

    async def _apply_failure_mode(self) -> None:
        if self.failure_mode == "always_fail":
            raise ProviderError("mock failure")
        if self.failure_mode == "rate_limit":
            raise ProviderRateLimitError("mock rate limit")
        if self.failure_mode == "slow":
            await asyncio.sleep(self.slow_seconds)


def _completion(
    request: GenerationRequest,
    latency_ms: float,
    provider_name: str,
) -> GenerationResponse:
    text = f"mock:{request.prompt}"
    return GenerationResponse(
        text=text,
        input_tokens=len(request.prompt),
        output_tokens=len(text),
        provider=provider_name,
        model=request.model,
        latency_ms=latency_ms,
        finish_reason="stop",
    )


def _elapsed_ms(started: float) -> float:
    return (time.perf_counter() - started) * 1000
