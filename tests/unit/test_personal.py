"""Using it with your own portfolio: private config overlay, holdings import, targets, Telegram."""

from __future__ import annotations

import shutil
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr
from typer.testing import CliRunner

from stock_agent import service
from stock_agent.config import (
    Profile,
    Settings,
    config_path,
    ensure_local_config,
    local_config_path,
)
from stock_agent.notify import commands
from stock_agent.notify.telegram import Telegram, TelegramNotConfigured, redact
from stock_agent.portfolio.importer import HoldingsImportError, parse_holdings
from stock_agent.portfolio.targets import Targets, drift_report
from stock_agent.runtime import PACKAGE_ROOT
from tests.helpers import runtime

EXAMPLE = PACKAGE_ROOT / "examples" / "holdings.example.csv"


@pytest.fixture
def cfg(tmp_path: Path) -> Path:
    d = tmp_path / "config"
    shutil.copytree(PACKAGE_ROOT / "config", d, ignore=shutil.ignore_patterns("local"))
    return d


def test_private_overlay_wins_and_init_copies_templates(cfg: Path) -> None:
    assert config_path(cfg, "watchlist.yaml") == cfg / "watchlist.yaml"
    created = ensure_local_config(cfg)
    assert {"portfolio.yaml", "watchlist.yaml", "targets.yaml", "rules.yaml"} <= set(created)
    assert config_path(cfg, "watchlist.yaml") == cfg / "local" / "watchlist.yaml"
    assert ensure_local_config(cfg) == []  # idempotent, never overwrites your edits
    assert local_config_path(cfg, "rules.yaml").parent.name == "local"
    assert "config/local/" in (PACKAGE_ROOT / ".gitignore").read_text()


def test_holdings_parser_validates_every_row() -> None:
    h = parse_holdings(EXAMPLE.read_text(), date(2026, 1, 1))
    assert [lt.ticker for lt in h.lots] == ["VOO", "MSFT", "AAPL"] and h.cash == 2500
    bad = "ticker,quantity,cost_basis_per_share,acquired_date\nmsft,-1,10,2024-01-01\n$$$,1,1,2024-01-01\nAAPL,1,1,2099-01-01\n"
    with pytest.raises(HoldingsImportError) as e:
        parse_holdings(bad, date(2026, 1, 1))
    assert "line 2" in str(e.value) and "line 3" in str(e.value) and "future" in str(e.value)
    with pytest.raises(HoldingsImportError, match="missing columns"):
        parse_holdings("ticker,qty\nAAPL,1\n", date(2026, 1, 1))


def test_import_into_personal_ledger_and_targets(tmp_path: Path) -> None:
    rt = runtime(tmp_path, Profile.PERSONAL)
    out = service.import_holdings(rt, EXAMPLE)
    assert out["lots_added"] == 3 and out["cash"] == 2500
    st = service.state(rt)
    assert {lt.source_rule for lt in st.open_lots()} == {"IMPORT"}
    rows = {r["ticker"]: r for r in service.targets_report(rt)["rows"]}
    assert rows["JPM"]["current"] == 0 and rows["JPM"]["action"] == "hold"  # exactly on the 5% band
    local_config_path(rt.config_dir, "targets.yaml").write_text(
        "cash_target: 0.1\nband: 0.01\ntargets: {VOO: 0.5, JPM: 0.05, COST: 0.05}\n"
    )
    rows = {r["ticker"]: r for r in service.targets_report(rt)["rows"]}
    assert rows["JPM"]["action"] == "buy" and rows["COST"]["action"] == "buy"
    intents = service.propose_target_intents(rt)
    assert {i["ticker"] for i in intents if "error" not in i} >= {"JPM", "COST"}
    with pytest.raises(service.ServiceError, match="not found"):
        service.import_holdings(rt, tmp_path / "nope.csv", replace=True)


def test_drift_math() -> None:
    t = Targets(cash_target=0.1, band=0.05, targets={"A": 0.5, "B": 0.4})
    rows = {r.ticker: r for r in drift_report({"A": 700.0, "B": 200.0}, 100.0, t)}
    assert rows["A"].action == "sell" and rows["A"].amount == pytest.approx(200)
    assert rows["B"].action == "buy" and rows["B"].amount == pytest.approx(200)
    with pytest.raises(ValueError, match="sum"):
        Targets(targets={"A": 0.8, "B": 0.4})


class FakeHTTP:
    def __init__(self, updates: list[dict[str, Any]] | None = None) -> None:
        self.sent: list[dict[str, Any]] = []
        self.updates = updates or []

    def post(self, url: str, json: dict[str, Any], timeout: int) -> Any:
        assert url.startswith("https://api.telegram.org/bot")
        method = url.rsplit("/", 1)[1]

        class R:
            def __init__(self, result: Any) -> None:
                self.result = result

            def json(self) -> Any:
                return {"ok": True, "result": self.result}

        if method == "sendMessage":
            self.sent.append(json)
            return R({})
        batch, self.updates = self.updates, []
        return R(batch)


def _settings(**kw: Any) -> Settings:
    return Settings(telegram_bot_token=SecretStr("123:abc"), telegram_chat_id="42", **kw)


def test_telegram_requires_config_and_redacts() -> None:
    with pytest.raises(TelegramNotConfigured):
        Telegram(Settings())
    assert redact("NAV $12,345.67 up", show_amounts=False) == "NAV $••• up"
    http = FakeHTTP()
    Telegram(_settings(show_amounts=False), session=http).send("cash $500")
    assert http.sent[0]["text"] == "cash $•••" and http.sent[0]["chat_id"] == "42"


def test_telegram_only_answers_your_chat_and_approves_paper_orders(tmp_path: Path) -> None:
    rt = runtime(tmp_path, Profile.PERSONAL)
    service.run_daily(rt, date(2019, 2, 28))
    oid = service.pending(rt)[0]["id"]
    http = FakeHTTP(
        [
            {
                "update_id": 1,
                "message": {"chat": {"id": 999}, "text": f"/approve {oid}"},
            },  # stranger
            {"update_id": 2, "message": {"chat": {"id": 42}, "text": "/pending"}},
            {"update_id": 3, "message": {"chat": {"id": 42}, "text": f"/approve {oid}"}},
            {"update_id": 4, "message": {"chat": {"id": 42}, "text": "/status"}},
        ]
    )
    Telegram(_settings(), session=http).listen(lambda t: commands.handle(rt, t), stop_after=3)
    texts = [m["text"] for m in http.sent]
    assert f"#{oid} BUY VOO" in texts[0]
    assert texts[1] == f"Approved paper order #{oid}."
    assert "NAV" in texts[2]
    assert service.pending(rt) == []
    assert "Unknown command" in commands.handle(rt, "/sell everything")
    assert "Usage" in commands.handle(rt, "/approve")


def test_cli_import_targets_and_privacy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from stock_agent.cli import app
    from stock_agent.config import get_settings

    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("STOCK_AGENT_PROFILE", "personal")
    get_settings.cache_clear()
    r = CliRunner()
    res = r.invoke(app, ["portfolio", "import", str(EXAMPLE)])
    assert res.exit_code == 0, res.stdout
    res = r.invoke(app, ["portfolio", "import", str(EXAMPLE), "--profile", "demo"])
    assert res.exit_code == 1 and "ephemeral" in res.stdout
    get_settings.cache_clear()


def test_demo_never_reads_private_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from stock_agent.runtime import build_runtime

    cfg = tmp_path / "config"
    shutil.copytree(PACKAGE_ROOT / "config", cfg, ignore=shutil.ignore_patterns("local"))
    local_config_path(cfg, "watchlist.yaml").write_text("tickers: [SECRET]\n")
    monkeypatch.setenv("STOCK_AGENT_DEMO_DIR", str(tmp_path / "demo"))
    personal = build_runtime(
        Settings(stock_agent_profile=Profile.PERSONAL, config_dir=cfg, data_dir=tmp_path / "d")
    )
    assert personal.watchlist == {"SECRET"}
    demo = build_runtime(Settings(stock_agent_profile=Profile.DEMO, config_dir=cfg))
    assert "SECRET" not in demo.watchlist
    assert demo.data_dir == tmp_path / "demo"  # ephemeral, never your DATA_DIR
    build_runtime(Settings(stock_agent_profile=Profile.PERSONAL, config_dir=cfg))  # reset switch


def test_privacy_guard_patterns() -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "check_private", PACKAGE_ROOT / "scripts" / "check_private.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    blocked = mod.find_private(
        [
            ".env",
            "data/ledger.db",
            "config/local/watchlist.yaml",
            "my-data/x.csv",
            "exports/my_holdings.csv",
            "reports/weekly/personal/2026-01-02.md",
            "notes/ledger.sqlite",
        ]
    )
    assert len(blocked) == 7
    assert (
        mod.find_private(
            [
                ".env.example",
                "examples/holdings.example.csv",
                "config/watchlist.yaml",
                "reports/examples/sample.md",
                "src/stock_agent/cli.py",
            ]
        )
        == []
    )


def test_cli_personal_commands_end_to_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from stock_agent.cli import app
    from stock_agent.config import get_settings
    from stock_agent.runtime import FIXTURES_DIR, build_runtime

    cfg = tmp_path / "config"
    shutil.copytree(PACKAGE_ROOT / "config", cfg, ignore=shutil.ignore_patterns("local"))
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("CONFIG_DIR", str(cfg))
    monkeypatch.setenv("STOCK_AGENT_PROFILE", "personal")
    monkeypatch.setenv("LLM_PROVIDER", "fake")
    get_settings.cache_clear()
    r = CliRunner()
    assert r.invoke(app, ["init"]).exit_code == 0
    assert (cfg / "local" / "targets.yaml").exists()
    build_runtime(get_settings()).warehouse.import_parquet(FIXTURES_DIR)
    assert r.invoke(app, ["portfolio", "import", str(EXAMPLE), "--replace"]).exit_code == 0
    res = r.invoke(app, ["targets"])
    assert res.exit_code == 0 and "VOO" in res.stdout
    res = r.invoke(app, ["targets", "--propose"])
    assert res.exit_code == 0, res.stdout
    assert r.invoke(app, ["taxes"]).exit_code == 0
    res = r.invoke(app, ["portfolio", "export", "--out-dir", str(tmp_path / "out")])
    assert res.exit_code == 0 and (tmp_path / "out" / "lots.csv").exists()
    res = r.invoke(app, ["doctor"])
    assert "private config overlay" in res.stdout and "Telegram" in res.stdout
    res = r.invoke(app, ["telegram", "test"])
    assert res.exit_code == 1 and "TELEGRAM_BOT_TOKEN" in res.stdout
    res = r.invoke(app, ["telegram", "chat-id"])
    assert res.exit_code == 1
    monkeypatch.setenv("SHOW_AMOUNTS", "false")
    get_settings.cache_clear()
    res = r.invoke(app, ["status"])
    assert res.exit_code == 0 and "•••" in res.stdout
    get_settings.cache_clear()
