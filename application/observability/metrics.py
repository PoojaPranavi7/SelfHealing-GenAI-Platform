import os
from collections.abc import Sequence

from opentelemetry import metrics
from opentelemetry.metrics import Counter, Histogram

# OTel names. The Prometheus exporter appends _total and _bucket, producing
# genai_requests_total and genai_request_duration_seconds_bucket.
REQUESTS_METRIC = "genai.requests"
DURATION_METRIC = "genai.request.duration"
DURATION_BUCKETS: Sequence[float] = (0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30)

_GATEWAY = "gateway"
_PROVIDER = "provider"

_counter: Counter | None = None
_histogram: Histogram | None = None


def current_revision() -> str:
    """Return the Rollout pod-template hash, or empty outside a canary pod."""

    return os.environ.get("GENAI_REVISION", "")


def _instruments() -> tuple[Counter, Histogram]:
    global _counter, _histogram
    if _counter is None or _histogram is None:
        meter = metrics.get_meter("genai-gateway")
        _counter = meter.create_counter(
            REQUESTS_METRIC,
            unit="1",
            description="Generation requests by status and revision.",
        )
        _histogram = meter.create_histogram(
            DURATION_METRIC,
            unit="s",
            description="Generation duration in seconds.",
        )
    return _counter, _histogram


def record_generation(
    *,
    status: str,
    duration_s: float,
    provider: str,
    model: str,
    boundary: str,
) -> None:
    """Record one generation. Attributes are status, revision, boundary, provider, and model."""

    attributes = {
        "status": status,
        "revision": current_revision(),
        "boundary": boundary,
        "provider": provider,
        "model": model,
    }
    counter, histogram = _instruments()
    counter.add(1, attributes)
    histogram.record(duration_s, attributes)


def gateway_boundary() -> str:
    """Label for one user-facing ModelRouter.generate call."""

    return _GATEWAY


def provider_boundary() -> str:
    """Label for one BaseProvider.generate call."""

    return _PROVIDER
