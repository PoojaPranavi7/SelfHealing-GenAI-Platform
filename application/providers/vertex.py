import time
from typing import Any, Literal, NoReturn

from google.api_core import exceptions as google_exceptions
from google.genai import Client, errors, types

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

FinishReason = Literal["stop", "length", "error", "filtered"]

_FILTERED_REASONS = frozenset(
    reason.value
    for reason in (
        types.FinishReason.SAFETY,
        types.FinishReason.RECITATION,
        types.FinishReason.BLOCKLIST,
        types.FinishReason.PROHIBITED_CONTENT,
        types.FinishReason.SPII,
        types.FinishReason.IMAGE_SAFETY,
    )
)


class VertexProvider(BaseProvider):
    """Single-shot Vertex generation through the current Gen AI client.

    ``vertexai.generative_models.GenerativeModel`` is not in
    ``google-cloud-aiplatform`` 2.10.0. ``google.genai.Client`` is the client
    that package uses for generateContent. Credentials are Application Default
    Credentials; this class does not accept a key file.
    """

    name = "vertex"

    def __init__(
        self,
        project: str,
        location: str,
        model: str,
        timeout_s: float = 30.0,
    ) -> None:
        self.project = project
        self.location = location
        self.model = model
        self.timeout_s = timeout_s
        # Trace context on calls made by google.genai.Client is the SDK's
        # concern. This provider does not set W3C headers; that propagation
        # is outside our control.
        self._client = Client(
            enterprise=True,
            project=project,
            location=location,
            http_options=types.HttpOptions(timeout=_timeout_ms(timeout_s)),
        )

    async def _generate(self, request: GenerationRequest) -> GenerationResponse:
        """Generate once from the request prompt. No streaming or chat history."""

        started = time.perf_counter()
        try:
            response = await self._client.aio.models.generate_content(
                model=self.model,
                contents=request.prompt,
                config=_generation_config(request),
            )
        except (google_exceptions.GoogleAPIError, errors.APIError) as exc:
            _raise_mapped(exc)
        return _completion(response, _elapsed_ms(started), self.model)

    async def health(self) -> ProviderHealth:
        """Report whether the configured model can be read."""

        return await self.health_check()

    async def health_check(self) -> ProviderHealth:
        """GET the configured model. This is a model-get, not a generation."""

        started = time.perf_counter()
        try:
            await self._client.aio.models.get(model=self.model)
        except (google_exceptions.GoogleAPIError, errors.APIError) as exc:
            try:
                _raise_mapped(exc)
            except ProviderError as mapped:
                return ProviderHealth(
                    healthy=False,
                    latency_ms=_elapsed_ms(started),
                    detail=str(mapped),
                )
        return ProviderHealth(
            healthy=True,
            latency_ms=_elapsed_ms(started),
            detail=None,
        )


def _generation_config(request: GenerationRequest) -> types.GenerateContentConfig:
    # GenerateContentConfig also accepts top_p, top_k, stop_sequences,
    # candidate_count, and seed. Only the fields below are set.
    return types.GenerateContentConfig(
        temperature=request.temperature,
        max_output_tokens=request.max_tokens,
        automatic_continuation=False,
    )


def _raise_mapped(exc: Exception) -> NoReturn:
    if isinstance(exc, google_exceptions.ResourceExhausted):
        raise ProviderRateLimitError(str(exc)) from exc
    if isinstance(exc, google_exceptions.DeadlineExceeded):
        raise ProviderTimeoutError(str(exc)) from exc
    if isinstance(exc, errors.APIError):
        if exc.code == 429:
            raise ProviderRateLimitError(f"Vertex {exc.code}") from exc
        if exc.code in {408, 504}:
            raise ProviderTimeoutError(f"Vertex {exc.code}") from exc
        raise ProviderError(f"Vertex {exc.code}") from exc
    if isinstance(exc, google_exceptions.GoogleAPIError):
        raise ProviderError(str(exc)) from exc
    raise exc


def _completion(response: Any, latency_ms: float, model: str) -> GenerationResponse:
    usage = getattr(response, "usage_metadata", None)
    text = getattr(response, "text", None) or ""
    return GenerationResponse(
        text=text,
        input_tokens=int(getattr(usage, "prompt_token_count", 0) or 0),
        output_tokens=int(getattr(usage, "candidates_token_count", 0) or 0),
        provider=VertexProvider.name,
        model=model,
        latency_ms=latency_ms,
        finish_reason=_finish_reason(response),
    )


def _finish_reason(response: Any) -> FinishReason:
    candidates = getattr(response, "candidates", None) or []
    raw = ""
    if candidates:
        reason = getattr(candidates[0], "finish_reason", None)
        raw = getattr(reason, "name", None) or str(reason or "")
    token = raw.split(".")[-1].upper()
    if token == types.FinishReason.STOP.value:
        return "stop"
    if token == types.FinishReason.MAX_TOKENS.value:
        return "length"
    if token in _FILTERED_REASONS:
        return "filtered"
    return "error"


def _timeout_ms(timeout_s: float) -> int:
    return int(timeout_s * 1000)


def _elapsed_ms(started: float) -> float:
    return (time.perf_counter() - started) * 1000
