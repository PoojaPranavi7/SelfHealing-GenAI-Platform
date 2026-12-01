from abc import ABC, abstractmethod

from application.observability.metrics import provider_boundary
from application.observability.tracing import observe_generation, provider_status
from application.providers.types import (
    GenerationRequest,
    GenerationResponse,
    ProviderHealth,
)


class ProviderError(Exception):
    """Raised when a provider cannot complete a generation."""


class ProviderRateLimitError(ProviderError):
    """Raised when a provider rejects a request because a rate limit was hit."""


class ProviderTimeoutError(ProviderError):
    """Raised when a provider does not respond before its deadline."""


class BaseProvider(ABC):
    """Async text-generation provider."""

    name: str

    async def generate(self, request: GenerationRequest) -> GenerationResponse:
        """Generate a completion, then record a span and metrics. The prompt is not recorded."""

        return await observe_generation(
            span_name="BaseProvider.generate",
            request=request,
            provider=self.name,
            boundary=provider_boundary(),
            call=lambda: self._generate(request),
            status_for=provider_status,
        )

    @abstractmethod
    async def _generate(self, request: GenerationRequest) -> GenerationResponse:
        """Generate a completion for the request."""

        raise NotImplementedError

    @abstractmethod
    async def health(self) -> ProviderHealth:
        """Report whether the provider can accept traffic."""

        raise NotImplementedError

    async def health_check(self) -> ProviderHealth:
        """Report health for the background poller. Providers may override this."""

        return await self.health()
