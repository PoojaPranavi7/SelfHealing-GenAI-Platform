import logging
import time

import pytest

from application.providers.base import (
    ProviderError,
    ProviderRateLimitError,
    ProviderTimeoutError,
)
from application.providers.mock import MockProvider
from application.providers.types import GenerationRequest
from application.resilience.retries import with_retries
from application.resilience.timeouts import run_with_timeout

_PROMPT = "secret-prompt"
_REQUEST = GenerationRequest(prompt=_PROMPT, model="mock-model", request_id="req-1")


async def test_always_fail_stops_after_max_attempts(
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider = MockProvider(failure_mode="always_fail")
    calls = 0

    async def generate() -> None:
        nonlocal calls
        calls += 1
        await provider.generate(_REQUEST)

    retried = with_retries(
        generate,
        max_attempts=3,
        initial_backoff_s=0.01,
        max_backoff_s=0.05,
    )
    started = time.perf_counter()
    with (
        caplog.at_level(logging.WARNING, logger="application.resilience.retries"),
        pytest.raises(ProviderError, match="mock failure") as raised,
    ):
        await retried()
    elapsed = time.perf_counter() - started

    assert type(raised.value) is ProviderError
    assert calls == 3
    assert elapsed < (3 - 1) * 0.05 + 0.5
    retry_logs = [
        record for record in caplog.records if record.message.startswith("retry")
    ]
    assert [record.attempt for record in retry_logs] == [1, 2]
    assert {record.exception_class for record in retry_logs} == {"ProviderError"}
    assert "mock failure" not in caplog.text
    assert _PROMPT not in caplog.text


async def test_rate_limit_is_not_retried() -> None:
    provider = MockProvider(failure_mode="rate_limit")
    calls = 0

    async def generate() -> None:
        nonlocal calls
        calls += 1
        await provider.generate(_REQUEST)

    retried = with_retries(
        generate,
        max_attempts=3,
        initial_backoff_s=0.2,
        max_backoff_s=2.0,
    )
    started = time.perf_counter()
    with pytest.raises(ProviderRateLimitError, match="mock rate limit"):
        await retried()
    elapsed = time.perf_counter() - started

    assert calls == 1
    assert elapsed < 0.2


async def test_slow_calls_time_out_within_a_bounded_total() -> None:
    provider = MockProvider(failure_mode="slow", slow_seconds=5.0)
    calls = 0
    timeout_s = 0.05
    max_attempts = 3
    max_backoff_s = 0.05

    async def generate() -> None:
        nonlocal calls
        calls += 1
        await run_with_timeout(provider.generate(_REQUEST), timeout_s)

    retried = with_retries(
        generate,
        max_attempts=max_attempts,
        initial_backoff_s=0.01,
        max_backoff_s=max_backoff_s,
    )
    started = time.perf_counter()
    with pytest.raises(ProviderTimeoutError, match="timeout"):
        await retried()
    elapsed = time.perf_counter() - started

    assert calls == max_attempts
    assert elapsed < max_attempts * timeout_s + (max_attempts - 1) * max_backoff_s + 0.5
    assert elapsed < 1.0
