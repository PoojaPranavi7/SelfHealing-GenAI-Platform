import time

import pytest

from application.providers.base import (
    ProviderError,
    ProviderRateLimitError,
    ProviderTimeoutError,
)
from application.providers.mock import MockProvider
from application.providers.types import GenerationRequest

_REQUEST = GenerationRequest(
    prompt="hello",
    model="mock-model",
    request_id="req-1",
)


def test_metadata_default_is_not_shared() -> None:
    first = GenerationRequest(prompt="a", model="m", request_id="1")
    second = GenerationRequest(prompt="b", model="m", request_id="2")

    first.metadata["tenant"] = "acme"

    assert second.metadata == {}


async def test_healthy_generate_is_deterministic_and_fast() -> None:
    provider = MockProvider()
    started = time.perf_counter()

    first = await provider.generate(_REQUEST)
    second = await provider.generate(_REQUEST)

    elapsed_ms = (time.perf_counter() - started) * 1000
    assert elapsed_ms < 5
    assert first.latency_ms < 5
    assert second.latency_ms < 5
    assert first.model_dump(exclude={"latency_ms"}) == second.model_dump(
        exclude={"latency_ms"}
    )
    assert first.text == "mock:hello"
    assert first.input_tokens == len(_REQUEST.prompt)
    assert first.output_tokens == len(first.text)
    assert first.provider == "mock"
    assert first.model == "mock-model"
    assert first.finish_reason == "stop"


async def test_healthy_health_is_fast() -> None:
    provider = MockProvider()

    health = await provider.health()

    assert health.healthy is True
    assert health.detail is None
    assert health.latency_ms is not None
    assert health.latency_ms < 5


async def test_always_fail_raises_provider_error() -> None:
    provider = MockProvider(failure_mode="always_fail")

    with pytest.raises(ProviderError, match="mock failure") as raised:
        await provider.generate(_REQUEST)

    assert type(raised.value) is ProviderError


async def test_always_fail_health_is_unhealthy() -> None:
    provider = MockProvider(failure_mode="always_fail")

    health = await provider.health()

    assert health.healthy is False
    assert health.detail == "mock failure"


async def test_slow_generate_waits_then_returns() -> None:
    provider = MockProvider(failure_mode="slow", slow_seconds=0.05)
    started = time.perf_counter()

    response = await provider.generate(_REQUEST)

    elapsed = time.perf_counter() - started
    assert elapsed >= 0.05
    assert response.text == "mock:hello"
    assert response.latency_ms >= 50
    assert response.finish_reason == "stop"


async def test_slow_health_waits_then_reports_healthy() -> None:
    provider = MockProvider(failure_mode="slow", slow_seconds=0.05)
    started = time.perf_counter()

    health = await provider.health()

    assert time.perf_counter() - started >= 0.05
    assert health.healthy is True
    assert health.detail is None
    assert health.latency_ms is not None
    assert health.latency_ms >= 50


async def test_rate_limit_raises() -> None:
    provider = MockProvider(failure_mode="rate_limit")

    with pytest.raises(ProviderRateLimitError, match="mock rate limit"):
        await provider.generate(_REQUEST)


async def test_rate_limit_health_is_unhealthy() -> None:
    provider = MockProvider(failure_mode="rate_limit")

    health = await provider.health()

    assert health.healthy is False
    assert health.detail == "rate limit"


def test_timeout_error_is_a_provider_error() -> None:
    assert issubclass(ProviderTimeoutError, ProviderError)


def test_unknown_failure_mode_is_rejected() -> None:
    with pytest.raises(ValueError, match="unknown failure mode"):
        MockProvider(failure_mode="boom")  # type: ignore[arg-type]
