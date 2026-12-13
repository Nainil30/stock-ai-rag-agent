"""XNYS trading calendar and FOMC weeks (SPEC §7.7)."""

from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

import exchange_calendars as xcals
import pandas as pd

from stock_agent.config import config_path, load_yaml


@lru_cache(maxsize=1)
def _xnys() -> xcals.ExchangeCalendar:
    return xcals.get_calendar("XNYS", start="2005-01-01")


class TradingCalendar:
    """Trading-day arithmetic over a fixed session list (fast, deterministic)."""

    def __init__(self, sessions: list[date]) -> None:
        if not sessions:
            raise ValueError("empty calendar")
        self._sessions = sorted(set(sessions))
        self._index = {d: i for i, d in enumerate(self._sessions)}

    @classmethod
    def xnys(cls, start: date, end: date) -> TradingCalendar:
        cal = _xnys()
        lo = max(pd.Timestamp(start), cal.first_session)
        hi = min(pd.Timestamp(end), cal.last_session)
        sessions = [ts.date() for ts in cal.sessions_in_range(lo, hi)]
        return cls(sessions)

    @property
    def sessions(self) -> list[date]:
        return list(self._sessions)

    @property
    def first(self) -> date:
        return self._sessions[0]

    @property
    def last(self) -> date:
        return self._sessions[-1]

    def is_trading_day(self, d: date) -> bool:
        return d in self._index

    def _pos_on_or_after(self, d: date) -> int:
        lo, hi = 0, len(self._sessions)
        while lo < hi:
            mid = (lo + hi) // 2
            if self._sessions[mid] < d:
                lo = mid + 1
            else:
                hi = mid
        return lo

    def next_trading_day(self, d: date, n: int = 1) -> date | None:
        """The n-th trading day strictly after ``d`` (``None`` past the calendar end)."""
        pos = self._index[d] + n if d in self._index else self._pos_on_or_after(d) + n - 1
        return self._sessions[pos] if 0 <= pos < len(self._sessions) else None

    def previous_trading_day(self, d: date) -> date | None:
        pos = self._index[d] - 1 if d in self._index else self._pos_on_or_after(d) - 1
        return self._sessions[pos] if pos >= 0 else None

    def on_or_after(self, d: date) -> date | None:
        pos = self._pos_on_or_after(d)
        return self._sessions[pos] if pos < len(self._sessions) else None

    def range(self, start: date, end: date) -> list[date]:
        lo = self._pos_on_or_after(start)
        hi = self._pos_on_or_after(end + timedelta(days=1))
        return self._sessions[lo:hi]

    def first_trading_day_of_month(self, year: int, month: int) -> date | None:
        d = self.on_or_after(date(year, month, 1))
        return d if d is not None and (d.year, d.month) == (year, month) else None

    def is_first_trading_day_of_month(self, d: date) -> bool:
        return self.first_trading_day_of_month(d.year, d.month) == d

    def is_last_trading_day_of_month(self, d: date) -> bool:
        nxt = self.next_trading_day(d)
        return self.is_trading_day(d) and (nxt is None or nxt.month != d.month)

    def is_last_trading_day_of_week(self, d: date) -> bool:
        nxt = self.next_trading_day(d)
        return self.is_trading_day(d) and (
            nxt is None or nxt.isocalendar()[:2] != d.isocalendar()[:2]
        )

    def trading_days_between(self, a: date, b: date) -> int:
        """Number of trading days in (a, b]."""
        return len(self.range(a + timedelta(days=1), b)) if b > a else 0


class FomcCalendar:
    """Scheduled FOMC meeting days; a blackout week is the Mon-Fri week containing one."""

    def __init__(self, meetings: list[list[date]]) -> None:
        self.meeting_days = sorted({d for m in meetings for d in m})
        self._weeks = {d.isocalendar()[:2] for d in self.meeting_days}

    @classmethod
    def load(cls, config_dir: Path) -> FomcCalendar:
        raw = load_yaml(config_path(config_dir, "fomc_dates.yaml"))
        return cls([[_as_date(x) for x in m] for m in raw["meetings"]])

    def is_fomc_week(self, d: date) -> bool:
        return d.isocalendar()[:2] in self._weeks

    def next_meeting(self, d: date) -> date | None:
        """First scheduled meeting day strictly after ``d`` (dates are published a year ahead)."""
        return next((m for m in self.meeting_days if m > d), None)


def _as_date(value: object) -> date:
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def week_key(d: date) -> tuple[int, int]:
    iso = d.isocalendar()
    return (iso[0], iso[1])
