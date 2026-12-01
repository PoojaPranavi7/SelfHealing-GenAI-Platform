from pathlib import Path

import pytest
from pydantic import ValidationError

from application.config import (
    MissingSecretError,
    Settings,
    default_pricing_path,
    get_settings,
    read_secret,
)


def test_settings_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("application.config._VAULT_DIR", Path("/absent-vault-secrets"))
    monkeypatch.delenv("GENAI_ENVIRONMENT", raising=False)
    monkeypatch.delenv("GENAI_LOG_LEVEL", raising=False)
    monkeypatch.delenv("GENAI_REQUEST_TIMEOUT_S", raising=False)
    monkeypatch.delenv("GENAI_REDIS_URL", raising=False)
    monkeypatch.delenv("GENAI_RATE_LIMIT_PER_KEY_PER_MINUTE", raising=False)
    monkeypatch.delenv("GENAI_RATE_LIMIT_PER_IP_PER_MINUTE", raising=False)
    monkeypatch.delenv("GENAI_PRICING_PATH", raising=False)
    monkeypatch.delenv("GENAI_MOCK_PROVIDER_CHAIN", raising=False)

    settings = Settings()

    assert settings.environment == "dev"
    assert settings.log_level == "INFO"
    assert settings.request_timeout_s == 30.0
    assert settings.redis_url == "redis://localhost:6379/0"
    assert settings.rate_limit_per_key_per_minute == 60
    assert settings.rate_limit_per_ip_per_minute == 30
    assert settings.pricing_path == default_pricing_path()
    assert settings.mock_provider_chain == "mock:healthy"


def test_settings_read_genai_env_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("application.config._VAULT_DIR", Path("/absent-vault-secrets"))
    monkeypatch.setenv("GENAI_ENVIRONMENT", "prod")
    monkeypatch.setenv("GENAI_VERTEX", "vertex")
    monkeypatch.setenv("GENAI_POSTGRES", "postgres")
    monkeypatch.setenv("GENAI_PAGERDUTY", "pagerduty")
    monkeypatch.setenv("GENAI_LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("GENAI_REQUEST_TIMEOUT_S", "5.5")
    monkeypatch.setenv("GENAI_REDIS_URL", "redis://cache:6379/1")
    monkeypatch.setenv("GENAI_RATE_LIMIT_PER_KEY_PER_MINUTE", "120")
    monkeypatch.setenv("GENAI_RATE_LIMIT_PER_IP_PER_MINUTE", "15")
    monkeypatch.setenv("GENAI_PRICING_PATH", "/tmp/pricing.yaml")
    monkeypatch.setenv("GENAI_MOCK_PROVIDER_CHAIN", "primary:healthy,backup:slow")

    settings = Settings()

    assert settings.environment == "prod"
    assert settings.log_level == "DEBUG"
    assert settings.request_timeout_s == 5.5
    assert settings.redis_url == "redis://cache:6379/1"
    assert settings.rate_limit_per_key_per_minute == 120
    assert settings.rate_limit_per_ip_per_minute == 15
    assert settings.pricing_path == Path("/tmp/pricing.yaml")
    assert settings.mock_provider_chain == "primary:healthy,backup:slow"


def test_settings_reject_unknown_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GENAI_ENVIRONMENT", "qa")

    with pytest.raises(ValidationError):
        Settings()


def test_get_settings_is_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    get_settings.cache_clear()
    monkeypatch.setattr("application.config._VAULT_DIR", Path("/absent-vault-secrets"))
    monkeypatch.setenv("GENAI_ENVIRONMENT", "staging")
    monkeypatch.setenv("GENAI_VERTEX", "vertex")
    monkeypatch.setenv("GENAI_POSTGRES", "postgres")
    monkeypatch.setenv("GENAI_REDIS_URL", "redis://localhost:6379/0")
    monkeypatch.setenv("GENAI_PAGERDUTY", "pagerduty")

    first = get_settings()
    monkeypatch.setenv("GENAI_ENVIRONMENT", "prod")
    second = get_settings()

    assert first is second
    assert second.environment == "staging"
    get_settings.cache_clear()


def test_vault_file_beats_the_env_var(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("application.config._VAULT_DIR", tmp_path)
    (tmp_path / "vertex.json").write_text('{"source":"file"}\n')
    monkeypatch.setenv("GENAI_VERTEX", "from-env")

    assert read_secret("vertex.json", environment="prod") == '{"source":"file"}'


def test_secret_falls_back_to_the_env_var(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("application.config._VAULT_DIR", tmp_path)
    monkeypatch.setenv("GENAI_POSTGRES", "from-env")

    assert read_secret("postgres.json", environment="prod") == "from-env"


def test_non_dev_rejects_a_missing_secret(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("application.config._VAULT_DIR", tmp_path)
    monkeypatch.delenv("GENAI_PAGERDUTY", raising=False)

    with pytest.raises(MissingSecretError):
        read_secret("pagerduty.json", environment="staging")


def test_dev_allows_a_missing_secret(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("application.config._VAULT_DIR", tmp_path)
    monkeypatch.delenv("GENAI_VERTEX", raising=False)

    assert read_secret("vertex.json", environment="dev") is None


def test_redis_url_file_replaces_the_env_var(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("application.config._VAULT_DIR", tmp_path)
    (tmp_path / "redis.json").write_text("rediss://cache:6379/1\n")
    for name in ("vertex.json", "postgres.json", "pagerduty.json"):
        (tmp_path / name).write_text("{}\n")
    monkeypatch.setenv("GENAI_ENVIRONMENT", "prod")
    monkeypatch.setenv("GENAI_REDIS_URL", "redis://localhost:6379/0")

    settings = Settings()

    assert settings.redis_url == "rediss://cache:6379/1"
