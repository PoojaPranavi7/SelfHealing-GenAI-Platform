from collections.abc import Iterator
from typing import Literal

import pytest

from application.config import get_settings
from application.model_router.router import AllProvidersFailedError, ModelRouter
from application.providers.mock import MockProvider
from application.providers.types import GenerationRequest, GenerationResponse
from application.resilience.circuit_breaker import make_breaker

FailureMode = Literal["healthy", "always_fail", "slow", "rate_limit"]

_REQUEST = GenerationRequest(prompt="hello", model="mock-model", request_id="req-1")


class _NamedProvider(MockProvider):
    def __init__(
        self,
        name: str,
        order: list[str],
        *,
        failure_mode: FailureMode = "healthy",
        slow_seconds: float = 5.0,
    ) -> None:
        super().__init__(failure_mode=failure_mode, slow_seconds=slow_seconds)
        self.name = name
        self.calls = 0
        self._order = order

    async def generate(self, request: GenerationRequest) -> GenerationResponse:
        self.calls += 1
        self._order.append(self.name)
        return await super().generate(request)


def _router(
    providers: list[_NamedProvider],
    *,
    fail_max: int = 5,
) -> ModelRouter:
    breakers = {
        provider.name: make_breaker(provider.name, fail_max=fail_max)
        for provider in providers
    }
    return ModelRouter(providers, breakers)


@pytest.fixture
def short_timeout(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("GENAI_REQUEST_TIMEOUT_S", "0.05")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


async def test_fallback_uses_static_order(short_timeout: None) -> None:
    order: list[str] = []
    bad = _NamedProvider("bad", order, failure_mode="always_fail")
    slow = _NamedProvider("slow", order, failure_mode="slow", slow_seconds=5.0)
    healthy = _NamedProvider("healthy", order)
    router = _router([bad, slow, healthy])

    response = await router.generate(_REQUEST)

    assert response.text == "mock:hello"
    assert order == ["bad", "bad", "bad", "slow", "slow", "slow", "healthy"]
    assert healthy.calls == 1


async def test_open_breaker_skips_provider(short_timeout: None) -> None:
    order: list[str] = []
    bad = _NamedProvider("bad", order, failure_mode="always_fail")
    healthy = _NamedProvider("healthy", order)
    bad_breaker = make_breaker("bad")
    bad_breaker.open()
    router = ModelRouter(
        [bad, healthy],
        {"bad": bad_breaker, "healthy": make_breaker("healthy")},
    )

    response = await router.generate(_REQUEST)

    assert bad.calls == 0
    assert order == ["healthy"]
    assert response.text == "mock:hello"


async def test_all_providers_failed() -> None:
    order: list[str] = []
    providers = [
        _NamedProvider(name, order, failure_mode="always_fail")
        for name in ("bad", "slow", "healthy")
    ]
    router = _router(providers)

    with pytest.raises(AllProvidersFailedError) as raised:
        await router.generate(_REQUEST)

    assert [attempt["provider"] for attempt in raised.value.attempts] == [
        "bad",
        "slow",
        "healthy",
    ]
    assert {attempt["exc_type"] for attempt in raised.value.attempts} == {
        "ProviderError"
    }
    assert all(attempt["msg"] == "mock failure" for attempt in raised.value.attempts)
    assert order == [
        "bad",
        "bad",
        "bad",
        "slow",
        "slow",
        "slow",
        "healthy",
        "healthy",
        "healthy",
    ]
