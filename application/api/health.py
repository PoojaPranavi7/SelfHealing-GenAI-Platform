from collections.abc import Callable

from fastapi import APIRouter, Response, status

from application.api.schemas import HealthResponse

ReadinessCheck = Callable[[], bool]

_readiness_checks: dict[str, ReadinessCheck] = {}

liveness_router = APIRouter()
readiness_router = APIRouter()


def register_readiness_check(name: str, check: ReadinessCheck) -> None:
    """Register a named readiness check consulted by /readyz on each request."""

    _readiness_checks[name] = check


def clear_readiness_checks() -> None:
    """Remove every registered readiness check."""

    _readiness_checks.clear()


@liveness_router.get(
    "/healthz",
    response_model=HealthResponse,
    response_model_exclude_none=True,
)
async def healthz() -> HealthResponse:
    """Report that the process is alive."""

    return HealthResponse(status="ok")


@readiness_router.get(
    "/readyz",
    response_model=HealthResponse,
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": HealthResponse}},
)
async def readyz(response: Response) -> HealthResponse:
    """Report readiness. Any check that returns False yields HTTP 503."""

    checks = {name: check() for name, check in _readiness_checks.items()}
    ready = all(checks.values())
    response.status_code = (
        status.HTTP_200_OK if ready else status.HTTP_503_SERVICE_UNAVAILABLE
    )
    return HealthResponse(
        status="ok" if ready else "unavailable",
        checks=checks,
    )
