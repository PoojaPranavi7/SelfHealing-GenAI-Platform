import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import fakeredis.aioredis
import pybreaker
import pytest
import redis.asyncio
from httpx import ASGITransport, AsyncClient

from application.api.app import create_app
from application.config import get_settings
from application.health_checks.scheduler import HealthScheduler
from application.providers.mock import MockProvider
from application.providers.types import GenerationRequest, GenerationResponse
from application.resilience.circuit_breaker import make_breaker


class _CountingProvider(MockProvider):
    def __init__(self) -> None:
        super().__init__(failure_mode="always_fail")
        self.name = "primary"
        self.generate_calls = 0

    async def generate(self, request: GenerationRequest) -> GenerationResponse:
        self.generate_calls += 1
        return await super().generate(request)


class _Hold:
    """Park the poller until the test releases it. The wait itself does not sleep."""

    def __init__(self) -> None:
        self._resume = asyncio.Event()

    async def __call__(self, _interval: float) -> None:
        await self._resume.wait()
        self._resume.clear()

    def release(self) -> None:
        self._resume.set()


class _Clock:
    def __init__(self) -> None:
        self._now = datetime(2026, 1, 1, tzinfo=UTC)

    def __call__(self) -> datetime:
        self._now += timedelta(seconds=5)
        return self._now


def _scheduler(
    provider: _CountingProvider,
    breaker: pybreaker.CircuitBreaker,
    hold: _Hold,
    clock: _Clock,
    *,
    recovery_threshold: int = 3,
) -> HealthScheduler:
    return HealthScheduler(
        [provider],
        {provider.name: breaker},
        interval_s=5.0,
        recovery_threshold=recovery_threshold,
        clock=clock,
        sleep=hold,
    )


async def _until_parked() -> None:
    await asyncio.sleep(0)


async def test_unhealthy_provider_does_not_probe_an_open_breaker() -> None:
    provider = _CountingProvider()
    breaker = make_breaker("primary", reset_timeout_s=0)
    breaker.open()
    scheduler = _scheduler(provider, breaker, _Hold(), _Clock())

    await scheduler.start()
    await _until_parked()

    status = scheduler.statuses["primary"]
    assert status.healthy is False
    assert status.consecutive_healthy == 0
    assert status.last_checked == datetime(2026, 1, 1, 0, 0, 5, tzinfo=UTC)
    assert provider.generate_calls == 0
    assert breaker.current_state == pybreaker.STATE_OPEN
    await scheduler.stop()


async def test_healthy_streak_probes_through_the_breaker() -> None:
    provider = _CountingProvider()
    provider.failure_mode = "healthy"
    breaker = make_breaker("primary", reset_timeout_s=0)
    seen: list[str] = []

    class _States(pybreaker.CircuitBreakerListener):
        def state_change(
            self,
            cb: pybreaker.CircuitBreaker,
            old_state: pybreaker.CircuitBreakerState | None,
            new_state: pybreaker.CircuitBreakerState,
        ) -> None:
            seen.append(new_state.name)

    breaker.add_listener(_States())
    breaker.open()
    hold = _Hold()
    clock = _Clock()
    scheduler = _scheduler(provider, breaker, hold, clock)

    await scheduler.start()
    await _until_parked()
    assert scheduler.statuses["primary"].consecutive_healthy == 1
    assert provider.generate_calls == 0
    assert breaker.current_state == pybreaker.STATE_OPEN

    hold.release()
    await _until_parked()
    assert scheduler.statuses["primary"].consecutive_healthy == 2
    assert provider.generate_calls == 0

    hold.release()
    await _until_parked()
    status = scheduler.statuses["primary"]
    assert status.consecutive_healthy == 3
    assert status.healthy is True
    assert status.last_checked == clock._now
    assert provider.generate_calls == 1
    assert breaker.current_state == pybreaker.STATE_CLOSED
    assert seen == ["open", "half-open", "closed"]

    hold.release()
    await _until_parked()
    assert provider.generate_calls == 1
    assert scheduler.statuses["primary"].consecutive_healthy == 4
    await scheduler.stop()


async def test_toggle_to_unhealthy_resets_the_streak() -> None:
    provider = _CountingProvider()
    provider.failure_mode = "healthy"
    breaker = make_breaker("primary", reset_timeout_s=0)
    breaker.open()
    hold = _Hold()
    scheduler = _scheduler(provider, breaker, hold, _Clock())

    await scheduler.start()
    await _until_parked()
    hold.release()
    await _until_parked()
    assert scheduler.statuses["primary"].consecutive_healthy == 2

    provider.failure_mode = "always_fail"
    hold.release()
    await _until_parked()
    status = scheduler.statuses["primary"]
    assert status.healthy is False
    assert status.consecutive_healthy == 0
    assert provider.generate_calls == 0
    assert breaker.current_state == pybreaker.STATE_OPEN

    provider.failure_mode = "healthy"
    hold.release()
    await _until_parked()
    assert scheduler.statuses["primary"].consecutive_healthy == 1
    assert provider.generate_calls == 0
    await scheduler.stop()


async def test_open_breaker_rejects_the_probe_until_its_timeout() -> None:
    provider = _CountingProvider()
    provider.failure_mode = "healthy"
    breaker = make_breaker("primary", reset_timeout_s=3600)
    breaker.open()
    hold = _Hold()
    scheduler = _scheduler(provider, breaker, hold, _Clock(), recovery_threshold=1)

    await scheduler.start()
    await _until_parked()

    assert scheduler.statuses["primary"].consecutive_healthy == 1
    assert provider.generate_calls == 0
    assert breaker.current_state == pybreaker.STATE_OPEN
    await scheduler.stop()


async def test_stop_prevents_another_poll() -> None:
    provider = _CountingProvider()
    provider.failure_mode = "healthy"
    breaker = make_breaker("primary", reset_timeout_s=0)
    hold = _Hold()
    scheduler = _scheduler(provider, breaker, hold, _Clock())

    await scheduler.start()
    await _until_parked()
    checked = scheduler.statuses["primary"].last_checked
    await scheduler.stop()

    hold.release()
    await _until_parked()
    assert scheduler.statuses["primary"].last_checked == checked
    assert provider.generate_calls == 0


@pytest.fixture
def _clear_settings(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


async def test_lifespan_starts_and_stops_the_poller(
    monkeypatch: pytest.MonkeyPatch,
    _clear_settings: None,
) -> None:
    async def _fake(url: str) -> redis.asyncio.Redis:
        return fakeredis.aioredis.FakeRedis()

    monkeypatch.setattr("application.rate_limiting.limiter.open_redis", _fake)
    app = create_app()
    async with app.router.lifespan_context(app):
        scheduler = app.state.health_scheduler
        assert isinstance(scheduler, HealthScheduler)
        for _ in range(3):
            if "mock" in scheduler.statuses:
                break
            await asyncio.sleep(0)
        assert scheduler.statuses["mock"].healthy is True
        transport = ASGITransport(app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/healthz")
        assert response.status_code == 200

    assert scheduler._task is None
