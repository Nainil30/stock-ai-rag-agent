"""Runtime configuration: environment (pydantic-settings) plus YAML files in ``config/``.

Secrets come only from the environment / ``.env`` (P7). YAML files hold non-secret settings.
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Profile(StrEnum):
    """Runtime modes (SPEC §2.2)."""

    PERSONAL = "personal"
    FORWARD_TEST = "forward_test"
    BACKTEST = "backtest"
    DEMO = "demo"


class Settings(BaseSettings):
    """Process settings read from environment variables and ``.env``."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    stock_agent_profile: Profile = Profile.PERSONAL
    data_dir: Path = Path("./data")
    config_dir: Path = Path("./config")

    anthropic_api_key: SecretStr | None = None
    model_fast: str = "claude-haiku-5-5"
    model_balanced: str = "claude-sonnet-5-5"
    model_deep: str = "claude-opus-5-5"

    sec_user_agent: str | None = None
    fred_api_key: SecretStr | None = None

    langfuse_public_key: SecretStr | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_host: str = "http://localhost:3000"

    llm_provider: Literal["ollama", "anthropic", "fake"] = "ollama"
    ollama_host: str = "http://localhost:11434"

    api_token: SecretStr | None = None
    llm_max_usd_per_run: float = Field(default=0.50, ge=0)

    @field_validator(
        "anthropic_api_key",
        "fred_api_key",
        "langfuse_public_key",
        "langfuse_secret_key",
        "api_token",
        "sec_user_agent",
        mode="before",
    )
    @classmethod
    def _blank_is_none(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @property
    def effective_llm_provider(self) -> str:
        """Demo always uses the deterministic FakeLLM (no keys, no local model needed)."""
        return "fake" if self.profile is Profile.DEMO else self.llm_provider

    @property
    def profile(self) -> Profile:
        return self.stock_agent_profile

    @property
    def tracing_enabled(self) -> bool:
        return self.langfuse_public_key is not None and self.langfuse_secret_key is not None

    def missing_for_live(self) -> list[str]:
        """Env vars a live profile needs that are not set (demo/backtest need none)."""
        if self.profile in (Profile.DEMO, Profile.BACKTEST):
            return []
        required: dict[str, object] = {"SEC_USER_AGENT": self.sec_user_agent}
        if self.llm_provider == "anthropic":
            required["ANTHROPIC_API_KEY"] = self.anthropic_api_key
        return [name for name, value in required.items() if value is None]


class TaxConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    short_term_rate: float = Field(ge=0, le=1)
    long_term_rate: float = Field(ge=0, le=1)
    ordinary_loss_offset_cap: float = Field(ge=0)


class ProfileApproval(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    auto_approve: list[Literal["all"] | str] = Field(default_factory=list)

    @property
    def approves_all(self) -> bool:
        return "all" in self.auto_approve


class PortfolioConfig(BaseModel):
    """``config/portfolio.yaml`` (SPEC §6.2)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    base_currency: Literal["USD"]
    index_fund: str
    benchmark: str
    starting_cash: float = Field(ge=0)
    monthly_deposit: float = Field(ge=0)
    slippage_bps: float = Field(ge=0)
    fractional_decimals: int = Field(ge=0, le=9)
    min_order_usd: float = Field(ge=0)
    intent_ttl_days: int = Field(gt=0)
    defer_max_trading_days: int = Field(gt=0)
    tax: TaxConfig
    profiles: dict[Profile, ProfileApproval]

    @field_validator("profiles")
    @classmethod
    def _all_profiles_present(
        cls, value: dict[Profile, ProfileApproval]
    ) -> dict[Profile, ProfileApproval]:
        missing = set(Profile) - set(value)
        if missing:
            raise ValueError(f"profiles missing: {sorted(p.value for p in missing)}")
        return value


class Watchlist(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    tickers: list[str]

    @field_validator("tickers")
    @classmethod
    def _normalise(cls, value: list[str]) -> list[str]:
        tickers = [t.strip().upper() for t in value]
        if len(set(tickers)) != len(tickers):
            raise ValueError("duplicate tickers in watchlist")
        return tickers


def load_yaml(path: Path) -> Any:
    """Read a YAML file with the safe loader."""
    with path.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def load_portfolio(config_dir: Path) -> PortfolioConfig:
    return PortfolioConfig.model_validate(load_yaml(config_dir / "portfolio.yaml"))


def load_watchlist(config_dir: Path) -> Watchlist:
    return Watchlist.model_validate(load_yaml(config_dir / "watchlist.yaml"))


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide settings. Tests construct ``Settings`` directly instead."""
    return Settings()
