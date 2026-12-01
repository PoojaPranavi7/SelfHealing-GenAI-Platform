from collections.abc import AsyncIterator, Callable

import fakeredis.aioredis
import pytest
import redis.asyncio
from httpx import ASGITransport, AsyncClient
from prometheus_client import REGISTRY

from application.api.app import create_app
from application.config import get_settings


def _bind_redis(
    monkeypatch: pytest.MonkeyPatch,
    opener: Callable[[str], object],
    *,
    per_ip: int,
    per_key: int,
) -> None:
    monkeypatch.setenv("GENAI_REDIS_URL", "redis://localhost:6379/0")
    monkeypatch.setenv("GENAI_RATE_LIMIT_PER_IP_PER_MINUTE", str(per_ip))
    monkeypatch.setenv("GENAI_RATE_LIMIT_PER_KEY_PER_MINUTE", str(per_key))
    get_settings.cache_clear()
    monkeypatch.setattr(
        "application.rate_limiting.limiter.open_redis",
        opener,
    )


@pytest.fixture
async def client(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncClient]:
    async def _fake(url: str) -> redis.asyncio.Redis:
        return fakeredis.aioredis.FakeRedis()

    _bind_redis(monkeypatch, _fake, per_ip=1, per_key=2)
    app = create_app()

    @app.get("/ping")
    async def ping() -> dict[str, bool]:
        return {"ok": True}

    transport = ASGITransport(app)
    async with AsyncClient(transport=transport, base_url="http://test") as async_client:
        yield async_client
    get_settings.cache_clear()


async def test_under_limit_is_allowed(client: AsyncClient) -> None:
    without_key = await client.get("/ping")
    with_key = await client.get("/ping", headers={"X-API-Key": "alpha"})

    assert without_key.status_code == 200
    assert without_key.json() == {"ok": True}
    assert with_key.status_code == 200


async def test_over_limit_returns_retry_after(client: AsyncClient) -> None:
    first = await client.get("/ping")
    blocked = await client.get("/ping")
    other_caller = await client.get("/ping", headers={"X-API-Key": "alpha"})

    assert first.status_code == 200
    assert blocked.status_code == 429
    retry_after = int(blocked.headers["Retry-After"])
    assert retry_after >= 0
    assert other_caller.status_code == 200


async def test_throttle_key_returns_429(monkeypatch: pytest.MonkeyPatch) -> None:
    shared = fakeredis.aioredis.FakeRedis()

    async def _fake(url: str) -> redis.asyncio.Redis:
        return shared

    _bind_redis(monkeypatch, _fake, per_ip=10, per_key=10)
    await shared.set("throttle:alpha", "1", ex=900)
    app = create_app()

    @app.get("/ping")
    async def ping() -> dict[str, bool]:
        return {"ok": True}

    transport = ASGITransport(app)
    async with AsyncClient(transport=transport, base_url="http://test") as async_client:
        throttled = await async_client.get("/ping", headers={"X-API-Key": "alpha"})
        other = await async_client.get("/ping", headers={"X-API-Key": "beta"})
        anonymous = await async_client.get("/ping")

    assert throttled.status_code == 429
    assert other.status_code == 200
    assert anonymous.status_code == 200
    get_settings.cache_clear()


async def test_redis_down_fails_open(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def _down(url: str) -> redis.asyncio.Redis:
        return fakeredis.aioredis.FakeRedis(connected=False)

    _bind_redis(monkeypatch, _down, per_ip=1, per_key=1)
    app = create_app()

    @app.get("/ping")
    async def ping() -> dict[str, bool]:
        return {"ok": True}

    before = REGISTRY.get_sample_value("genai_rate_limiter_failed_open_total") or 0.0
    transport = ASGITransport(app)
    with caplog.at_level("WARNING", logger="application.rate_limiting.limiter"):
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as async_client:
            response = await async_client.get("/ping")
    after = REGISTRY.get_sample_value("genai_rate_limiter_failed_open_total") or 0.0

    assert response.status_code == 200
    assert response.json() == {"ok": True}
    failed_open = [
        record
        for record in caplog.records
        if isinstance(record.msg, dict)
        and record.msg.get("event") == "rate_limiter_failed_open"
    ]
    assert failed_open
    assert failed_open[0].levelname == "WARNING"
    assert failed_open[0].msg["reason"]
    assert after > before
    get_settings.cache_clear()
