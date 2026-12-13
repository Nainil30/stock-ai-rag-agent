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

    telegram_bot_token: SecretStr | None = None
    telegram_chat_id: str | None = None
    show_amounts: bool = True  # False = privacy mode for demos / screen sharing

    api_token: SecretStr | None = None
    llm_max_usd_per_run: float = Field(default=0.50, ge=0)

    @field_validator(
        "anthropic_api_key",
        "fred_api_key",
        "langfuse_public_key",
        "langfuse_secret_key",
        "api_token",
        "sec_user_agent",
        "telegram_bot_token",
        "telegram_chat_id",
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
        required: dict[str, object] = {}  # SEC is optional: free yfinance statements by default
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
    return PortfolioConfig.model_validate(load_yaml(config_path(config_dir, "portfolio.yaml")))


def load_watchlist(config_dir: Path) -> Watchlist:
    return Watchlist.model_validate(load_yaml(config_path(config_dir, "watchlist.yaml")))


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide settings. Tests construct ``Settings`` directly instead."""
    return Settings()


# ----------------------------------------------------------------------------- private overlay
LOCAL_DIRNAME = "local"
PERSONAL_FILES = (
    "portfolio.yaml",
    "watchlist.yaml",
    "targets.yaml",
    "rules.md",
    "rules.yaml",
    "rules_changelog.md",
    "models.yaml",
)


_IGNORE_LOCAL = False


def isolate_from_private_config(enabled: bool) -> None:
    """The demo profile never reads ``config/local/`` (your real watchlist, rules, targets)."""
    global _IGNORE_LOCAL  # noqa: PLW0603 - process-wide switch set by build_runtime
    _IGNORE_LOCAL = enabled


def config_path(config_dir: Path, name: str) -> Path:
    """``config/local/<name>`` (gitignored, yours) if it exists, else the committed template."""
    local = config_dir / LOCAL_DIRNAME / name
    return local if local.exists() and not _IGNORE_LOCAL else config_dir / name


def local_config_path(config_dir: Path, name: str) -> Path:
    """Where personal edits are written: always the gitignored ``config/local/`` overlay."""
    d = config_dir / LOCAL_DIRNAME
    d.mkdir(parents=True, exist_ok=True)
    return d / name


def ensure_local_config(config_dir: Path) -> list[str]:
    """Copy the committed templates into ``config/local/`` once, so edits never touch git."""
    import shutil  # noqa: PLC0415

    created = []
    for name in PERSONAL_FILES:
        src, dst = config_dir / name, config_dir / LOCAL_DIRNAME / name
        if src.exists() and not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            created.append(name)
    return created
