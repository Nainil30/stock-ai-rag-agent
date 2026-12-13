"""Point-in-time evaluation context for rules (SPEC §9.1).

Rules see the world only through ``EvalContext``. Any request for market data dated after
``as_of`` raises ``LookAheadError``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Protocol

import pandas as pd

from stock_agent.config import PortfolioConfig
from stock_agent.data.calendars import TradingCalendar
from stock_agent.data.market import MarketData
from stock_agent.data.pit import FundamentalsPIT
from stock_agent.portfolio.models import PortfolioState
from stock_agent.rules.schema import OrderDraft


class LookAheadError(RuntimeError):
    """A rule asked for data dated after the evaluation date."""


class Blackouts(Protocol):
    def is_fomc_week(self, d: date) -> bool: ...


@dataclass(frozen=True)
class Memo:
    id: int | None
    ticker: str
    as_of: date
    thesis: str
    no_thesis: bool


class MemoProvider(Protocol):
    def get(self, ticker: str, as_of: date) -> Memo | None: ...


class NoMemos:
    def get(self, ticker: str, as_of: date) -> Memo | None:
        return None


@dataclass
class DayScratch:
    """Same-day bookkeeping shared across rule evaluations."""

    accepted_buys: list[OrderDraft] = field(default_factory=list)
    pending_sell_lots: set[int] = field(default_factory=set)
    sold_qty: dict[int, float] = field(default_factory=dict)
    dividends: dict[str, float] = field(default_factory=dict)
    filled: list[int] = field(default_factory=list)


class EvalContext:
    def __init__(
        self,
        as_of: date,
        market: MarketData,
        state: PortfolioState,
        cfg: PortfolioConfig,
        calendar: TradingCalendar,
        blackouts: Blackouts,
        watchlist: set[str],
        memos: MemoProvider | None = None,
    ) -> None:
        self.as_of = as_of
        self._market = market
        self.state = state
        self.cfg = cfg
        self.calendar = calendar
        self.blackouts = blackouts
        self.watchlist = watchlist
        self.memos: MemoProvider = memos or NoMemos()
        self.day = DayScratch()
        self._nav: float | None = None

    # guards -----------------------------------------------------------------
    def _guard(self, d: date) -> None:
        if d > self.as_of:
            raise LookAheadError(f"requested {d} while evaluating as of {self.as_of}")

    @property
    def index_fund(self) -> str:
        return self.cfg.index_fund

    def is_index(self, ticker: str) -> bool:
        return ticker == self.cfg.index_fund

    # prices -----------------------------------------------------------------
    def close(self, ticker: str, d: date | None = None) -> float | None:
        d = d or self.as_of
        self._guard(d)
        return self._market.last_close(ticker, d)

    def closes(self, ticker: str, n: int | None = None, end: date | None = None) -> pd.Series:
        end = end or self.as_of
        self._guard(end)
        return self._market.closes(ticker, end, n)

    def close_on_or_before(self, ticker: str, d: date) -> float | None:
        self._guard(d)
        hit = self._market.close_on_or_before(ticker, d)
        return hit[1] if hit else None

    def has_bar(self, ticker: str, d: date | None = None) -> bool:
        d = d or self.as_of
        self._guard(d)
        return self._market.close(ticker, d) is not None

    # fundamentals / events -----------------------------------------------------
    def fundamentals(self, ticker: str) -> FundamentalsPIT:
        return self._market.fundamentals(ticker, self.as_of)

    def next_report_date(self, ticker: str) -> tuple[date | None, bool]:
        return self._market.next_report_date(ticker, self.as_of)

    def sector(self, ticker: str) -> str:
        return self._market.sector(ticker)

    def rf_daily(self) -> float:
        return self._market.rf_daily(self.as_of)

    def dividend_today(self, ticker: str) -> float:
        return self._market.dividend(ticker, self.as_of)

    # portfolio --------------------------------------------------------------
    def price(self, ticker: str, d: date) -> float | None:
        self._guard(d)
        return self._market.last_close(ticker, d)

    def nav(self) -> float:
        if self._nav is None:
            hv = 0.0
            for lot in self.state.open_lots():
                p = self.close(lot.ticker)
                hv += lot.qty * (p or 0.0)
            self._nav = self.state.cash + self.state.tbill + hv
        return self._nav

    def invalidate(self) -> None:
        self._nav = None

    def position_value(self, ticker: str, exclude_sold: bool = True) -> float:
        p = self.close(ticker) or 0.0
        total = 0.0
        for lot in self.state.open_lots(ticker):
            qty = lot.qty - (self.day.sold_qty.get(lot.id, 0.0) if exclude_sold else 0.0)
            total += max(qty, 0.0) * p
        return total

    def next_trading_day(self, d: date | None = None, n: int = 1) -> date | None:
        return self.calendar.next_trading_day(d or self.as_of, n)

    def deposit_on(self, d: date) -> float:
        return self.cfg.monthly_deposit if self.calendar.is_first_trading_day_of_month(d) else 0.0

    def bought_within(self, ticker: str, days: int) -> bool:
        """Any buy of ``ticker`` filled in the prior ``days`` calendar days (as of today)."""
        lo = self.as_of - timedelta(days=days)
        return any(
            o.side == "buy"
            and o.ticker == ticker
            and o.status.value == "filled"
            and lo <= o.fill_date <= self.as_of
            for o in self.state.orders
        )
