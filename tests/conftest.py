from __future__ import annotations

from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def config_dir() -> Path:
    return REPO_ROOT / "config"


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Tests never see the developer's real env or .env (P5: offline, no keys)."""
    for name in (
        "STOCK_AGENT_PROFILE",
        "DATA_DIR",
        "CONFIG_DIR",
        "ANTHROPIC_API_KEY",
        "SEC_USER_AGENT",
        "FRED_API_KEY",
        "LANGFUSE_PUBLIC_KEY",
        "LANGFUSE_SECRET_KEY",
        "API_TOKEN",
        "LLM_PROVIDER",
        "OLLAMA_HOST",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
