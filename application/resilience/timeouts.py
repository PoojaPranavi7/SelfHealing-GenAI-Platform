import asyncio
from collections.abc import Awaitable
from typing import TypeVar

from application.providers.base import ProviderTimeoutError

T = TypeVar("T")


async def run_with_timeout(coro: Awaitable[T], timeout_s: float) -> T:
    """Await a coroutine until ``timeout_s``, then raise ``ProviderTimeoutError``."""

    try:
        return await asyncio.wait_for(coro, timeout_s)
    except TimeoutError as exc:
        raise ProviderTimeoutError("timeout") from exc
