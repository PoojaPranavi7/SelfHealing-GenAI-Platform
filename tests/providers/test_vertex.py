from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from google.api_core import exceptions as google_exceptions
from google.genai import errors

from application.providers.base import (
    ProviderError,
    ProviderRateLimitError,
    ProviderTimeoutError,
)
from application.providers.types import GenerationRequest
from application.providers.vertex import VertexProvider

_REQUEST = GenerationRequest(
    prompt="hello",
    max_tokens=128,
    temperature=0.2,
    model="request-model",
    request_id="req-1",
    metadata={"tenant": "acme"},
)


def _sdk_response(
    text: str = "world",
    finish_reason: str = "STOP",
) -> SimpleNamespace:
    return SimpleNamespace(
        text=text,
        usage_metadata=SimpleNamespace(prompt_token_count=5, candidates_token_count=7),
        candidates=[SimpleNamespace(finish_reason=SimpleNamespace(name=finish_reason))],
    )


@pytest.fixture
def models() -> AsyncMock:
    with patch("application.providers.vertex.Client") as client_cls:
        sdk = AsyncMock()
        client_cls.return_value.aio.models = sdk
        sdk.client_cls = client_cls
        yield sdk


def _provider() -> VertexProvider:
    return VertexProvider(
        project="proj",
        location="us-central1",
        model="gemini-test",
        timeout_s=30.0,
    )


async def test_generate_sends_single_shot_prompt(models: AsyncMock) -> None:
    models.generate_content.return_value = _sdk_response()

    response = await _provider().generate(_REQUEST)

    call = models.generate_content.await_args
    assert call is not None
    assert call.kwargs["model"] == "gemini-test"
    assert call.kwargs["contents"] == "hello"
    config = call.kwargs["config"]
    assert config.temperature == 0.2
    assert config.max_output_tokens == 128
    assert config.automatic_continuation is False
    assert response.text == "world"
    assert response.input_tokens == 5
    assert response.output_tokens == 7
    assert response.provider == "vertex"
    assert response.model == "gemini-test"
    assert response.finish_reason == "stop"
    client_kwargs = models.client_cls.call_args.kwargs
    assert client_kwargs["enterprise"] is True
    assert client_kwargs["project"] == "proj"
    assert client_kwargs["location"] == "us-central1"
    assert client_kwargs["http_options"].timeout == 30000
    assert "credentials" not in client_kwargs
    assert "api_key" not in client_kwargs


async def test_generate_maps_max_tokens_and_safety(models: AsyncMock) -> None:
    models.generate_content.return_value = _sdk_response(finish_reason="MAX_TOKENS")
    limited = await _provider().generate(_REQUEST)
    models.generate_content.return_value = _sdk_response(finish_reason="SAFETY")
    filtered = await _provider().generate(_REQUEST)

    assert limited.finish_reason == "length"
    assert filtered.finish_reason == "filtered"


async def test_resource_exhausted_maps_to_rate_limit(models: AsyncMock) -> None:
    models.generate_content.side_effect = google_exceptions.ResourceExhausted("quota")

    with pytest.raises(ProviderRateLimitError, match="quota"):
        await _provider().generate(_REQUEST)


async def test_deadline_exceeded_maps_to_timeout(models: AsyncMock) -> None:
    models.generate_content.side_effect = google_exceptions.DeadlineExceeded("deadline")

    with pytest.raises(ProviderTimeoutError, match="deadline"):
        await _provider().generate(_REQUEST)


async def test_other_google_api_error_maps_to_provider_error(models: AsyncMock) -> None:
    models.generate_content.side_effect = google_exceptions.ServiceUnavailable("down")

    with pytest.raises(ProviderError, match="down") as raised:
        await _provider().generate(_REQUEST)

    assert type(raised.value) is ProviderError


async def test_genai_status_codes_follow_the_same_map(models: AsyncMock) -> None:
    models.generate_content.side_effect = errors.APIError(
        429, {"error": {"message": "q"}}
    )
    with pytest.raises(ProviderRateLimitError, match="Vertex 429"):
        await _provider().generate(_REQUEST)

    models.generate_content.side_effect = errors.APIError(
        504, {"error": {"message": "t"}}
    )
    with pytest.raises(ProviderTimeoutError, match="Vertex 504"):
        await _provider().generate(_REQUEST)

    models.generate_content.side_effect = errors.APIError(
        500, {"error": {"message": "e"}}
    )
    with pytest.raises(ProviderError, match="Vertex 500") as raised:
        await _provider().generate(_REQUEST)
    assert type(raised.value) is ProviderError


async def test_health_check_gets_the_model(models: AsyncMock) -> None:
    models.get.return_value = SimpleNamespace(name="gemini-test")

    health = await _provider().health_check()

    models.get.assert_awaited_once_with(model="gemini-test")
    assert health.healthy is True
    assert health.detail is None
    assert health.latency_ms is not None


async def test_health_check_reports_model_get_failure(models: AsyncMock) -> None:
    models.get.side_effect = google_exceptions.ServiceUnavailable("unavailable")

    health = await _provider().health_check()

    assert health.healthy is False
    assert health.detail is not None
    assert "unavailable" in health.detail.lower()
