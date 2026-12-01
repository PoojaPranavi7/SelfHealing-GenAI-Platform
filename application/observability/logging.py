"""JSON logs on stdout. Node-level Promtail ships them; the pod has no log sidecar."""

import hashlib
import logging
import sys
import uuid
from collections.abc import Mapping, MutableMapping
from typing import Any, cast

import structlog
from starlette.types import ASGIApp, Receive, Scope, Send
from structlog.typing import EventDict, Processor, WrappedLogger

from application.safety.pii import scrub_for_logging

_CONFIGURED = False
_SKIP_KEYS = frozenset({"_record", "_from_structlog", "exc_info", "stack_info"})
_PROMPT_KEYS = frozenset({"prompt"})
_RESPONSE_KEYS = frozenset({"response"})
_MAX_REQUEST_ID_LEN = 128


def configure_logging() -> None:
    """Send stdlib and structlog records to stdout as one JSON object per line."""

    global _CONFIGURED
    if _CONFIGURED:
        return
    shared: list[Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.stdlib.ExtraAdder(),
        scrub_event,
    ]
    structlog.configure(
        processors=[
            *shared,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        wrapper_class=structlog.stdlib.BoundLogger,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )
    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.processors.JSONRenderer(),
        ],
    )
    handler = logging.StreamHandler(_CurrentStdout())
    handler.setFormatter(formatter)
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.INFO)
    _CONFIGURED = True


def scrub_event(
    _logger: WrappedLogger,
    method_name: str,
    event_dict: EventDict,
) -> EventDict:
    """Scrub string fields and keep prompt text out of the rendered record."""

    record = event_dict.get("_record")
    message = getattr(record, "msg", None)
    if isinstance(message, dict) and not event_dict.get("_from_structlog"):
        event_dict.pop("event", None)
        event_dict.update(dict(message))
    level = str(event_dict.get("level", method_name)).lower()
    return _scrub_dict(event_dict, level)


def current_request_id() -> str:
    """Return the request id bound for this task, or an empty string."""

    value = structlog.contextvars.get_contextvars().get("request_id", "")
    return value if isinstance(value, str) else ""


def prompt_fingerprint(prompt: str) -> str:
    """Return the first 12 hex characters of the prompt's SHA-256 digest."""

    return hashlib.sha256(prompt.encode()).hexdigest()[:12]


class RequestIdMiddleware:
    """Bind ``request_id`` for the request task and clear it afterwards."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        tokens = structlog.contextvars.bind_contextvars(request_id=_request_id(scope))
        try:
            await self.app(scope, receive, send)
        finally:
            structlog.contextvars.reset_contextvars(**tokens)


class _CurrentStdout:
    """Write to whatever ``sys.stdout`` is now, not the object seen at startup."""

    def write(self, text: str) -> int:
        return sys.stdout.write(text)

    def flush(self) -> None:
        sys.stdout.flush()


def _request_id(scope: Scope) -> str:
    headers = cast("list[tuple[bytes, bytes]]", scope.get("headers", []))
    for name, value in headers:
        if name.lower() != b"x-request-id":
            continue
        text = value.decode("latin-1").strip()
        if _acceptable_request_id(text):
            return text
    return str(uuid.uuid4())


def _acceptable_request_id(text: str) -> bool:
    if not text or len(text) > _MAX_REQUEST_ID_LEN or not text.isascii():
        return False
    return " " not in text and "\n" not in text and "\r" not in text


def _scrub_dict(mapping: Mapping[str, Any], level: str) -> EventDict:
    cleaned: dict[str, Any] = {}
    for key, value in mapping.items():
        if key in _SKIP_KEYS:
            cleaned[key] = value
            continue
        if key in _PROMPT_KEYS:
            if level == "debug" and isinstance(value, str):
                cleaned["prompt_sha256"] = prompt_fingerprint(value)
            continue
        if key in _RESPONSE_KEYS:
            continue
        cleaned[key] = _scrub_value(value, level)
    return cleaned


def _scrub_value(value: object, level: str) -> object:
    if isinstance(value, str):
        return scrub_for_logging(value)
    if isinstance(value, Mapping):
        return _scrub_dict(cast("MutableMapping[str, Any]", value), level)
    if isinstance(value, list):
        return [_scrub_value(item, level) for item in value]
    if isinstance(value, tuple):
        return tuple(_scrub_value(item, level) for item in value)
    return value
