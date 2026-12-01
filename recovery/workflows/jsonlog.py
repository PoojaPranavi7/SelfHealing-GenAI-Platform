"""One JSON object per line on stdout."""

import json
import sys
from datetime import UTC, datetime
from typing import Any


def log_event(level: str, event: str, **fields: Any) -> None:
    """Write one structured record. Values must already be JSON-safe."""

    record = {
        "timestamp": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "level": level,
        "event": event,
        **fields,
    }
    sys.stdout.write(json.dumps(record) + "\n")
    sys.stdout.flush()
