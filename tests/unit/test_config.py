from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from stock_agent.config import (
    PortfolioConfig,
    Profile,
    Settings,
    load_portfolio,
    load_watchlist,
    load_yaml,
)


def test_portfolio_yaml_is_valid(config_dir: Path) -> None:
    portfolio = load_portfolio(config_dir)
    assert portfolio.index_fund == "VOO"
    assert portfolio.profiles[Profile.BACKTEST].approves_all
    assert not portfolio.profiles[Profile.PERSONAL].approves_all


def test_portfolio_requires_every_profile(config_dir: Path) -> None:
    raw = load_yaml(config_dir / "portfolio.yaml")
    del raw["profiles"]["demo"]
    with pytest.raises(ValidationError, match="profiles missing"):
        PortfolioConfig.model_validate(raw)


def test_portfolio_rejects_unknown_keys(config_dir: Path) -> None:
    raw = load_yaml(config_dir / "portfolio.yaml")
    raw["leverage"] = 2
    with pytest.raises(ValidationError):
        PortfolioConfig.model_validate(raw)


def test_watchlist_normalises(config_dir: Path) -> None:
    assert load_watchlist(config_dir).tickers == ["AAPL", "MSFT", "JPM", "JNJ", "COST"]


def test_settings_defaults_have_no_secrets() -> None:
    settings = Settings()
    assert settings.profile is Profile.PERSONAL
    assert settings.anthropic_api_key is None
    assert not settings.tracing_enabled


def test_blank_env_values_are_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "  ")
    assert Settings().anthropic_api_key is None


def test_live_profile_reports_missing_env() -> None:
    assert Settings().missing_for_live() == ["SEC_USER_AGENT"]
    assert Settings(llm_provider="anthropic").missing_for_live() == [
        "SEC_USER_AGENT",
        "ANTHROPIC_API_KEY",
    ]
    assert Settings(stock_agent_profile=Profile.DEMO).missing_for_live() == []
