from typing import Literal

from pydantic import BaseModel


class HealthResponse(BaseModel):
    """Liveness and readiness payload."""

    status: Literal["ok", "degraded", "unavailable"]
    checks: dict[str, bool] | None = None
