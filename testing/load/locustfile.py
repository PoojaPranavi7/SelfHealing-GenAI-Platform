"""Load scenarios for POST /v1/generate.

CI (`LOAD_TARGET=ci`, the default) may only call mock-vLLM. Production is
manual and sends nothing unless `LOAD_GATE=yes`.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from random import choice
from typing import Any
from urllib.parse import ParseResult, urlparse

from locust import HttpUser, LoadTestShape, between, events, task

_PROMPTS = json.loads(
    (Path(__file__).with_name("prompts.json")).read_text(encoding="utf-8")
)
_MODEL = os.environ.get("LOAD_MODEL", "{{MODEL_NAME}}")
_VERTEX_HOST_MARKERS = (
    "googleapis.com",
    "aiplatform.google.com",
    "vertexai.cloud.google.com",
)
# Durations are cumulative seconds from the start of the run.
_SCENARIOS: dict[str, list[dict[str, float]]] = {
    "steady": [{"duration": 600, "users": 20, "spawn_rate": 2}],
    "spike": [
        {"duration": 60, "users": 5, "spawn_rate": 5},
        {"duration": 120, "users": 80, "spawn_rate": 40},
        {"duration": 180, "users": 5, "spawn_rate": 20},
    ],
    "soak": [{"duration": 3600, "users": 10, "spawn_rate": 1}],
}


def _is_mock_vllm(parsed: ParseResult) -> bool:
    hostname = (parsed.hostname or "").lower()
    if hostname == "mock-vllm":
        return True
    return hostname in {"127.0.0.1", "localhost"} and parsed.port == 8080


def _enforce_target(host: str) -> None:
    """Refuse Vertex and any CI host that is not mock-vLLM."""

    parsed = urlparse(host)
    hostname = (parsed.hostname or "").lower()
    if not hostname or any(marker in hostname for marker in _VERTEX_HOST_MARKERS):
        raise SystemExit(f"refusing to load-test Vertex AI: {host or '(no host)'}")
    target = os.environ.get("LOAD_TARGET", "ci")
    if target == "ci":
        if not _is_mock_vllm(parsed):
            raise SystemExit(
                "CI load tests must target mock-vLLM "
                "(http://127.0.0.1:8080, http://localhost:8080, or http://mock-vllm:8080)"
            )
        return
    if target == "production":
        if os.environ.get("LOAD_GATE") != "yes":
            raise SystemExit("production load tests require LOAD_GATE=yes")
        return
    raise SystemExit("LOAD_TARGET must be ci or production")


def _scenario_stages() -> list[dict[str, float]]:
    name = os.environ.get("SCENARIO", "steady")
    stages = _SCENARIOS.get(name)
    if stages is None:
        raise SystemExit("SCENARIO must be steady, spike, or soak")
    return stages


def _duration_limit() -> float | None:
    raw = os.environ.get("LOAD_DURATION_S")
    if raw is None or raw == "":
        return None
    return float(raw)


@events.test_start.add_listener
def _guard_target(environment: Any, **_kwargs: object) -> None:
    try:
        _enforce_target(environment.host or "")
        _scenario_stages()
    except SystemExit as exc:
        print(exc, file=sys.stderr)
        environment.process_exit_code = 1
        if environment.runner is not None:
            environment.runner.quit()
        raise


class GenAIUser(HttpUser):
    """POST a prompt template to the gateway generate route."""

    wait_time = between(0.1, 0.5)

    @task
    def generate(self) -> None:
        """Send one generation request. The prompt comes from prompts.json."""

        _enforce_target(self.host)
        self.client.post(
            "/v1/generate",
            json={
                "prompt": choice(_PROMPTS),
                "max_tokens": 32,
                "temperature": 0.0,
                "model": _MODEL,
            },
            headers={"X-API-Key": "load-test"},
            name="/v1/generate",
        )


class ScenarioShape(LoadTestShape):
    """Ramp users from SCENARIO=steady|spike|soak."""

    def tick(self) -> tuple[int, float] | None:
        run_time = self.get_run_time()
        limit = _duration_limit()
        if limit is not None and run_time >= limit:
            return None
        for stage in _scenario_stages():
            if run_time < stage["duration"]:
                return int(stage["users"]), stage["spawn_rate"]
        return None
