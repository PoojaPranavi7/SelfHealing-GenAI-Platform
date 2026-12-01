import asyncio
import json
import re
from collections.abc import AsyncIterator

import httpx
import pytest
import respx
from opentelemetry import trace
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.trace import ProxyTracerProvider

from application.providers.base import (
    ProviderError,
    ProviderRateLimitError,
    ProviderTimeoutError,
)
from application.providers.types import GenerationRequest
from application.providers.vllm import VLLMProvider

_BASE_URL = "http://vllm.test"
_MODEL = "qwen-test"
_COMPLETIONS_URL = f"{_BASE_URL}/v1/completions"
_HEALTH_URL = f"{_BASE_URL}/health"


def _request() -> GenerationRequest:
    return GenerationRequest(
        prompt="hello",
        max_tokens=128,
        temperature=0.2,
        model="request-model",
        request_id="req-1",
        metadata={"tenant": "acme"},
    )


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient() as async_client:
        yield async_client


def _provider(client: httpx.AsyncClient, timeout_s: float = 30.0) -> VLLMProvider:
    return VLLMProvider(_BASE_URL, _MODEL, timeout_s=timeout_s, client=client)


async def test_generate_success_posts_only_listed_fields(
    client: httpx.AsyncClient,
    respx_mock: respx.MockRouter,
) -> None:
    route = respx_mock.post(_COMPLETIONS_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "choices": [{"text": " world", "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 3, "completion_tokens": 4},
            },
        )
    )

    response = await _provider(client).generate(_request())

    sent = json.loads(route.calls.last.request.content)
    assert sent == {
        "model": _MODEL,
        "prompt": "hello",
        "max_tokens": 128,
        "temperature": 0.2,
    }
    assert response.text == " world"
    assert response.input_tokens == 3
    assert response.output_tokens == 4
    assert response.provider == "vllm"
    assert response.model == _MODEL
    assert response.finish_reason == "stop"
    assert response.latency_ms >= 0
    timeout = route.calls.last.request.extensions["timeout"]
    assert timeout["connect"] == 30.0


async def test_generate_without_injected_client_stays_mocked(
    respx_mock: respx.MockRouter,
) -> None:
    respx_mock.post(_COMPLETIONS_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "choices": [{"text": "ok", "finish_reason": "length"}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            },
        )
    )

    response = await VLLMProvider(_BASE_URL, _MODEL).generate(_request())

    assert response.text == "ok"
    assert response.finish_reason == "length"
    assert response.model == _MODEL


async def test_generate_429_raises_rate_limit(
    client: httpx.AsyncClient,
    respx_mock: respx.MockRouter,
) -> None:
    respx_mock.post(_COMPLETIONS_URL).mock(return_value=httpx.Response(429))

    with pytest.raises(ProviderRateLimitError, match="vLLM 429"):
        await _provider(client).generate(_request())


async def test_generate_500_raises_provider_error(
    client: httpx.AsyncClient,
    respx_mock: respx.MockRouter,
) -> None:
    respx_mock.post(_COMPLETIONS_URL).mock(return_value=httpx.Response(500))

    with pytest.raises(ProviderError, match="vLLM 500") as raised:
        await _provider(client).generate(_request())

    assert type(raised.value) is ProviderError


async def test_generate_400_raises_provider_error_without_retry_type(
    client: httpx.AsyncClient,
    respx_mock: respx.MockRouter,
) -> None:
    respx_mock.post(_COMPLETIONS_URL).mock(return_value=httpx.Response(400))

    with pytest.raises(ProviderError, match="vLLM 400") as raised:
        await _provider(client).generate(_request())

    assert type(raised.value) is ProviderError
    assert not isinstance(raised.value, ProviderRateLimitError)


async def test_generate_timeout_raises_provider_timeout(
    client: httpx.AsyncClient,
    respx_mock: respx.MockRouter,
) -> None:
    respx_mock.post(_COMPLETIONS_URL).mock(side_effect=httpx.ReadTimeout("timed out"))

    with pytest.raises(ProviderTimeoutError, match="vLLM timeout"):
        await _provider(client, timeout_s=0.01).generate(_request())


async def test_health_check_timeout_is_unhealthy(
    client: httpx.AsyncClient,
    respx_mock: respx.MockRouter,
) -> None:
    respx_mock.get(_HEALTH_URL).mock(side_effect=httpx.ReadTimeout("timed out"))

    health = await _provider(client).health_check()

    assert health.healthy is False
    assert health.detail == "timeout"


async def test_health_check_gets_health_with_two_second_timeout(
    client: httpx.AsyncClient,
    respx_mock: respx.MockRouter,
) -> None:
    route = respx_mock.get(_HEALTH_URL).mock(return_value=httpx.Response(200))

    provider = _provider(client)
    health = await provider.health_check()
    via_interface = await provider.health()

    assert health.healthy is True
    assert health.detail is None
    assert health.latency_ms is not None
    assert health.latency_ms >= 0
    assert via_interface.healthy is True
    timeout = route.calls.last.request.extensions["timeout"]
    assert timeout["read"] == 2.0


_TRACEPARENT = re.compile(r"00-[0-9a-f]{32}-[0-9a-f]{16}-[0-9a-f]{2}")


async def test_generate_sends_w3c_traceparent() -> None:
    captured: dict[str, str] = {}

    async def _serve(
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        data = b""
        while b"\r\n\r\n" not in data:
            chunk = await reader.read(4096)
            if not chunk:
                break
            data += chunk
        header_text = data.split(b"\r\n\r\n", 1)[0].decode("latin-1")
        for line in header_text.split("\r\n")[1:]:
            name, _, value = line.partition(":")
            if name.lower() == "traceparent":
                captured["traceparent"] = value.strip()
        body = json.dumps(
            {
                "choices": [{"text": "ok", "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            }
        ).encode()
        writer.write(
            b"HTTP/1.1 200 OK\r\n"
            b"Content-Type: application/json\r\n"
            b"Content-Length: "
            + str(len(body)).encode()
            + b"\r\nConnection: close\r\n\r\n"
            + body
        )
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    if isinstance(trace.get_tracer_provider(), ProxyTracerProvider):
        trace.set_tracer_provider(TracerProvider())
    HTTPXClientInstrumentor().instrument()
    server = await asyncio.start_server(_serve, "127.0.0.1", 0)
    sockets = server.sockets
    assert sockets is not None
    port = sockets[0].getsockname()[1]
    tracer = trace.get_tracer("test-vllm")
    try:
        with tracer.start_as_current_span("vllm-call") as span:
            trace_id = f"{span.get_span_context().trace_id:032x}"
            await VLLMProvider(f"http://127.0.0.1:{port}", _MODEL).generate(_request())
    finally:
        server.close()
        await server.wait_closed()

    header = captured["traceparent"]
    assert _TRACEPARENT.fullmatch(header)
    assert header.split("-")[1] == trace_id
