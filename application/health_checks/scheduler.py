import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import pybreaker

from application.providers.base import BaseProvider
from application.providers.types import GenerationRequest

logger = logging.getLogger(__name__)

_PROBE_REQUEST = GenerationRequest(
    prompt="health-probe",
    model="health-probe",
    max_tokens=1,
    temperature=0.0,
)


@dataclass(frozen=True)
class ProviderStatus:
    """Latest health sample for one provider."""

    name: str
    healthy: bool
    last_checked: datetime
    consecutive_healthy: int


class HealthScheduler:
    """Poll provider health and let an open breaker probe itself after a healthy streak."""

    def __init__(
        self,
        providers: list[BaseProvider],
        breakers: dict[str, pybreaker.CircuitBreaker],
        interval_s: float = 5.0,
        recovery_threshold: int = 3,
        *,
        clock: Callable[[], datetime] | None = None,
        sleep: Callable[[float], Awaitable[None]] | None = None,
    ) -> None:
        self._providers = list(providers)
        self._breakers = breakers
        self._interval_s = interval_s
        self._recovery_threshold = recovery_threshold
        self._clock = clock or (lambda: datetime.now(UTC))
        self._sleep = sleep or asyncio.sleep
        self._task: asyncio.Task[None] | None = None
        self._stopped = False
        self.statuses: dict[str, ProviderStatus] = {}

    async def start(self) -> None:
        """Start the background poll. The first sample runs on the next loop turn."""

        if self._task is not None and not self._task.done():
            return
        self._stopped = False
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        """Stop the background poll and wait until it has exited."""

        self._stopped = True
        task = self._task
        if task is None:
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        self._task = None

    async def _loop(self) -> None:
        while not self._stopped:
            await self._poll()
            if self._stopped:
                return
            await self._sleep(self._interval_s)

    async def _poll(self) -> None:
        for provider in self._providers:
            if self._stopped:
                return
            status = await self._sample(provider)
            breaker = self._breakers.get(provider.name)
            if breaker is None:
                continue
            if (
                status.consecutive_healthy >= self._recovery_threshold
                and breaker.current_state == pybreaker.STATE_OPEN
            ):
                await self._probe(provider, breaker)

    async def _sample(self, provider: BaseProvider) -> ProviderStatus:
        previous = self.statuses.get(provider.name)
        try:
            report = await provider.health_check()
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                {
                    "event": "health_check_failed",
                    "provider": provider.name,
                    "exc_type": type(exc).__name__,
                }
            )
            healthy = False
        else:
            healthy = report.healthy
        consecutive = (
            (previous.consecutive_healthy if previous is not None else 0) + 1
            if healthy
            else 0
        )
        status = ProviderStatus(
            name=provider.name,
            healthy=healthy,
            last_checked=self._clock(),
            consecutive_healthy=consecutive,
        )
        self.statuses[provider.name] = status
        return status

    async def _probe(
        self,
        provider: BaseProvider,
        breaker: pybreaker.CircuitBreaker,
    ) -> None:
        """One generate call inside the breaker. pybreaker opens, half-opens, or closes."""

        try:
            with breaker.calling():
                await provider.generate(_PROBE_REQUEST)
        except pybreaker.CircuitBreakerError:
            outcome = "rejected"
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                {
                    "event": "breaker_probe_failed",
                    "provider": provider.name,
                    "exc_type": type(exc).__name__,
                }
            )
            outcome = "error"
        else:
            outcome = "closed"
        logger.warning(
            {
                "event": "breaker_probe",
                "provider": provider.name,
                "outcome": outcome,
                "state": breaker.current_state,
            }
        )
