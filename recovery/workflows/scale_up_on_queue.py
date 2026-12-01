"""Add one vLLM replica when the inference queue stays above a threshold.

``PROMETHEUS_URL``, ``QUEUE_DEPTH_THRESHOLD``, ``VLLM_MAX_REPLICAS``, and
``VLLM_NAMESPACE`` are required. A missing cap does not scale. A deployment
already at the cap is left unchanged.
"""

from __future__ import annotations

import os
from typing import Any

import httpx

from recovery.workflows.jsonlog import log_event

_DEPLOYMENT = "vllm"
_QUERY = "min_over_time(genai_inference_queue_depth[2m]) > {threshold}"


def next_replicas(current: int, cap: int, sustained_above: bool) -> int | None:
    """Return the next replica count, or None when no patch is needed."""

    if not sustained_above or current >= cap:
        return None
    return current + 1


def sustained_above(payload: dict[str, Any]) -> bool:
    """True when the Prometheus query returned at least one series."""

    if payload.get("status") != "success":
        raise RuntimeError("prometheus query failed")
    data = payload.get("data")
    if not isinstance(data, dict):
        raise TypeError("prometheus query failed")
    result = data.get("result")
    if not isinstance(result, list):
        raise TypeError("prometheus query failed")
    return len(result) > 0


def query_sustained(prometheus_url: str, threshold: float) -> bool:
    """Ask Prometheus whether queue depth stayed above the threshold for 2 minutes."""

    query = _QUERY.format(threshold=format(threshold, "g"))
    response = httpx.get(
        prometheus_url.rstrip("/") + "/api/v1/query",
        params={"query": query},
        timeout=5.0,
    )
    response.raise_for_status()
    body = response.json()
    if not isinstance(body, dict):
        raise TypeError("prometheus query failed")
    return sustained_above(body)


def current_replicas(spec_replicas: int | None, status_replicas: int | None) -> int:
    """Prefer the desired replica count, then the observed count."""

    if spec_replicas is not None:
        return spec_replicas
    if status_replicas is not None:
        return status_replicas
    return 0


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"missing {name}")
    return value


def _threshold() -> float:
    raw = _required("QUEUE_DEPTH_THRESHOLD")
    try:
        return float(raw)
    except ValueError as exc:
        raise RuntimeError("QUEUE_DEPTH_THRESHOLD is not a number") from exc


def _cap() -> int:
    raw = _required("VLLM_MAX_REPLICAS")
    try:
        cap = int(raw)
    except ValueError as exc:
        raise RuntimeError("VLLM_MAX_REPLICAS is not an integer") from exc
    if cap < 1:
        raise RuntimeError("VLLM_MAX_REPLICAS must be at least 1")
    return cap


def _scale(namespace: str, cap: int) -> tuple[str, int, int | None]:
    try:
        from kubernetes import client, config
        from kubernetes.client.exceptions import ApiException
    except ImportError as exc:
        raise RuntimeError("kubernetes client is not installed") from exc

    try:
        config.load_incluster_config()
        apps = client.AppsV1Api()
        deployment = apps.read_namespaced_deployment(_DEPLOYMENT, namespace)
        spec = deployment.spec.replicas if deployment.spec is not None else None
        status = deployment.status.replicas if deployment.status is not None else None
    except (config.ConfigException, ApiException, OSError) as exc:
        raise RuntimeError(str(exc)) from exc
    current = current_replicas(spec, status)
    desired = next_replicas(current, cap, True)
    if desired is None:
        return "at_cap", current, None
    try:
        apps.patch_namespaced_deployment(
            name=_DEPLOYMENT,
            namespace=namespace,
            body={"spec": {"replicas": desired}},
        )
    except (ApiException, OSError) as exc:
        raise RuntimeError(str(exc)) from exc
    return "scale_up", current, desired


def main() -> int:
    """Scale Deployment/vllm by one replica, or leave it unchanged."""

    try:
        prometheus_url = _required("PROMETHEUS_URL")
        threshold = _threshold()
        cap = _cap()
        namespace = _required("VLLM_NAMESPACE")
        above = query_sustained(prometheus_url, threshold)
    except (RuntimeError, TypeError, httpx.HTTPError, OSError) as exc:
        log_event("error", "scale_failed", reason=str(exc))
        return 1
    if not above:
        log_event("info", "scale_skipped", reason="below_threshold")
        return 0
    try:
        action, current, desired = _scale(namespace, cap)
    except (RuntimeError, OSError) as exc:
        log_event("error", "scale_failed", reason=str(exc))
        return 1
    if action == "at_cap" or desired is None:
        log_event("info", "scale_skipped", reason="at_cap", replicas=current, cap=cap)
        return 0
    log_event(
        "info",
        "scale_up",
        deployment=_DEPLOYMENT,
        namespace=namespace,
        previous=current,
        replicas=desired,
        cap=cap,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
