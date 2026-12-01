from typing import Literal

from pydantic import BaseModel


class GenerationRequest(BaseModel):
    """One text-generation call sent to a provider."""

    prompt: str
    max_tokens: int = 512
    temperature: float = 0.7
    model: str
    request_id: str = ""
    metadata: dict[str, str] = {}


class GenerationResponse(BaseModel):
    """Text returned by a provider, with usage and timing."""

    text: str
    input_tokens: int
    output_tokens: int
    provider: str
    model: str
    latency_ms: float
    finish_reason: Literal["stop", "length", "error", "filtered"]


class ProviderHealth(BaseModel):
    """Point-in-time view of whether a provider can accept traffic."""

    healthy: bool
    latency_ms: float | None = None
    detail: str | None = None
