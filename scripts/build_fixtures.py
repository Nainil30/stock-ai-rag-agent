"""Build the offline test/demo fixture set (SPEC §7.8).

5 watchlist tickers + VOO + SPY, 2018-01-01..2025-12-31: prices, actions, fundamentals and earnings
dates (free yfinance statements, or SEC when SEC_USER_AGENT is set), plus a point-in-time
knowledge base of yearly Wikipedia revisions in ``tests/fixtures/kb/chunks.parquet``,
DTB3 and Ken French factors, written as Parquet under ``tests/fixtures/market/`` (< 10 MB).

Usage:  uv run python scripts/build_fixtures.py [--sources prices,sec,rf,factors]
SEC data needs SEC_USER_AGENT in .env.
"""

from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path

import pandas as pd

from stock_agent.config import Settings, load_watchlist
from stock_agent.data.cache import RawCache
from stock_agent.data.market import SectorMap
from stock_agent.data.sync import ALL_SOURCES, sync
from stock_agent.data.warehouse import MARKET_TABLES, Warehouse
from stock_agent.knowledge.index import HashEmbedder, KnowledgeIndex
from stock_agent.knowledge.ingest import ingest_wiki

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "tests" / "fixtures" / "market"
START, END = date(2018, 1, 1), date(2025, 12, 31)
FACTS_FROM = date(2016, 1, 1)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sources", default=",".join(ALL_SOURCES))
    args = ap.parse_args()
    settings = Settings()
    tickers = [*load_watchlist(ROOT / "config").tickers, "VOO", "SPY"]
    wh = Warehouse(":memory:")
    if OUT.exists():
        wh.import_parquet(OUT)
    counts = sync(
        wh,
        RawCache(settings.data_dir),
        tickers,
        START,
        END,
        sources=args.sources.split(","),
        sec_user_agent=settings.sec_user_agent,
        fred_api_key=settings.fred_api_key.get_secret_value() if settings.fred_api_key else None,
        sector_map=SectorMap.load(ROOT / "config"),
    )
    print(counts)
    trims = {
        "prices": ("date", START, END),
        "corporate_actions": ("date", START, END),
        "rf_daily": ("date", date(2017, 12, 1), END),
        "factors_daily": ("date", START, END),
        "fundamentals_facts": ("filed", FACTS_FROM, END),
        "filings": ("filed", FACTS_FROM, END),
        "earnings_events": ("report_date", FACTS_FROM, END),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    for table in MARKET_TABLES:
        df = wh.table(table)
        if table in trims:
            col, lo, hi = trims[table]
            df = df[(df[col] >= lo) & (df[col] <= hi)]
        if table == "earnings_events":
            df = df[df["source"] != "yfinance_calendar"]
        df.to_parquet(OUT / f"{table}.parquet", index=False)
    size = sum(p.stat().st_size for p in OUT.glob("*.parquet"))
    print(f"fixtures: {size / 1e6:.2f} MB in {OUT}")
    print(pd.read_parquet(OUT / "prices.parquet").groupby("ticker").size())
    build_kb(settings, [t for t in tickers if t not in ("VOO", "SPY")])


def build_kb(settings: Settings, tickers: list[str]) -> None:

    kb = ROOT / "tests" / "fixtures" / "kb"
    kb.mkdir(parents=True, exist_ok=True)
    idx = KnowledgeIndex(None, HashEmbedder())
    counts = ingest_wiki(idx, RawCache(settings.data_dir), ROOT / "config", tickers, START, END)
    idx.chunks.to_parquet(kb / "chunks.parquet", index=False)
    print("kb", counts, f"{(kb / 'chunks.parquet').stat().st_size / 1e6:.2f} MB")


if __name__ == "__main__":
    main()
