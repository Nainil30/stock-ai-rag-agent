"""Data sync and source clients with network calls replaced by fakes (P5: offline)."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from stock_agent.data.cache import RawCache
from stock_agent.data.market import SectorMap
from stock_agent.data.sources import macro, sec, yf
from stock_agent.data.sync import sync
from stock_agent.data.warehouse import Warehouse


class Resp:
    def __init__(self, payload: Any = None, text: str = "", content: bytes = b"") -> None:
        self._payload, self.text, self.content = payload, text, content

    def json(self) -> Any:
        return self._payload


SUBMISSIONS = {
    "cik": "320193",
    "name": "Apple Inc.",
    "sic": "3571",
    "filings": {
        "recent": {
            "accessionNumber": ["0000320193-19-000066", "0000320193-19-000076"],
            "form": ["10-Q", "8-K"],
            "filingDate": ["2019-05-01", "2019-07-30"],
            "reportDate": ["2019-03-30", "2019-07-30"],
            "items": ["", "2.02,9.01"],
            "primaryDocument": ["a10-q.htm", "a8-k.htm"],
        },
        "files": [],
    },
}
FACTS = {
    "cik": 320193,
    "facts": {
        "us-gaap": {
            "NetIncomeLoss": {
                "units": {
                    "USD": [
                        {
                            "start": "2018-09-30",
                            "end": "2019-03-30",
                            "val": 11561000000,
                            "accn": "0000320193-19-000066",
                            "fy": 2019,
                            "fp": "Q2",
                            "form": "10-Q",
                            "filed": "2019-05-01",
                        }
                    ]
                }
            }
        }
    },
}


def fake_get(url: str, **_: Any) -> Resp:
    if url.endswith("company_tickers.json"):
        return Resp({"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple"}})
    if "submissions" in url:
        return Resp(SUBMISSIONS)
    if "companyfacts" in url:
        return Resp(FACTS)
    if "fredgraph" in url:
        return Resp(text="observation_date,DTB3\n2019-01-02,2.40\n2019-01-03,2.41\n")
    if "ken.french" in url:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            if "Momentum" in url:
                z.writestr("m.csv", "x\n,Mom\n20190102,0.10\n")
            else:
                z.writestr(
                    "f.csv", "x\n,Mkt-RF,SMB,HML,RMW,CMA,RF\n20190102,0.20,0.1,0.1,0.1,0.1,0.01\n"
                )
        return Resp(content=buf.getvalue())
    raise AssertionError(url)


def fake_history(ticker: str, start: date, end: date) -> tuple[pd.DataFrame, pd.DataFrame]:
    prices = pd.DataFrame(
        [
            {
                "ticker": ticker,
                "date": date(2019, 1, 2),
                "open": 10.0,
                "high": 11.0,
                "low": 9.0,
                "close": 10.5,
                "volume": 100,
            }
        ]
    )
    actions = pd.DataFrame(
        [{"ticker": ticker, "date": date(2019, 1, 2), "action": "dividend", "value": 0.1}]
    )
    return prices, actions


def test_full_sync_with_fake_sources(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(sec, "get", fake_get)
    monkeypatch.setattr(macro, "get", fake_get)
    monkeypatch.setattr(yf, "fetch_history", fake_history)
    monkeypatch.setattr(yf, "next_earnings_date", lambda t: date(2019, 1, 29))
    wh = Warehouse(":memory:")
    counts = sync(
        wh,
        RawCache(tmp_path),
        ["AAPL", "VOO"],
        date(2018, 1, 1),
        date(2019, 12, 31),
        sec_user_agent="Test test@example.com",
        sector_map=SectorMap([(3570, 3579, "Technology")]),
        live_calendar=True,
    )
    assert counts["prices:AAPL"] == 1 and counts["facts:AAPL"] == 1
    assert counts["rf_daily"] == 2 and counts["factors_daily"] == 1
    master = wh.table("security_master").set_index("ticker")
    assert master.loc["AAPL", "sector"] == "Technology" and master.loc["VOO", "sector"] == "Index"
    ev = wh.table("earnings_events")
    assert set(ev["source"]) == {"sec_8k_2.02", "yfinance_calendar"}
    # cached: a second sync makes no network calls
    monkeypatch.setattr(
        sec, "get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("network"))
    )
    sync(
        wh,
        RawCache(tmp_path),
        ["AAPL"],
        date(2018, 1, 1),
        date(2019, 12, 31),
        sources=["prices", "sec"],
        sec_user_agent="Test test@example.com",
    )


def test_sec_client_requires_user_agent(tmp_path: Path) -> None:
    with pytest.raises(sec.MissingUserAgentError):
        sec.SecClient(None, RawCache(tmp_path))


def test_cache_freshness(tmp_path: Path) -> None:
    from datetime import timedelta

    cache = RawCache(tmp_path)
    calls = []
    for _ in range(2):
        cache.json("src", "k", lambda: calls.append(1) or {"a": 1}, timedelta(days=1))
    assert calls == [1]
    cache.json("src", "k", lambda: calls.append(1) or {"a": 2}, timedelta(0))
    assert calls == [1, 1]
    assert json.loads((tmp_path / "raw" / "src" / "k.json").read_text()) == {"a": 2}


def test_tracing_span_is_a_noop_without_keys() -> None:
    from stock_agent.config import Settings
    from stock_agent.tracing import current_trace_id, init_tracing, span

    assert init_tracing(Settings()) is False
    with span("test", run_id="x", n=1, tags=["a"], obj={"k": 1}) as sp:
        sp.set_attribute("ok", True)
    assert current_trace_id() is None
