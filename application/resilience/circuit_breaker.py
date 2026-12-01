import logging

from pybreaker import CircuitBreaker, CircuitBreakerListener, CircuitBreakerState

logger = logging.getLogger(__name__)


class _StateTransitionLogger(CircuitBreakerListener):
    """Log circuit state changes with the provider name and no exception text."""

    def state_change(
        self,
        cb: CircuitBreaker,
        old_state: CircuitBreakerState | None,
        new_state: CircuitBreakerState,
    ) -> None:
        previous = old_state.name if old_state is not None else "none"
        current = new_state.name
        provider = cb.name or ""
        logger.warning(
            "circuit_breaker provider=%s from=%s to=%s",
            provider,
            previous,
            current,
            extra={"provider": provider, "from_state": previous, "to_state": current},
        )


def make_breaker(
    name: str,
    fail_max: int = 5,
    reset_timeout_s: float = 30.0,
) -> CircuitBreaker:
    """Build a named breaker that logs closed, open, and half-open transitions."""

    return CircuitBreaker(
        fail_max=fail_max,
        reset_timeout=reset_timeout_s,
        name=name,
        listeners=[_StateTransitionLogger()],
    )
