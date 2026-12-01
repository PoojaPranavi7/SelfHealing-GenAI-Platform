import sqlite3
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import fakeredis.aioredis

from application.token_tracking.counter import (
    SQLITE_USAGE_EVENTS_DDL,
    TOKEN_COUNTER_TTL_SECONDS,
    SqliteUsageEventWriter,
    TokenCounter,
)

_MIGRATION = Path(__file__).resolve().parents[2] / "migrations" / "001_usage_events.sql"


def _usage_connection() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.executescript(SQLITE_USAGE_EVENTS_DDL)
    return connection


async def test_record_writes_redis_and_usage_events() -> None:
    recorded_at = datetime(2026, 11, 30, 18, 0, tzinfo=UTC)
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    connection = _usage_connection()
    counter = TokenCounter(
        redis,
        SqliteUsageEventWriter(connection),
        clock=lambda: recorded_at,
    )

    await counter.record("vllm", "demo", "caller-1", 1500, 2500, Decimal("0.023"))
    await counter.record("vllm", "demo", "caller-1", 500, 500, Decimal("0.004"))

    key = "tokens:vllm:demo:2026-11-30"
    assert await redis.get(key) == "5000"
    ttl = await redis.ttl(key)
    assert ttl == TOKEN_COUNTER_TTL_SECONDS
    assert TOKEN_COUNTER_TTL_SECONDS == 35 * 24 * 60 * 60

    rows = connection.execute(
        """
        SELECT provider, model, api_key, input_tokens, output_tokens, cost_usd, recorded_at
        FROM usage_events
        ORDER BY id
        """
    ).fetchall()
    assert [tuple(row) for row in rows] == [
        ("vllm", "demo", "caller-1", 1500, 2500, "0.023", recorded_at.isoformat()),
        ("vllm", "demo", "caller-1", 500, 500, "0.004", recorded_at.isoformat()),
    ]
    migration = _MIGRATION.read_text(encoding="utf-8")
    for column in (
        "provider",
        "model",
        "api_key",
        "input_tokens",
        "output_tokens",
        "cost_usd",
        "recorded_at",
    ):
        assert column in migration
