import json
import logging
from collections.abc import AsyncIterator

import pytest
import structlog

from application.observability.logging import (
    RequestIdMiddleware,
    configure_logging,
    current_request_id,
    prompt_fingerprint,
)

_PROMPT = "do-not-log-this-prompt"
_RESPONSE = "do-not-log-this-response"


def _last_json(text: str) -> dict[str, object]:
    line = [item for item in text.splitlines() if item.startswith("{")][-1]
    payload: dict[str, object] = json.loads(line)
    return payload


def test_warning_json_scrubs_strings_and_drops_prompt(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging()
    tokens = structlog.contextvars.bind_contextvars(request_id="req-9")
    try:
        logging.getLogger("application.observability.logging").warning(
            {
                "event": "sample",
                "note": "mail ada@example.com",
                "prompt": _PROMPT,
                "response": _RESPONSE,
                "meta": {"detail": "sk-abcdefghijklmnop"},
            }
        )
    finally:
        structlog.contextvars.reset_contextvars(**tokens)

    payload = _last_json(capsys.readouterr().out)
    rendered = json.dumps(payload)
    assert payload["event"] == "sample"
    assert payload["request_id"] == "req-9"
    assert payload["level"] == "warning"
    assert payload["logger"] == "application.observability.logging"
    assert str(payload["timestamp"]).endswith("Z")
    assert payload["note"] == "mail [EMAIL_REDACTED]"
    assert payload["meta"] == {"detail": "[KEY_REDACTED]"}
    assert "prompt" not in payload
    assert "response" not in payload
    assert _PROMPT not in rendered
    assert _RESPONSE not in rendered


def test_debug_logs_prompt_hash_only(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging()
    root = logging.getLogger()
    previous = root.level
    root.setLevel(logging.DEBUG)
    try:
        logging.getLogger("application.observability.logging").debug(
            "generation",
            extra={"prompt": _PROMPT, "response": _RESPONSE},
        )
    finally:
        root.setLevel(previous)

    payload = _last_json(capsys.readouterr().out)
    rendered = json.dumps(payload)
    assert payload["prompt_sha256"] == prompt_fingerprint(_PROMPT)
    assert len(str(payload["prompt_sha256"])) == 12
    assert "prompt" not in payload
    assert "response" not in payload
    assert _PROMPT not in rendered
    assert _RESPONSE not in rendered


async def _receive() -> dict[str, object]:
    return {"type": "http.request", "body": b"", "more_body": False}


async def _send(_message: dict[str, object]) -> None:
    return None


async def test_middleware_binds_header_and_clears_it() -> None:
    seen: dict[str, str] = {}

    async def app(
        _scope: dict[str, object],
        _receive: AsyncIterator[object],
        _send: object,
    ) -> None:
        seen["request_id"] = current_request_id()

    await RequestIdMiddleware(app)(
        {"type": "http", "headers": [(b"x-request-id", b"req-header")]},
        _receive,
        _send,
    )

    assert seen["request_id"] == "req-header"
    assert current_request_id() == ""


async def test_middleware_rejects_a_prompt_sized_header() -> None:
    seen: dict[str, str] = {}

    async def app(
        _scope: dict[str, object],
        _receive: AsyncIterator[object],
        _send: object,
    ) -> None:
        seen["request_id"] = current_request_id()

    await RequestIdMiddleware(app)(
        {
            "type": "http",
            "headers": [(b"x-request-id", b"do not log this prompt")],
        },
        _receive,
        _send,
    )

    assert "prompt" not in seen["request_id"]
    assert current_request_id() == ""
