import time
from typing import Any

import httpx
from pydantic import ValidationError

from application.providers.base import (
    BaseProvider,
    ProviderError,
    ProviderRateLimitError,
    ProviderTimeoutError,
)
from application.providers.types import (
    GenerationRequest,
    GenerationResponse,
    ProviderHealth,
)

_HEALTH_TIMEOUT_S = 2.0
_FINISH_REASONS = frozenset({"stop", "length", "error", "filtered"})


class VLLMProvider(BaseProvider):
    """Client for a vLLM server's OpenAI-compatible completions API."""

    name = "vllm"

    def __init__(
        self,
        base_url: str,
        model: str,
        timeout_s: float = 30.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout_s = timeout_s
        self._client = client

    async def _generate(self, request: GenerationRequest) -> GenerationResponse:
        """POST /v1/completions and map the first choice into a response."""

        started = time.perf_counter()
        try:
            response = await self._send(
                "POST",
                f"{self.base_url}/v1/completions",
                self.timeout_s,
                json_body=_completion_payload(self.model, request),
            )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError("vLLM timeout") from exc
        _raise_for_status(response)
        return _parse_completion(response, _elapsed_ms(started), self.model)

    async def health(self) -> ProviderHealth:
        """Report whether the vLLM server accepts traffic."""

        return await self.health_check()

    async def health_check(self) -> ProviderHealth:
        """GET /health with a 2 second timeout."""

        started = time.perf_counter()
        try:
            response = await self._send(
                "GET",
                f"{self.base_url}/health",
                _HEALTH_TIMEOUT_S,
            )
        except httpx.TimeoutException:
            return ProviderHealth(
                healthy=False,
                latency_ms=_elapsed_ms(started),
                detail="timeout",
            )
        elapsed_ms = _elapsed_ms(started)
        if response.status_code == 200:
            return ProviderHealth(healthy=True, latency_ms=elapsed_ms, detail=None)
        return ProviderHealth(
            healthy=False,
            latency_ms=elapsed_ms,
            detail=f"vLLM {response.status_code}",
        )

    async def _send(
        self,
        method: str,
        url: str,
        timeout_s: float,
        json_body: dict[str, Any] | None = None,
    ) -> httpx.Response:
        # HTTPXClientInstrumentor wraps AsyncHTTPTransport and injects the W3C
        # traceparent header. This client does not set that header itself.
        if self._client is None:
            async with httpx.AsyncClient() as client:
                return await client.request(
                    method,
                    url,
                    json=json_body,
                    timeout=timeout_s,
                )
        return await self._client.request(
            method,
            url,
            json=json_body,
            timeout=timeout_s,
        )


def _completion_payload(model: str, request: GenerationRequest) -> dict[str, Any]:
    # vLLM also accepts stream, top_p, stop, presence_penalty, frequency_penalty,
    # and seed. Only the fields below are sent.
    return {
        "model": model,
        "prompt": request.prompt,
        "max_tokens": request.max_tokens,
        "temperature": request.temperature,
    }


def _raise_for_status(response: httpx.Response) -> None:
    status = response.status_code
    if status == 429:
        raise ProviderRateLimitError(f"vLLM {status}")
    if 500 <= status < 600:
        raise ProviderError(f"vLLM {status}")
    # Other 4xx responses are not retried here. M1.6 sees ProviderError.
    if status != 200:
        raise ProviderError(f"vLLM {status}")


def _parse_completion(
    response: httpx.Response,
    latency_ms: float,
    model: str,
) -> GenerationResponse:
    try:
        payload = response.json()
        choice = payload["choices"][0]
        finish_reason = choice["finish_reason"]
        if finish_reason not in _FINISH_REASONS:
            raise ProviderError(f"vLLM finish_reason {finish_reason!r}")
        return GenerationResponse(
            text=choice["text"],
            input_tokens=payload["usage"]["prompt_tokens"],
            output_tokens=payload["usage"]["completion_tokens"],
            provider=VLLMProvider.name,
            model=model,
            latency_ms=latency_ms,
            finish_reason=finish_reason,
        )
    except ProviderError:
        raise
    except (KeyError, IndexError, TypeError, ValidationError) as exc:
        raise ProviderError("vLLM response is missing completion fields") from exc


def _elapsed_ms(started: float) -> float:
    return (time.perf_counter() - started) * 1000
