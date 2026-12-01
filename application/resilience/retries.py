import logging
from collections.abc import Awaitable, Callable
from typing import ParamSpec, TypeVar

from tenacity import (
    AsyncRetrying,
    RetryCallState,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential_jitter,
)

from application.providers.base import (
    ProviderError,
    ProviderRateLimitError,
    ProviderTimeoutError,
)

P = ParamSpec("P")
R = TypeVar("R")

logger = logging.getLogger(__name__)


def with_retries(
    fn: Callable[P, Awaitable[R]],
    *,
    max_attempts: int = 3,
    initial_backoff_s: float = 0.2,
    max_backoff_s: float = 2.0,
    retryable: tuple[type[Exception], ...] = (ProviderError, ProviderTimeoutError),
) -> Callable[P, Awaitable[R]]:
    """Retry an async call with capped exponential jitter.

    ``ProviderRateLimitError`` is never retried. After the last attempt the
    original exception is raised again.
    """

    async def wrapped(*args: P.args, **kwargs: P.kwargs) -> R:
        retrying = AsyncRetrying(
            stop=stop_after_attempt(max_attempts),
            wait=wait_exponential_jitter(
                initial=initial_backoff_s,
                max=max_backoff_s,
            ),
            retry=retry_if_exception(lambda exc: _is_retryable(exc, retryable)),
            before_sleep=_log_retry,
            reraise=True,
        )
        return await retrying(fn, *args, **kwargs)

    return wrapped


def _is_retryable(
    exc: BaseException,
    retryable: tuple[type[Exception], ...],
) -> bool:
    if isinstance(exc, ProviderRateLimitError):
        return False
    return isinstance(exc, retryable)


def _log_retry(retry_state: RetryCallState) -> None:
    outcome = retry_state.outcome
    exc = outcome.exception() if outcome is not None else None
    exception_class = type(exc).__name__ if exc is not None else "Exception"
    attempt = retry_state.attempt_number
    logger.warning(
        "retry attempt=%s exception_class=%s",
        attempt,
        exception_class,
        extra={"attempt": attempt, "exception_class": exception_class},
    )
