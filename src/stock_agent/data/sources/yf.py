"""yfinance prices, dividends and splits — reconstructed to truly unadjusted values.

yfinance's ``Close`` with ``auto_adjust=False`` is still *split*-adjusted (and dividends are
reported per current share). We undo that by multiplying each bar by the product of all split
ratios that happen after it, so stored prices are what actually printed that day and the ledger
applies splits to lots on the split date (SPEC §7.3).
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pandas as pd

PRICE_COLUMNS = ["ticker", "date", "open", "high", "low", "close", "volume"]
ACTION_COLUMNS = ["ticker", "date", "action", "value"]


def unadjust(history: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Turn a yfinance ``history(auto_adjust=False, actions=True)`` frame into raw rows.

    Returns ``(prices, actions)`` without the ticker column filled in.
    """
    h = history.copy()
    h.index = pd.to_datetime(h.index).tz_localize(None).normalize()
    splits = h.get("Stock Splits", pd.Series(0.0, index=h.index)).fillna(0.0)
    ratio = splits.where(splits > 0, 1.0)
    # factor for day t = product of split ratios on days strictly after t
    after = ratio[::-1].cumprod()[::-1].shift(-1).fillna(1.0)
    prices = pd.DataFrame(
        {
            "date": h.index.date,
            "open": h["Open"] * after,
            "high": h["High"] * after,
            "low": h["Low"] * after,
            "close": h["Close"] * after,
            "volume": (h["Volume"] / after).round().astype("int64"),
        }
    )
    div = h.get("Dividends", pd.Series(0.0, index=h.index)).fillna(0.0)
    # dividend on day t is per share as of the current split basis; undo splits after t
    div_raw = div * after
    idx = pd.DatetimeIndex(h.index)
    actions = [
        {"date": d.date(), "action": "dividend", "value": float(v)}
        for d, v in zip(idx[div_raw > 0], div_raw[div_raw > 0], strict=True)
    ]
    actions += [
        {"date": d.date(), "action": "split", "value": float(v)}
        for d, v in zip(idx[splits > 0], splits[splits > 0], strict=True)
    ]
    return prices.reset_index(drop=True), pd.DataFrame(actions, columns=["date", "action", "value"])


def fetch_history(ticker: str, start: date, end: date) -> tuple[pd.DataFrame, pd.DataFrame]:
    import yfinance as yf  # noqa: PLC0415 - optional at import time; network only

    hist = yf.Ticker(ticker).history(
        start=start.isoformat(),
        end=(end + timedelta(days=1)).isoformat(),
        auto_adjust=False,
        actions=True,
    )
    if hist.empty:
        return (pd.DataFrame(columns=PRICE_COLUMNS), pd.DataFrame(columns=ACTION_COLUMNS))
    prices, actions = unadjust(hist)
    prices.insert(0, "ticker", ticker)
    actions.insert(0, "ticker", ticker)
    return prices, actions


def next_earnings_date(ticker: str) -> date | None:
    """Live next report date from yfinance's calendar, if published."""
    import yfinance as yf  # noqa: PLC0415

    cal: Any = yf.Ticker(ticker).calendar
    dates = cal.get("Earnings Date") if isinstance(cal, dict) else None
    if not dates:
        return None
    first = dates[0]
    return first if isinstance(first, date) else None


YF_SECTORS = {
    "Technology": "Technology",
    "Communication Services": "Communication",
    "Healthcare": "Health Care",
    "Financial Services": "Financials",
    "Energy": "Energy",
    "Utilities": "Utilities",
    "Consumer Defensive": "Consumer Staples",
    "Consumer Cyclical": "Consumer Discretionary",
    "Basic Materials": "Materials",
    "Industrials": "Industrials",
    "Real Estate": "Real Estate",
}


def sector(ticker: str) -> str:
    """Current sector from yfinance (static classification, like SIC; used without SEC)."""
    import yfinance as yf  # noqa: PLC0415

    try:
        raw = str(yf.Ticker(ticker).info.get("sector") or "")
    except Exception:
        return "Other"
    return YF_SECTORS.get(raw, raw or "Other")
