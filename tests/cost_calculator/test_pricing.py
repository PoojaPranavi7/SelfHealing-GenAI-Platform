from decimal import Decimal
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from application.cost_calculator.pricing import (
    CostCalculator,
    PricingNotConfiguredError,
    PricingTable,
)

_REPO_ROOT = Path(__file__).resolve().parents[2]
_PRICING_FILE = _REPO_ROOT / "config" / "pricing.yaml"


def test_loads_versioned_pricing_file() -> None:
    table = PricingTable.load(_PRICING_FILE)

    vllm = table.price_for("vllm", "{{MODEL_NAME}}")
    vertex = table.price_for("vertex", "{{MODEL_NAME}}")

    assert vllm.input_per_1k_tokens == Decimal("0.0")
    assert vllm.output_per_1k_tokens == Decimal("0.0")
    assert vertex.input_per_1k_tokens == Decimal("0.0")
    assert vertex.output_per_1k_tokens == Decimal("0.0")


def test_rejects_malformed_yaml(tmp_path: Path) -> None:
    broken = tmp_path / "broken.yaml"
    broken.write_text("providers: [\n", encoding="utf-8")

    with pytest.raises(yaml.YAMLError):
        PricingTable.load(broken)


def test_rejects_yaml_that_does_not_match_the_schema(tmp_path: Path) -> None:
    incomplete = tmp_path / "incomplete.yaml"
    incomplete.write_text(
        """
providers:
  vllm:
    models:
      demo:
        input_per_1k_tokens: 0
""",
        encoding="utf-8",
    )

    with pytest.raises(ValidationError):
        PricingTable.load(incomplete)


def test_estimate_uses_rates_from_the_yaml_file(tmp_path: Path) -> None:
    pricing = tmp_path / "pricing.yaml"
    pricing.write_text(
        """
providers:
  vllm:
    models:
      demo:
        input_per_1k_tokens: "0.002"
        output_per_1k_tokens: "0.008"
""",
        encoding="utf-8",
    )
    calculator = CostCalculator(PricingTable.load(pricing))

    estimate = calculator.estimate("vllm", "demo", 1500, 2500)

    assert estimate == Decimal("0.023")


def test_estimate_raises_for_an_unknown_model(tmp_path: Path) -> None:
    pricing = tmp_path / "pricing.yaml"
    pricing.write_text(
        """
providers:
  vllm:
    models:
      demo:
        input_per_1k_tokens: "0.002"
        output_per_1k_tokens: "0.008"
""",
        encoding="utf-8",
    )
    calculator = CostCalculator(PricingTable.load(pricing))

    with pytest.raises(PricingNotConfiguredError) as unknown_model:
        calculator.estimate("vllm", "missing", 1, 1)
    with pytest.raises(PricingNotConfiguredError) as unknown_provider:
        calculator.estimate("other", "demo", 1, 1)

    assert unknown_model.value.provider == "vllm"
    assert unknown_model.value.model == "missing"
    assert unknown_provider.value.provider == "other"
    assert unknown_provider.value.model == "demo"
