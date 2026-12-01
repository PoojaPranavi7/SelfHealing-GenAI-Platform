import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def default_pricing_path() -> Path:
    """Return the repo pricing file, independent of the process working directory."""

    return Path(__file__).resolve().parents[1] / "config" / "pricing.yaml"


_VAULT_DIR = Path("/vault/secrets")
# File name under /vault/secrets, then the env var used when that file is absent.
_SECRET_ENV = {
    "vertex.json": "GENAI_VERTEX",
    "postgres.json": "GENAI_POSTGRES",
    "redis.json": "GENAI_REDIS_URL",
    "pagerduty.json": "GENAI_PAGERDUTY",
}


class MissingSecretError(RuntimeError):
    """A required secret is absent from /vault/secrets and from the environment."""


def read_secret(name: str, *, environment: str) -> str | None:
    """Return the Vault file for ``name``, or the env var, or raise outside dev.

    Each call reads the file again so a re-rendered secret is picked up.
    """

    env_var = _SECRET_ENV.get(name)
    if env_var is None:
        raise ValueError(f"unknown secret {name}")
    path = _VAULT_DIR / name
    if path.is_file():
        text = path.read_text().strip()
        if text:
            return text
    env_value = os.environ.get(env_var)
    if env_value:
        return env_value
    if environment != "dev":
        raise MissingSecretError(f"{name} is missing from {path} and {env_var}")
    return None


class Settings(BaseSettings):
    """Process settings loaded from the environment with the GENAI_ prefix."""

    model_config = SettingsConfigDict(env_prefix="GENAI_")

    environment: Literal["dev", "staging", "prod"] = "dev"
    log_level: str = "INFO"
    request_timeout_s: float = 30.0
    redis_url: str = "redis://localhost:6379/0"
    rate_limit_per_key_per_minute: int = 60
    rate_limit_per_ip_per_minute: int = 30
    pricing_path: Path = Field(default_factory=default_pricing_path)
    # Comma-separated name:failure_mode. Modes: healthy, always_fail, slow, rate_limit.
    mock_provider_chain: str = "mock:healthy"

    @model_validator(mode="after")
    def require_runtime_secrets(self) -> "Settings":
        for name in _SECRET_ENV:
            value = read_secret(name, environment=self.environment)
            if (
                name == "redis.json"
                and value is not None
                and value.startswith(("redis://", "rediss://"))
            ):
                self.redis_url = value
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process settings, cached for the lifetime of the process."""

    return Settings()
