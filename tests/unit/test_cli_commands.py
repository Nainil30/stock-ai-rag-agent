"""CLI commands end to end on the offline demo profile (fixtures, FakeLLM, ephemeral ledger)."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from stock_agent.cli import app

runner = CliRunner()


@pytest.fixture(autouse=True)
def demo_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("STOCK_AGENT_DEMO_DIR", str(tmp_path / "demo"))
    monkeypatch.setenv("LLM_PROVIDER", "fake")
    from stock_agent.config import get_settings

    get_settings.cache_clear()


def run(*args: str) -> str:
    res = runner.invoke(app, [*args, "--profile", "demo"] if args[0] != "demo" else list(args))
    assert res.exit_code == 0, res.stdout + str(res.exception)
    return res.stdout


def test_daily_run_status_reports_and_approvals() -> None:
    out = run("run-daily", "--date", "2019-03-08")
    assert "2019-03-08" in out
    assert "NAV" in run("status")
    assert "no pending orders" in run("approvals", "list")
    assert "Weekly summary" in run("report", "weekly", "--date", "2019-03-08")
    assert "R01" in run("rules", "show")
    out = run("intent", "add", "JPM", "250", "--note", "bank")
    assert '"status": "open"' in out
    assert "JPM" in run("intent", "list")


def test_intent_outside_watchlist_fails() -> None:
    res = runner.invoke(app, ["intent", "add", "NVDA", "100", "--profile", "demo"])
    assert res.exit_code == 1 and "watchlist" in res.stdout


def test_rules_compile_reproduces_yaml_with_fake_llm() -> None:
    assert "no changes" in run("rules", "compile", "--yes")


def test_research_memo_fails_closed_without_facts() -> None:
    out = run("research", "AAPL", "--as-of", "2019-06-03")
    assert '"no_thesis": true' in out


def test_data_quality_on_fixtures() -> None:
    assert "0 issue(s)" in run("data", "quality")


def test_backtest_command_writes_report() -> None:
    out = run(
        "backtest", "--start", "2019-01-02", "--end", "2019-06-28", "--no-llm", "--reps", "50"
    )
    assert "Headline" in out and "report:" in out


def test_copilot_command_returns_code_verdict() -> None:
    out = run("copilot", "What if the stop loss were 20%?", "--reps", "50")
    assert "verdict:" in out


def test_kb_search_without_index_fails_cleanly() -> None:
    res = runner.invoke(
        app,
        ["kb", "search", "AAPL", "revenue", "--profile", "demo"],
        env={"STOCK_AGENT_KB": "/nonexistent"},
    )
    assert res.exit_code == 1
