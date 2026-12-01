import logging

import pytest

from application.resilience.circuit_breaker import make_breaker


def test_listener_logs_closed_open_half_open_closed(
    caplog: pytest.LogCaptureFixture,
) -> None:
    breaker = make_breaker("vllm", fail_max=5, reset_timeout_s=30.0)

    with caplog.at_level(
        logging.WARNING, logger="application.resilience.circuit_breaker"
    ):
        breaker.open()
        breaker.half_open()
        breaker.close()

    assert [record.provider for record in caplog.records] == ["vllm", "vllm", "vllm"]
    assert [(record.from_state, record.to_state) for record in caplog.records] == [
        ("closed", "open"),
        ("open", "half-open"),
        ("half-open", "closed"),
    ]
    assert "Exception" not in caplog.text
