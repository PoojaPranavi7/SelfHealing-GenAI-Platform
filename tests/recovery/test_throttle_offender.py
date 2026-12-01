import json

import redis

from application.rate_limiting.limiter import THROTTLE_TTL_SECONDS, throttle_redis_key
from recovery.workflows.throttle_offender import api_keys, handle_payload


class _Redis:
    def __init__(self) -> None:
        self.written: list[tuple[str, str, int | None]] = []

    def set(self, name: str, value: str, ex: int | None = None) -> bool:
        self.written.append((name, value, ex))
        return True


def test_missing_api_key_writes_nothing() -> None:
    client = _Redis()
    body = json.dumps({"alerts": [{"status": "firing", "labels": {"alertname": "x"}}]})

    code = handle_payload(body, client)  # type: ignore[arg-type]

    assert code == 1
    assert client.written == []


def test_invalid_json_writes_nothing() -> None:
    client = _Redis()

    code = handle_payload("{", client)  # type: ignore[arg-type]

    assert code == 1
    assert client.written == []


def test_firing_alert_sets_the_throttle_key() -> None:
    client = _Redis()
    body = json.dumps(
        {
            "alerts": [
                {"status": "resolved", "labels": {"api_key": "old"}},
                {"status": "firing", "labels": {"api_key": "alpha"}},
            ]
        }
    )

    code = handle_payload(body, client)  # type: ignore[arg-type]

    assert code == 0
    assert client.written == [(throttle_redis_key("alpha"), "1", THROTTLE_TTL_SECONDS)]


def test_blank_api_key_is_rejected() -> None:
    assert (
        api_keys({"alerts": [{"status": "firing", "labels": {"api_key": "  "}}]}) == []
    )


def test_redis_error_does_not_report_success() -> None:
    class _Down:
        def set(self, name: str, value: str, ex: int | None = None) -> bool:
            raise redis.ConnectionError("down")

    body = json.dumps(
        {"alerts": [{"status": "firing", "labels": {"api_key": "alpha"}}]}
    )
    assert handle_payload(body, _Down()) == 1  # type: ignore[arg-type]
