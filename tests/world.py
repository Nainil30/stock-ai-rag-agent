"""A small synthetic market for rule and engine tests (real XNYS calendar, controllable prices)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import pandas as pd

from stock_agent.config import PortfolioConfig, load_portfolio
from stock_agent.data.calendars import TradingCalendar
from stock_agent.data.market import MarketData
from stock_agent.portfolio.models import Lot, PortfolioState
from stock_agent.rules.context import EvalContext, Memo
from stock_agent.rules.engine import Engine
from stock_agent.rules.schema import RuleSet
from tests.factories import fact, facts_frame

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config"


def default_rules() -> RuleSet:
    return RuleSet.load(CONFIG / "rules.yaml")


def portfolio_cfg(**overrides: object) -> PortfolioConfig:
    cfg = load_portfolio(CONFIG)
    return cfg.model_copy(update=overrides) if overrides else cfg


class Blackout:
    """Blackout by explicit dates or whole ISO weeks."""

    def __init__(self, dates: set[date] | None = None, weeks: set[tuple[int, int]] | None = None):
        self.dates = dates or set()
        self.weeks = weeks or set()

    def is_fomc_week(self, d: date) -> bool:
        return d in self.dates or d.isocalendar()[:2] in self.weeks


class Memos:
    def __init__(self, memos: dict[str, Memo] | None = None) -> None:
        self.memos = memos or {}

    def get(self, ticker: str, as_of: date) -> Memo | None:
        m = self.memos.get(ticker)
        return m if m is not None and m.as_of <= as_of else None


def memo(
    ticker: str,
    as_of: date,
    thesis: str = "Sells iPhones and services to a loyal base.",
    no_thesis: bool = False,
) -> Memo:
    return Memo(id=1, ticker=ticker, as_of=as_of, thesis=thesis, no_thesis=no_thesis)


@dataclass
class World:
    start: date = date(2021, 1, 4)
    end: date = date(2021, 12, 31)
    base: dict[str, float] = field(
        default_factory=lambda: {"VOO": 100.0, "AAPL": 100.0, "MSFT": 100.0, "JPM": 100.0}
    )
    sectors: dict[str, str] = field(
        default_factory=lambda: {
            "VOO": "Index",
            "AAPL": "Technology",
            "MSFT": "Technology",
            "JPM": "Financials",
        }
    )

    def __post_init__(self) -> None:
        self.cal = TradingCalendar.xnys(self.start, self.end)
        self.close: dict[str, dict[date, float]] = {
            t: dict.fromkeys(self.cal.sessions, p) for t, p in self.base.items()
        }
        self.open: dict[str, dict[date, float]] = {t: {} for t in self.base}
        self.dividends: list[dict[str, object]] = []
        self.splits: list[dict[str, object]] = []
        self.earnings: list[dict[str, object]] = []
        self.facts: list[dict[str, object]] = []
        self.profitable(*[t for t in self.base if t != "VOO"])

    # setters ---------------------------------------------------------------
    def price(self, ticker: str, d: date, close: float, open_: float | None = None) -> None:
        self.close[ticker][d] = close
        if open_ is not None:
            self.open[ticker][d] = open_

    def price_from(self, ticker: str, d: date, close: float) -> None:
        for x in self.cal.sessions:
            if x >= d:
                self.close[ticker][x] = close

    def path(self, ticker: str, start: date, values: list[float]) -> None:
        days = [x for x in self.cal.sessions if x >= start][: len(values)]
        for x, v in zip(days, values, strict=True):
            self.close[ticker][x] = v

    def dividend(self, ticker: str, d: date, per_share: float) -> None:
        self.dividends.append(
            {"ticker": ticker, "date": d, "action": "dividend", "value": per_share}
        )

    def report(self, ticker: str, d: date) -> None:
        self.earnings.append(
            {"ticker": ticker, "report_date": d, "source": "sec_8k_2.02", "is_estimated": False}
        )

    def profitable(self, *tickers: str, value: float = 1e9, filed: date = date(2016, 2, 1)) -> None:
        for t in tickers:
            self.facts.append(
                fact(
                    "NetIncomeLoss",
                    value,
                    date(2015, 1, 1),
                    date(2015, 12, 31),
                    filed,
                    ticker=t,
                    form="10-K",
                    fp="FY",
                    accn=f"{t}-{filed}",
                )
            )

    def no_reports_soon(self, *tickers: str) -> None:
        for t in tickers:
            self.report(t, date(2020, 10, 1))  # estimated next dates roll forward by 91 days

    # build -----------------------------------------------------------------
    def market(self) -> MarketData:
        rows = []
        for t, closes in self.close.items():
            prev = None
            for d in self.cal.sessions:
                c = closes[d]
                o = self.open[t].get(d, prev if prev is not None else c)
                rows.append(
                    {
                        "ticker": t,
                        "date": d,
                        "open": o,
                        "high": max(o, c),
                        "low": min(o, c),
                        "close": c,
                        "volume": 1000,
                    }
                )
                prev = c
        prices = pd.DataFrame(rows)
        actions = pd.DataFrame(
            self.dividends + self.splits, columns=["ticker", "date", "action", "value"]
        )
        earnings = pd.DataFrame(
            self.earnings, columns=["ticker", "report_date", "source", "is_estimated"]
        )
        rf = pd.DataFrame({"date": self.cal.sessions, "dtb3": 0.0, "rf_daily": 0.0})
        master = pd.DataFrame(
            [
                {"ticker": t, "cik": i, "name": t, "sic": None, "sector": s}
                for i, (t, s) in enumerate(self.sectors.items())
            ]
        )
        return MarketData(prices, actions, facts_frame(self.facts), earnings, rf, master, self.cal)

    def engine(
        self,
        rules: RuleSet | None = None,
        *,
        auto: bool = True,
        blackouts: Blackout | None = None,
        memos: Memos | None = None,
        watchlist: set[str] | None = None,
        cfg: PortfolioConfig | None = None,
    ) -> Engine:
        return Engine(
            rules or default_rules(),
            cfg or portfolio_cfg(slippage_bps=0, monthly_deposit=0),
            self.market(),
            self.cal,
            blackouts or Blackout(),
            watchlist or set(self.base) - {"VOO"},
            memos or Memos(),
            profile="backtest" if auto else "personal",
            auto_approve=auto,
        )

    def ctx(self, state: PortfolioState, d: date, **kw: object) -> EvalContext:
        eng = self.engine(**kw)  # type: ignore[arg-type]
        return eng.context(state, d)


def holding(
    state: PortfolioState,
    ticker: str,
    qty: float,
    basis: float,
    acquired: date,
    trimmed: bool = False,
) -> Lot:
    lot = Lot(
        id=state.new_lot_id(),
        ticker=ticker,
        qty=qty,
        basis_per_share=basis,
        acquired_date=acquired,
        trimmed=trimmed,
    )
    state.lots.append(lot)
    return lot
