from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from stock_agent import __version__
from stock_agent.cli import app

runner = CliRunner()


def test_version() -> None:
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert __version__ in result.stdout


def test_init_demo_needs_no_keys(config_dir: Path, tmp_path: Path) -> None:
    result = runner.invoke(app, ["init", "--profile", "demo", "--config-dir", str(config_dir)])
    assert result.exit_code == 0, result.stdout
    assert "ok" in result.stdout
    assert not (tmp_path / "data").exists()  # demo uses an ephemeral directory


def test_init_personal_reports_missing_keys(config_dir: Path) -> None:
    result = runner.invoke(app, ["init", "--profile", "personal", "--config-dir", str(config_dir)])
    assert result.exit_code == 1
    assert "ANTHROPIC_API_KEY" in result.stdout
