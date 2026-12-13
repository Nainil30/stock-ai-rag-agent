"""Small builders shared by tests."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from stock_agent.data.pit import FACT_COLUMNS


def fact(
    concept: str,
    value: float,
    start: date | None,
    end: date,
    filed: date,
    accn: str = "0000000000-00-000001",
    ticker: str = "TEST",
    form: str = "10-Q",
    fp: str = "Q1",
) -> dict[str, object]:
    return {
        "cik": 1,
        "ticker": ticker,
        "concept": concept,
        "unit": "USD",
        "period_start": start,
        "period_end": end,
        "fy": end.year,
        "fp": fp,
        "form": form,
        "value": value,
        "filed": filed,
        "accn": accn,
    }


def facts_frame(rows: list[dict[str, object]]) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=FACT_COLUMNS)


def quarter(year: int, q: int) -> tuple[date, date]:
    starts = {1: date(year, 1, 1), 2: date(year, 4, 1), 3: date(year, 7, 1), 4: date(year, 10, 1)}
    ends = {1: date(year, 3, 31), 2: date(year, 6, 30), 3: date(year, 9, 30), 4: date(year, 12, 31)}
    return starts[q], ends[q]


def bdays(start: date, n: int) -> list[date]:
    out: list[date] = []
    d = start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out
