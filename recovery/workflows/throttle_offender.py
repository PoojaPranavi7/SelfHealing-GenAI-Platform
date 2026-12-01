"""Throttle the API key named by an Alertmanager webhook.

Reads the webhook JSON from stdin, or from POST bodies when ``--serve`` is set.
A payload with no ``api_key`` label writes nothing and fails. Each key is stored
as ``throttle:{api_key}`` in Redis with a 15 minute TTL.
"""

from __future__ import annotations

import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import redis

from application.rate_limiting.limiter import THROTTLE_TTL_SECONDS, throttle_redis_key
from recovery.workflows.jsonlog import log_event


def api_keys(payload: object) -> list[str]:
    """Return firing ``api_key`` labels. An empty list means do not throttle."""

    if not isinstance(payload, dict):
        return []
    alerts = payload.get("alerts")
    found: list[str] = []
    if isinstance(alerts, list):
        for alert in alerts:
            if not isinstance(alert, dict):
                continue
            status = alert.get("status", "firing")
            if status != "firing":
                continue
            key = _api_key(alert.get("labels"))
            if key is not None:
                found.append(key)
    else:
        key = _api_key(payload.get("labels"))
        if key is not None:
            found.append(key)
    unique: list[str] = []
    for key in found:
        if key not in unique:
            unique.append(key)
    return unique


def _api_key(labels: object) -> str | None:
    if not isinstance(labels, dict):
        return None
    raw = labels.get("api_key")
    if not isinstance(raw, str) or raw.strip() == "":
        return None
    return raw


def apply_throttles(client: redis.Redis, keys: list[str]) -> None:
    """Write one expiring key per API key. The caller has already rejected an empty list."""

    for api_key in keys:
        client.set(throttle_redis_key(api_key), "1", ex=THROTTLE_TTL_SECONDS)


def handle_payload(raw: str, client: redis.Redis) -> int:
    """Throttle keys from one webhook body. Missing keys are not written."""

    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        log_event("error", "throttle_rejected", reason="invalid json")
        return 1
    keys = api_keys(payload)
    if not keys:
        log_event("error", "throttle_rejected", reason="missing api_key")
        return 1
    try:
        apply_throttles(client, keys)
    except redis.RedisError as exc:
        log_event("error", "throttle_failed", reason=type(exc).__name__)
        return 1
    log_event("info", "throttle_applied", keys=len(keys), ttl_s=THROTTLE_TTL_SECONDS)
    return 0


def _redis() -> redis.Redis:
    url = os.environ.get("GENAI_REDIS_URL", "").strip()
    if not url:
        raise RuntimeError("missing GENAI_REDIS_URL")
    return redis.Redis.from_url(url)


def _serve(client: redis.Redis) -> int:
    bind = os.environ.get("THROTTLE_BIND", "127.0.0.1:8080")
    host, _, port_text = bind.rpartition(":")
    if not host or not port_text.isdigit():
        log_event("error", "throttle_failed", reason="invalid THROTTLE_BIND")
        return 1

    class _Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0") or "0")
            raw = self.rfile.read(length).decode()
            code = handle_payload(raw, client)
            self.send_response(204 if code == 0 else 400)
            self.end_headers()

        def log_message(self, format: str, *args: Any) -> None:
            return

    server = ThreadingHTTPServer((host, int(port_text)), _Handler)
    log_event("info", "throttle_listening", bind=bind)
    server.serve_forever()
    return 0


def main(argv: list[str] | None = None) -> int:
    """Throttle from stdin, or serve webhook POSTs when ``--serve`` is set."""

    args = sys.argv[1:] if argv is None else argv
    try:
        client = _redis()
    except (RuntimeError, redis.RedisError) as exc:
        log_event("error", "throttle_failed", reason=str(exc))
        return 1
    if "--serve" in args:
        return _serve(client)
    return handle_payload(sys.stdin.read(), client)


if __name__ == "__main__":
    raise SystemExit(main())
