import time
from collections.abc import Awaitable, Callable
from importlib.metadata import PackageNotFoundError, version

from fastapi import FastAPI
from opentelemetry import metrics, trace
from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.metrics.view import ExplicitBucketHistogramAggregation, View
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import Status, StatusCode

from application.config import Settings
from application.observability.metrics import (
    DURATION_BUCKETS,
    DURATION_METRIC,
    current_revision,
    record_generation,
)
from application.providers.types import GenerationRequest, GenerationResponse

_PYPROJECT_VERSION = "0.1.0"
_users = 0
_tracer_provider: TracerProvider | None = None
_meter_provider: MeterProvider | None = None
_instrumented_app: FastAPI | None = None


def service_version() -> str:
    """Return the installed distribution version, then the pyproject version."""

    for distribution in ("application", "self-healing-genai-platform"):
        try:
            return version(distribution)
        except PackageNotFoundError:
            continue
    return _PYPROJECT_VERSION


def build_resource(settings: Settings) -> Resource:
    """Resource attributes for the gateway process."""

    return Resource.create(
        {
            "service.name": "genai-gateway",
            "service.version": service_version(),
            "deployment.environment": settings.environment,
        }
    )


def init_telemetry(app: FastAPI, settings: Settings) -> None:
    """Configure tracing and metrics once, and instrument FastAPI and HTTPX."""

    global _users, _tracer_provider, _meter_provider, _instrumented_app
    _users += 1
    if _tracer_provider is not None:
        return
    resource = build_resource(settings)
    _tracer_provider = TracerProvider(resource=resource, shutdown_on_exit=False)
    _tracer_provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(_tracer_provider)
    reader = PeriodicExportingMetricReader(OTLPMetricExporter())
    _meter_provider = MeterProvider(
        metric_readers=[reader],
        resource=resource,
        shutdown_on_exit=False,
        views=[
            View(
                instrument_name=DURATION_METRIC,
                aggregation=ExplicitBucketHistogramAggregation(
                    boundaries=list(DURATION_BUCKETS)
                ),
            )
        ],
    )
    metrics.set_meter_provider(_meter_provider)
    FastAPIInstrumentor.instrument_app(app)
    HTTPXClientInstrumentor().instrument()
    _instrumented_app = app


def shutdown_telemetry() -> None:
    """Flush and shut down telemetry when the last app lifespan ends."""

    global _users, _tracer_provider, _meter_provider, _instrumented_app
    if _users > 0:
        _users -= 1
    if _users > 0 or _tracer_provider is None:
        return
    if _instrumented_app is not None:
        FastAPIInstrumentor.uninstrument_app(_instrumented_app)
        _instrumented_app = None
    HTTPXClientInstrumentor().uninstrument()
    _tracer_provider.shutdown()
    if _meter_provider is not None:
        _meter_provider.shutdown()
    _tracer_provider = None
    _meter_provider = None


def set_generation_span_attributes(
    span: trace.Span,
    *,
    model: str,
    request_id: str,
    provider: str,
) -> None:
    """Set span attributes that identify the call. The prompt is never included."""

    span.set_attribute("genai.request.model", model)
    span.set_attribute("genai.request.id", request_id)
    span.set_attribute("genai.provider", provider)
    span.set_attribute("revision", current_revision())


async def observe_generation(
    *,
    span_name: str,
    request: GenerationRequest,
    provider: str,
    boundary: str,
    call: Callable[[], Awaitable[GenerationResponse]],
    status_for: Callable[[BaseException], str],
) -> GenerationResponse:
    """Run one generation inside a span and record its status and duration."""

    started = time.perf_counter()
    tracer = trace.get_tracer("genai-gateway")
    with tracer.start_as_current_span(span_name) as span:
        set_generation_span_attributes(
            span,
            model=request.model,
            request_id=request.request_id,
            provider=provider,
        )
        try:
            response = await call()
        except Exception as exc:
            status = status_for(exc)
            _record(span, request, provider, boundary, status, started)
            span.set_attribute("exception.type", type(exc).__name__)
            span.set_status(Status(StatusCode.ERROR))
            raise
        _record(
            span,
            request,
            response.provider or provider,
            boundary,
            "200",
            started,
            model=response.model,
        )
        return response


def _record(
    span: trace.Span,
    request: GenerationRequest,
    provider: str,
    boundary: str,
    status: str,
    started: float,
    model: str | None = None,
) -> None:
    span.set_attribute("status", status)
    record_generation(
        status=status,
        duration_s=time.perf_counter() - started,
        provider=provider,
        model=model if model is not None else request.model,
        boundary=boundary,
    )


def provider_status(exc: BaseException) -> str:
    """Map a provider exception to an HTTP-like status code."""

    from application.providers.base import (
        ProviderRateLimitError,
        ProviderTimeoutError,
    )

    if isinstance(exc, ProviderTimeoutError):
        return "504"
    if isinstance(exc, ProviderRateLimitError):
        return "429"
    return "500"


def router_status(exc: BaseException) -> str:
    """Map a router exception to an HTTP-like status code."""

    from application.model_router.router import AllProvidersFailedError

    if isinstance(exc, AllProvidersFailedError):
        return "503"
    return "500"
