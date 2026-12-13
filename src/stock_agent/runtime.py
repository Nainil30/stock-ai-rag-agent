"""Application wiring: settings → config, warehouse, market data, ledger, engine, memos.

Demo profile runs entirely from ``tests/fixtures/market`` with an ephemeral ledger (no network,
no keys). Every other profile uses ``DATA_DIR/warehouse.duckdb`` and ``DATA_DIR/ledger.db``.
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from datetime import date
from functools import cached_property
from pathlib import Path

from stock_agent.config import (
    PortfolioConfig,
    Profile,
    Settings,
    config_path,
    get_settings,
    isolate_from_private_config,
    load_portfolio,
    load_watchlist,
    load_yaml,
)
from stock_agent.data.calendars import FomcCalendar, TradingCalendar
from stock_agent.data.market import MarketData, SectorMap
from stock_agent.data.warehouse import Warehouse
from stock_agent.portfolio.ledger import Ledger
from stock_agent.rules.context import Memo, MemoProvider
from stock_agent.rules.engine import Engine
from stock_agent.rules.schema import RuleSet

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = PACKAGE_ROOT / "tests" / "fixtures" / "market"
CAL_START, CAL_END = date(2014, 1, 1), date(2027, 12, 31)


class LedgerMemos:
    """R18 memo provider backed by the ``memos`` table (latest memo with as_of <= date)."""

    def __init__(self, ledger: Ledger) -> None:
        self.ledger = ledger

    def get(self, ticker: str, as_of: date) -> Memo | None:
        row = self.ledger.latest_memo(ticker, as_of)
        if row is None:
            return None
        payload = row["payload_json"]
        return Memo(
            id=int(row["id"]),
            ticker=ticker,
            as_of=row["as_of"],
            thesis=str(payload.get("thesis", "")),
            no_thesis=bool(payload.get("no_thesis", True)),
        )


@dataclass
class Runtime:
    settings: Settings
    config_dir: Path

    @property
    def profile(self) -> Profile:
        return self.settings.profile

    @cached_property
    def portfolio(self) -> PortfolioConfig:
        return load_portfolio(self.config_dir)

    @cached_property
    def watchlist(self) -> set[str]:
        return set(load_watchlist(self.config_dir).tickers)

    @cached_property
    def rules(self) -> RuleSet:
        return RuleSet.load(config_path(self.config_dir, "rules.yaml"))

    @cached_property
    def fomc(self) -> FomcCalendar:
        return FomcCalendar.load(self.config_dir)

    @cached_property
    def calendar(self) -> TradingCalendar:
        return TradingCalendar.xnys(CAL_START, CAL_END)

    @cached_property
    def sector_map(self) -> SectorMap:
        return SectorMap.load(self.config_dir)

    @cached_property
    def regimes(self) -> dict[str, tuple[date, date]]:
        raw = load_yaml(config_path(self.config_dir, "regimes.yaml"))["regimes"]
        return {k: (v["start"], v["end"]) for k, v in raw.items()}

    @property
    def data_dir(self) -> Path:
        if self.profile is Profile.DEMO:
            # one ephemeral directory per process, shared by every demo Runtime (CLI + API)
            d = os.environ.get("STOCK_AGENT_DEMO_DIR")
            if not d:
                d = tempfile.mkdtemp(prefix="stock-agent-demo-")
                os.environ["STOCK_AGENT_DEMO_DIR"] = d
            return Path(d)
        self.settings.data_dir.mkdir(parents=True, exist_ok=True)
        return self.settings.data_dir

    @cached_property
    def warehouse(self) -> Warehouse:
        if self.profile is Profile.DEMO:
            wh = Warehouse(":memory:")
            wh.import_parquet(Path(os.environ.get("STOCK_AGENT_FIXTURES", FIXTURES_DIR)))
            return wh
        return Warehouse(self.data_dir / "warehouse.duckdb")

    @cached_property
    def market(self) -> MarketData:
        return MarketData.from_warehouse(self.warehouse, self.calendar)

    def reload_market(self) -> MarketData:
        self.__dict__.pop("market", None)
        return self.market

    @cached_property
    def ledger(self) -> Ledger:
        return Ledger(self.data_dir / "ledger.db")

    @property
    def checkpoint_path(self) -> Path:
        return self.data_dir / "checkpoints.db"

    @property
    def reports_dir(self) -> Path:
        base = self.data_dir / "reports" if self.profile is Profile.DEMO else Path("reports")
        base.mkdir(parents=True, exist_ok=True)
        return base

    def memos(self) -> MemoProvider:
        return LedgerMemos(self.ledger)

    def auto_approve(self) -> bool:
        return self.portfolio.profiles[self.profile].approves_all

    def engine(self, rules: RuleSet | None = None, *, trace_id: str | None = None) -> Engine:
        return Engine(
            rules or self.rules,
            self.portfolio,
            self.market,
            self.calendar,
            self.fomc,
            self.watchlist,
            self.memos(),
            profile=self.profile.value,
            auto_approve=self.auto_approve(),
            record_passes=True,
            trace_id=trace_id,
        )


def build_runtime(
    settings: Settings | None = None, config_dir: Path | None = None, profile: Profile | None = None
) -> Runtime:
    settings = settings or get_settings()
    if profile is not None:
        settings = settings.model_copy(update={"stock_agent_profile": profile})
    cfg_dir = config_dir or settings.config_dir
    if not cfg_dir.is_absolute():
        cfg_dir = cfg_dir.resolve() if cfg_dir.exists() else PACKAGE_ROOT / "config"
    isolate_from_private_config(settings.profile is Profile.DEMO)
    return Runtime(settings=settings, config_dir=cfg_dir)
