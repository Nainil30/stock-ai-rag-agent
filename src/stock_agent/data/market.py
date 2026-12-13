"""In-memory market data loaded from the warehouse, with fast per-ticker accessors.

``MarketData`` itself does not enforce point-in-time access; ``rules.context.EvalContext`` wraps it
and raises ``LookAheadError`` for any request past ``as_of``.
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from stock_agent.config import config_path, load_yaml
from stock_agent.data.calendars import TradingCalendar
from stock_agent.data.pit import FundamentalsPIT, fundamentals_as_of
from stock_agent.data.warehouse import Warehouse

ESTIMATED_REPORT_GAP_DAYS = 91
LIVE_CALENDAR_SOURCE = "yfinance_calendar"
UPCOMING_MAX_DAYS = 120


@dataclass
class PriceSeries:
    dates: list[date]
    open: np.ndarray
    close: np.ndarray
    index: dict[date, int] = field(init=False)

    def __post_init__(self) -> None:
        self.index = {d: i for i, d in enumerate(self.dates)}

    def pos_on_or_before(self, d: date) -> int:
        return bisect_right(self.dates, d) - 1


class SectorMap:
    def __init__(self, ranges: list[tuple[int, int, str]], default: str = "Other") -> None:
        self.ranges = ranges
        self.default = default

    @classmethod
    def load(cls, config_dir: Path) -> SectorMap:
        raw = load_yaml(config_path(config_dir, "sector_map.yaml"))
        ranges = [(int(r["from"]), int(r["to"]), str(r["sector"])) for r in raw["ranges"]]
        return cls(ranges, str(raw.get("default", "Other")))

    def sector(self, sic: int | None) -> str:
        if sic is None:
            return self.default
        for lo, hi, name in self.ranges:
            if lo <= sic <= hi:
                return name
        return self.default


class MarketData:
    def __init__(
        self,
        prices: pd.DataFrame,
        actions: pd.DataFrame,
        facts: pd.DataFrame,
        earnings: pd.DataFrame,
        rf: pd.DataFrame,
        master: pd.DataFrame,
        calendar: TradingCalendar | None = None,
        filings: pd.DataFrame | None = None,
        factors: pd.DataFrame | None = None,
    ) -> None:
        self.series: dict[str, PriceSeries] = {}
        for ticker, g in prices.sort_values("date").groupby("ticker"):
            self.series[str(ticker)] = PriceSeries(
                dates=list(g["date"]),
                open=g["open"].to_numpy(dtype=float),
                close=g["close"].to_numpy(dtype=float),
            )
        self.dividends: dict[tuple[str, date], float] = {}
        self.splits: dict[tuple[str, date], float] = {}
        for ticker, d, action, value in zip(
            actions["ticker"], actions["date"], actions["action"], actions["value"], strict=True
        ):
            key = (str(ticker), d)
            if action == "dividend":
                self.dividends[key] = self.dividends.get(key, 0.0) + float(value)
            elif action == "split":
                self.splits[key] = float(value)
        self.facts = facts
        self._facts_by_ticker = (
            {str(t): g for t, g in facts.groupby("ticker")} if len(facts) else {}
        )
        filed_events = (
            earnings[earnings["source"] != LIVE_CALENDAR_SOURCE] if len(earnings) else earnings
        )
        self.earnings: dict[str, list[date]] = {
            str(t): sorted(g["report_date"]) for t, g in filed_events.groupby("ticker")
        }
        live = earnings[earnings["source"] == LIVE_CALENDAR_SOURCE] if len(earnings) else earnings
        self.upcoming: dict[str, list[date]] = {
            str(t): sorted(g["report_date"]) for t, g in live.groupby("ticker")
        }
        self.rf: dict[date, float] = dict(zip(rf["date"], rf["rf_daily"], strict=True))
        self._rf_dates = sorted(self.rf)
        self.master = master.set_index("ticker") if len(master) else master
        self.filings = filings if filings is not None else pd.DataFrame()
        self.factors = factors if factors is not None else pd.DataFrame()
        if calendar is None:
            all_dates = sorted({d for s in self.series.values() for d in s.dates})
            calendar = TradingCalendar(all_dates)
        self.calendar = calendar
        self._pit_cache: dict[tuple[str, date], FundamentalsPIT] = {}

    @classmethod
    def from_warehouse(cls, wh: Warehouse, calendar: TradingCalendar | None = None) -> MarketData:
        return cls(
            prices=wh.table("prices"),
            actions=wh.table("corporate_actions"),
            facts=wh.table("fundamentals_facts"),
            earnings=wh.table("earnings_events"),
            rf=wh.table("rf_daily"),
            master=wh.table("security_master"),
            calendar=calendar,
            filings=wh.table("filings"),
            factors=wh.table("factors_daily"),
        )

    # prices -----------------------------------------------------------------
    def has(self, ticker: str) -> bool:
        return ticker in self.series

    def close(self, ticker: str, d: date) -> float | None:
        s = self.series.get(ticker)
        if s is None:
            return None
        i = s.index.get(d)
        return float(s.close[i]) if i is not None else None

    def open(self, ticker: str, d: date) -> float | None:
        s = self.series.get(ticker)
        if s is None:
            return None
        i = s.index.get(d)
        return float(s.open[i]) if i is not None else None

    def last_close(self, ticker: str, d: date) -> float | None:
        """Most recent close on or before ``d`` (for valuing on missing bars)."""
        s = self.series.get(ticker)
        if s is None:
            return None
        i = s.pos_on_or_before(d)
        return float(s.close[i]) if i >= 0 else None

    def closes(self, ticker: str, end: date, n: int | None = None) -> pd.Series:
        """Closes on or before ``end`` (last ``n`` if given)."""
        s = self.series.get(ticker)
        if s is None:
            return pd.Series(dtype=float)
        hi = s.pos_on_or_before(end) + 1
        lo = 0 if n is None else max(0, hi - n)
        return pd.Series(s.close[lo:hi], index=s.dates[lo:hi], dtype=float)

    def close_on_or_before(self, ticker: str, d: date) -> tuple[date, float] | None:
        s = self.series.get(ticker)
        if s is None:
            return None
        i = s.pos_on_or_before(d)
        return (s.dates[i], float(s.close[i])) if i >= 0 else None

    # actions / rates ---------------------------------------------------------
    def dividend(self, ticker: str, d: date) -> float:
        return self.dividends.get((ticker, d), 0.0)

    def split(self, ticker: str, d: date) -> float | None:
        return self.splits.get((ticker, d))

    def rf_daily(self, d: date) -> float:
        """Daily risk-free rate on ``d`` (last known value; 0 before the series starts)."""
        if d in self.rf:
            return self.rf[d]
        i = bisect_right(self._rf_dates, d) - 1
        return self.rf[self._rf_dates[i]] if i >= 0 else 0.0

    # fundamentals / events -----------------------------------------------------
    def fundamentals(self, ticker: str, as_of: date) -> FundamentalsPIT:
        key = (ticker, as_of)
        if key not in self._pit_cache:
            facts = self._facts_by_ticker.get(ticker, self.facts.iloc[0:0])
            self._pit_cache[key] = fundamentals_as_of(facts, ticker, as_of)
        return self._pit_cache[key]

    def last_report_date(self, ticker: str, as_of: date) -> date | None:
        dates = self.earnings.get(ticker, [])
        i = bisect_right(dates, as_of) - 1
        return dates[i] if i >= 0 else None

    def next_report_date(self, ticker: str, as_of: date) -> tuple[date | None, bool]:
        """Next report date known as of ``as_of`` → ``(date, is_estimated)``.

        Historical dates come from 8-K Item 2.02 filings, which are only *known* once filed, so
        the next date is always estimated as last report + 91 days (SPEC §7.5).
        """
        last = self.last_report_date(ticker, as_of)
        if last is None:
            return None, True
        nxt = last + timedelta(days=ESTIMATED_REPORT_GAP_DAYS)
        while nxt <= as_of:
            nxt += timedelta(days=ESTIMATED_REPORT_GAP_DAYS)
        return nxt, True

    def sector(self, ticker: str) -> str:
        if len(self.master) and ticker in self.master.index:
            return str(self.master.loc[ticker, "sector"])
        return "Other"
