from decimal import Decimal
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field


class PricingNotConfiguredError(Exception):
    """The pricing file has no rate for this provider and model."""

    def __init__(self, provider: str, model: str) -> None:
        self.provider = provider
        self.model = model
        super().__init__(f"no price configured for {provider}/{model}")


class ModelPrice(BaseModel):
    """Per-1k-token rates loaded from the versioned pricing file."""

    model_config = ConfigDict(extra="forbid")

    input_per_1k_tokens: Decimal = Field(ge=0)
    output_per_1k_tokens: Decimal = Field(ge=0)


class ProviderPrices(BaseModel):
    """Rates for every model a provider lists in the pricing file."""

    model_config = ConfigDict(extra="forbid")

    models: dict[str, ModelPrice]


class PricingDocument(BaseModel):
    """Top-level pricing file. Prices are not stored in Python."""

    model_config = ConfigDict(extra="forbid")

    providers: dict[str, ProviderPrices]


class PricingTable:
    """Validated view of config/pricing.yaml."""

    def __init__(self, document: PricingDocument) -> None:
        self._document = document

    @classmethod
    def load(cls, path: Path) -> "PricingTable":
        """Load YAML and reject a file that does not match the pricing schema."""

        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
        document = PricingDocument.model_validate(loaded)
        return cls(document)

    def price_for(self, provider: str, model: str) -> ModelPrice:
        """Return the configured rate, or raise when the combo is absent."""

        provider_prices = self._document.providers.get(provider)
        if provider_prices is None or model not in provider_prices.models:
            raise PricingNotConfiguredError(provider, model)
        return provider_prices.models[model]


class CostCalculator:
    """Estimate request cost from the versioned pricing table."""

    def __init__(self, pricing: PricingTable) -> None:
        self._pricing = pricing

    def estimate(
        self,
        provider: str,
        model: str,
        input_tokens: int,
        output_tokens: int,
    ) -> Decimal:
        """Return input and output cost. This estimate is not an invoice."""

        price = self._pricing.price_for(provider, model)
        per_thousand = Decimal(1000)
        return (
            Decimal(input_tokens) * price.input_per_1k_tokens / per_thousand
            + Decimal(output_tokens) * price.output_per_1k_tokens / per_thousand
        )
