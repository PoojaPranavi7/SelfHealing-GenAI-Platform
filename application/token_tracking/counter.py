import sqlite3
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Protocol

TOKEN_COUNTER_TTL_SECONDS = 35 * 24 * 60 * 60

SQLITE_USAGE_EVENTS_DDL = """
CREATE TABLE IF NOT EXISTS usage_events (
    id INTEGER PRIMARY KEY,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    api_key TEXT NOT NULL,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    cost_usd TEXT NOT NULL,
    recorded_at TEXT NOT NULL
)
"""

_INSERT_USAGE_EVENT = """
INSERT INTO usage_events (
    provider,
    model,
    api_key,
    input_tokens,
    output_tokens,
    cost_usd,
    recorded_at
) VALUES (?, ?, ?, ?, ?, ?, ?)
"""


class TokenCountRedis(Protocol):
    """Redis commands the daily token counter uses."""

    def incrby(self, name: str, amount: int = 1) -> Awaitable[int]: ...

    def expire(
        self,
        name: str,
        time: int,
        nx: bool = False,
        xx: bool = False,
        gt: bool = False,
        lt: bool = False,
    ) -> Awaitable[bool]: ...


class UsageEventWriter(Protocol):
    """Inserts one observability row into usage_events."""

    async def insert_usage_event(
        self,
        *,
        provider: str,
        model: str,
        api_key: str,
        input_tokens: int,
        output_tokens: int,
        cost_usd: Decimal,
        recorded_at: datetime,
    ) -> None: ...


class SqliteUsageEventWriter:
    """usage_events writer for an in-memory SQLite stand-in of Postgres."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    async def insert_usage_event(
        self,
        *,
        provider: str,
        model: str,
        api_key: str,
        input_tokens: int,
        output_tokens: int,
        cost_usd: Decimal,
        recorded_at: datetime,
    ) -> None:
        self._connection.execute(
            _INSERT_USAGE_EVENT,
            (
                provider,
                model,
                api_key,
                input_tokens,
                output_tokens,
                format(cost_usd, "f"),
                recorded_at.isoformat(),
            ),
        )
        self._connection.commit()


class TokenCounter:
    """Record token totals in Redis and one usage_events row per call."""

    def __init__(
        self,
        redis: TokenCountRedis,
        usage: UsageEventWriter,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._redis = redis
        self._usage = usage
        self._clock = clock or (lambda: datetime.now(UTC))

    async def record(
        self,
        provider: str,
        model: str,
        api_key: str,
        input_tokens: int,
        output_tokens: int,
        cost_usd: Decimal,
    ) -> None:
        """Increment the UTC-day token counter and append a usage row."""

        recorded_at = self._recorded_at()
        day = recorded_at.date().isoformat()
        key = f"tokens:{provider}:{model}:{day}"
        await self._redis.incrby(key, input_tokens + output_tokens)
        await self._redis.expire(key, TOKEN_COUNTER_TTL_SECONDS, nx=True)
        await self._usage.insert_usage_event(
            provider=provider,
            model=model,
            api_key=api_key,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=cost_usd,
            recorded_at=recorded_at,
        )

    def _recorded_at(self) -> datetime:
        current = self._clock()
        if current.tzinfo is None or current.utcoffset() is None:
            raise ValueError("usage clock must be timezone-aware")
        return current.astimezone(UTC)
