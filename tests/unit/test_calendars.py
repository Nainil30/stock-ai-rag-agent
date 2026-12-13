from __future__ import annotations

from datetime import date
from pathlib import Path

from stock_agent.data.calendars import FomcCalendar, TradingCalendar


def test_xnys_holidays_and_navigation() -> None:
    cal = TradingCalendar.xnys(date(2024, 12, 1), date(2025, 1, 31))
    assert not cal.is_trading_day(date(2024, 12, 25))
    assert cal.next_trading_day(date(2024, 12, 24)) == date(2024, 12, 26)
    assert cal.next_trading_day(date(2024, 12, 25)) == date(2024, 12, 26)
    assert cal.previous_trading_day(date(2024, 12, 26)) == date(2024, 12, 24)
    assert cal.first_trading_day_of_month(2025, 1) == date(2025, 1, 2)
    assert cal.is_last_trading_day_of_month(date(2024, 12, 31))
    assert cal.next_trading_day(date(2024, 12, 30), 2) == date(2025, 1, 2)
    assert cal.trading_days_between(date(2024, 12, 23), date(2024, 12, 27)) == 3


def test_fomc_weeks_from_config(config_dir: Path) -> None:
    fomc = FomcCalendar.load(config_dir)
    assert len(fomc.meeting_days) >= 180
    assert fomc.is_fomc_week(date(2015, 1, 26))  # Jan 27-28 2015 → Mon-Fri week
    assert fomc.is_fomc_week(date(2015, 1, 30))
    assert not fomc.is_fomc_week(date(2015, 2, 2))
    assert fomc.is_fomc_week(date(2023, 2, 3))  # Jan 31 - Feb 1 2023 meeting


def test_last_trading_day_of_week_handles_good_friday() -> None:
    cal = TradingCalendar.xnys(date(2024, 3, 25), date(2024, 4, 5))
    assert cal.is_last_trading_day_of_week(date(2024, 3, 28))
