"""Free, no-access fundamentals and earnings dates from yfinance (the default when no SEC contact
is configured).

* Financial statements (annual + quarterly income statement, balance sheet, cash flow) are mapped
  onto the same XBRL concept names the SEC path uses, so ``data/pit.py`` works unchanged.
* Point in time: a period's numbers are treated as *known* on the first earnings announcement after
  the period end (real dates from ``get_earnings_dates``, back to ~2002); without one, period end
  + 45 days (quarter) / + 60 days (fiscal year). Nothing is visible before that date.
* Limitation: yfinance only serves ~4-5 fiscal years and ~6 quarters of statements, so profit
  history starts around 2022. Earlier dates have no fundamentals (R19 blocks: missing → block).
"""

from __future__ import annotations

from bisect import bisect_right
from datetime import date, timedelta
from typing import Any

import pandas as pd

from stock_agent.data.pit import FACT_COLUMNS

SOURCE = "yfinance_statements"
EARNINGS_SOURCE = "yfinance_earnings_dates"

# yfinance row label → XBRL concept used by data/pit.py
FLOW_ROWS = {
    "Net Income": "NetIncomeLoss",
    "Total Revenue": "Revenues",
    "Gross Profit": "GrossProfit",
    "Operating Income": "OperatingIncomeLoss",
    "Operating Cash Flow": "NetCashProvidedByUsedInOperatingActivities",
    "Capital Expenditure": "PaymentsToAcquirePropertyPlantAndEquipment",
}
STOCK_ROWS = {
    "Stockholders Equity": "StockholdersEquity",
    "Long Term Debt": "LongTermDebt",
    "Ordinary Shares Number": "CommonStockSharesOutstanding",
}
QUARTER_LAG, YEAR_LAG = timedelta(days=45), timedelta(days=60)


def _announced(period_end: date, earnings: list[date], fallback: timedelta) -> date:
    """First earnings announcement strictly after the period end (within ~4 months)."""
    i = bisect_right(earnings, period_end)
    if i < len(earnings) and (earnings[i] - period_end).days <= 120:
        return earnings[i]
    return period_end + fallback


def _rows(
    ticker: str,
    frame: pd.DataFrame | None,
    mapping: dict[str, str],
    *,
    annual: bool,
    flow: bool,
    earnings: list[date],
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if frame is None or frame.empty:
        return out
    for col in frame.columns:
        end = pd.Timestamp(col).date()
        start = (end - timedelta(days=364 if annual else 90)) if flow else None
        filed = _announced(end, earnings, YEAR_LAG if annual else QUARTER_LAG)
        for label, concept in mapping.items():
            if label not in frame.index:
                continue
            v: Any = frame.at[label, col]
            if v is None or pd.isna(v):
                continue
            value = abs(float(v)) if concept.startswith("PaymentsToAcquire") else float(v)
            out.append(
                {
                    "cik": 0,
                    "ticker": ticker,
                    "concept": concept,
                    "unit": "USD" if "Shares" not in concept else "shares",
                    "period_start": start,
                    "period_end": end,
                    "fy": end.year,
                    "fp": "FY" if annual else f"Q{(end.month - 1) // 3 + 1}",
                    "form": "YF-FY" if annual else "YF-Q",
                    "value": value,
                    "filed": filed,
                    "accn": f"yf:{ticker}:{'FY' if annual else 'Q'}:{end.isoformat()}",
                }
            )
    return out


def earnings_dates(ticker: str) -> list[date]:
    import yfinance as yf  # noqa: PLC0415

    df = yf.Ticker(ticker).get_earnings_dates(limit=100)
    if df is None or df.empty:
        return []
    return sorted({pd.Timestamp(i).tz_localize(None).date() for i in df.index})


def fetch_facts(ticker: str, today: date | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (fundamentals_facts rows, earnings_events rows) for ``ticker``."""
    import yfinance as yf  # noqa: PLC0415

    today = today or date.today()
    t = yf.Ticker(ticker)
    earn = [d for d in earnings_dates(ticker) if d <= today]
    rows: list[dict[str, Any]] = []
    rows += _rows(ticker, t.income_stmt, FLOW_ROWS, annual=True, flow=True, earnings=earn)
    rows += _rows(
        ticker, t.quarterly_income_stmt, FLOW_ROWS, annual=False, flow=True, earnings=earn
    )
    rows += _rows(ticker, t.cashflow, FLOW_ROWS, annual=True, flow=True, earnings=earn)
    rows += _rows(ticker, t.quarterly_cashflow, FLOW_ROWS, annual=False, flow=True, earnings=earn)
    rows += _rows(ticker, t.balance_sheet, STOCK_ROWS, annual=True, flow=False, earnings=earn)
    rows += _rows(
        ticker, t.quarterly_balance_sheet, STOCK_ROWS, annual=False, flow=False, earnings=earn
    )
    facts = pd.DataFrame(rows, columns=FACT_COLUMNS).drop_duplicates(
        ["concept", "period_start", "period_end", "accn"]
    )
    facts = facts[facts["filed"] <= today]
    events = pd.DataFrame(
        [
            {"ticker": ticker, "report_date": d, "source": EARNINGS_SOURCE, "is_estimated": False}
            for d in earn
        ],
        columns=["ticker", "report_date", "source", "is_estimated"],
    )
    return facts, events
