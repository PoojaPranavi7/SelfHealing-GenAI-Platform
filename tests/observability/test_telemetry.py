from typing import Any

import pytest
from opentelemetry.sdk.trace import TracerProvider

from application.config import Settings
from application.model_router.router import AllProvidersFailedError, ModelRouter
from application.observability.metrics import (
    DURATION_BUCKETS,
    record_generation,
)
from application.observability.tracing import (
    build_resource,
    provider_status,
    router_status,
    set_generation_span_attributes,
)
from application.providers.base import ProviderRateLimitError, ProviderTimeoutError
from application.providers.mock import MockProvider
from application.providers.types import GenerationRequest
from application.resilience.circuit_breaker import make_breaker

_PROMPT = "do-not-record-this-prompt"


def test_duration_buckets_match_the_canary_histogram() -> None:
    assert list(DURATION_BUCKETS) == [0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30]


def test_resource_uses_gateway_name_and_settings(
    monkeypatch: Any,
) -> None:
    monkeypatch.setattr(
        "application.observability.tracing.service_version",
        lambda: "0.1.0",
    )
    resource = build_resource(Settings(environment="dev"))
    attributes = resource.attributes
    assert attributes["service.name"] == "genai-gateway"
    assert attributes["service.version"] == "0.1.0"
    assert attributes["deployment.environment"] == "dev"


def test_span_attributes_omit_the_prompt() -> None:
    provider = TracerProvider()
    span = provider.get_tracer("test").start_span("generation")
    set_generation_span_attributes(
        span,
        model="demo",
        request_id="req-1",
        provider="mock",
    )
    values = set(span.attributes.values()) if span.attributes else set()
    assert _PROMPT not in values
    assert set(span.attributes or {}) == {
        "genai.request.model",
        "genai.request.id",
        "genai.provider",
        "revision",
    }
    span.end()


def test_record_generation_omits_the_prompt(monkeypatch: Any) -> None:
    class _Capture:
        def __init__(self) -> None:
            self.attributes: list[dict[str, str]] = []

        def add(self, _amount: int, attributes: dict[str, str]) -> None:
            self.attributes.append(attributes)

        def record(self, _amount: float, attributes: dict[str, str]) -> None:
            self.attributes.append(attributes)

    capture = _Capture()
    monkeypatch.setenv("GENAI_REVISION", "rev-1")
    monkeypatch.setattr("application.observability.metrics._counter", capture)
    monkeypatch.setattr("application.observability.metrics._histogram", capture)
    record_generation(
        status="200",
        duration_s=0.2,
        provider="mock",
        model="demo",
        boundary="gateway",
    )
    assert capture.attributes[0] == {
        "status": "200",
        "revision": "rev-1",
        "boundary": "gateway",
        "provider": "mock",
        "model": "demo",
    }
    assert _PROMPT not in capture.attributes[0].values()


def test_status_codes_match_http_classes() -> None:
    assert provider_status(ProviderTimeoutError("slow")) == "504"
    assert provider_status(ProviderRateLimitError("limited")) == "429"
    assert provider_status(RuntimeError("x")) == "500"
    from application.model_router.router import AllProvidersFailedError

    assert router_status(AllProvidersFailedError([])) == "503"
    assert router_status(RuntimeError("x")) == "500"


async def test_router_and_provider_record_separate_boundaries(monkeypatch: Any) -> None:
    seen: list[dict[str, Any]] = []

    def _capture(**kwargs: object) -> None:
        seen.append(kwargs)

    monkeypatch.setattr(
        "application.observability.tracing.record_generation",
        _capture,
    )
    provider = MockProvider()
    breaker = make_breaker(provider.name, fail_max=5)
    router = ModelRouter([provider], {provider.name: breaker})
    request = GenerationRequest(prompt=_PROMPT, model="demo", request_id="req-9")

    response = await router.generate(request)

    assert response.text == f"mock:{_PROMPT}"
    boundaries = [item["boundary"] for item in seen]
    assert boundaries == ["provider", "gateway"]
    assert seen[-1]["status"] == "200"
    assert all(_PROMPT not in item.values() for item in seen)


async def test_failed_generation_records_503(monkeypatch: Any) -> None:
    seen: list[dict[str, Any]] = []
    monkeypatch.setattr(
        "application.observability.tracing.record_generation",
        lambda **kwargs: seen.append(kwargs),
    )
    provider = MockProvider(failure_mode="always_fail")
    router = ModelRouter([provider], {provider.name: make_breaker(provider.name)})
    request = GenerationRequest(prompt=_PROMPT, model="demo")

    with pytest.raises(AllProvidersFailedError):
        await router.generate(request)

    assert [item["status"] for item in seen] == ["500", "500", "500", "503"]
    assert seen[-1]["boundary"] == "gateway"
