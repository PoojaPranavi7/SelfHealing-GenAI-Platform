from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, Header, Request
from fastapi.responses import JSONResponse

from application.cost_calculator.pricing import PricingNotConfiguredError
from application.gateway.service import GatewayResponse, GatewayService
from application.model_router.router import AllProvidersFailedError
from application.providers.types import GenerationRequest

router = APIRouter()


def get_gateway(request: Request) -> GatewayService:
    """Return the gateway constructed during application startup."""

    gateway: GatewayService = request.app.state.gateway
    return gateway


@router.post("/v1/generate", response_model=GatewayResponse)
async def generate(
    body: GenerationRequest,
    gateway: Annotated[GatewayService, Depends(get_gateway)],
    x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
) -> GatewayResponse:
    """Generate one completion. ``X-API-Key`` labels the caller and is not checked."""

    return await gateway.handle(body, x_api_key or "")


async def all_providers_failed(request: Request, exc: Exception) -> JSONResponse:
    """503 when every provider in the static order failed."""

    if not isinstance(exc, AllProvidersFailedError):
        raise exc
    return JSONResponse(
        status_code=503,
        content={
            "detail": {
                "message": str(exc),
                "attempts": exc.attempts,
            }
        },
    )


async def pricing_not_configured(request: Request, exc: Exception) -> JSONResponse:
    """500 when the serving provider and model have no price in the pricing file."""

    if not isinstance(exc, PricingNotConfiguredError):
        raise exc
    return JSONResponse(status_code=500, content={"detail": str(exc)})


def register_generate_api(app: FastAPI) -> None:
    """Mount ``POST /v1/generate`` and the gateway's HTTP error mapping."""

    app.include_router(router)
    app.add_exception_handler(AllProvidersFailedError, all_providers_failed)
    app.add_exception_handler(PricingNotConfiguredError, pricing_not_configured)
