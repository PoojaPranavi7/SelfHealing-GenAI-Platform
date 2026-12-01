import pytest

from recovery.workflows.scale_up_on_queue import (
    current_replicas,
    next_replicas,
    sustained_above,
)


def test_next_replicas_adds_one_under_the_cap() -> None:
    assert next_replicas(2, 4, True) == 3


def test_next_replicas_does_nothing_at_the_cap() -> None:
    assert next_replicas(4, 4, True) is None
    assert next_replicas(5, 4, True) is None


def test_next_replicas_does_nothing_when_the_queue_is_not_sustained() -> None:
    assert next_replicas(1, 4, False) is None


def test_current_replicas_prefers_the_spec() -> None:
    assert current_replicas(2, 7) == 2
    assert current_replicas(None, 7) == 7
    assert current_replicas(None, None) == 0


def test_sustained_above_requires_a_series() -> None:
    assert sustained_above({"status": "success", "data": {"result": []}}) is False
    assert (
        sustained_above(
            {"status": "success", "data": {"result": [{"value": [0, "3"]}]}}
        )
        is True
    )


def test_sustained_above_rejects_a_failed_query() -> None:
    with pytest.raises(RuntimeError):
        sustained_above({"status": "error", "data": {"result": []}})
