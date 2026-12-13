"""Add market-monitor and news data to the offline fixtures (``tests/fixtures/market``).

* Prices 2018–2025 for the instruments in ``config/market.yaml`` (index and sector ETFs, VIX,
  Treasuries, credit, gold, oil, dollar, bitcoin) — Yahoo Finance via yfinance.
* FRED series (Treasury curve, credit spread, breakevens) — public domain.
* News: **Wikipedia Current Events** items only (CC BY-SA 4.0, attribution kept in each row's
  publisher/url), so the committed fixture is license-clean. Google News / Yahoo headlines are
  fetched live by ``stock-agent news sync`` into your gitignored data folder, never committed.

Usage:  uv run python scripts/build_market_fixtures.py
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import yaml

from stock_agent.config import Settings
from stock_agent.data.cache import RawCache
from stock_agent.data.sync import sync_market
from stock_agent.data.warehouse import Warehouse
from stock_agent.news.pipeline import sync_news

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "tests" / "fixtures" / "market"
START, END = date(2018, 1, 1), date(2025, 12, 31)


def main() -> None:
    settings = Settings()
    cache = RawCache(settings.data_dir)
    wh = Warehouse(":memory:")
    wh.init_schema()
    wh.import_parquet(OUT)
    wh.con.execute("DELETE FROM news")  # rebuilt from scratch below
    cfg = yaml.safe_load((ROOT / "config" / "market.yaml").read_text(encoding="utf-8"))
    print(sync_market(wh, cache, cfg, START, END))
    aliases = yaml.safe_load((ROOT / "config" / "news_aliases.yaml").read_text(encoding="utf-8"))[
        "aliases"
    ]
    print(
        sync_news(
            wh,
            cache,
            ROOT / "config",
            list(aliases),
            START,
            END,
            sources=("wikipedia",),
            market=False,
        )
    )
    for table in ("prices", "corporate_actions", "macro_series", "news"):
        df = wh.table(table)
        if table == "prices":
            df = df[(df["date"] >= START) & (df["date"] <= END)]
        df.to_parquet(OUT / f"{table}.parquet", index=False)
        print(table, len(df))
    news = pd.read_parquet(OUT / "news.parquet")
    print(news["tickers"].str.strip(",").str.split(",").explode().value_counts().head(15))
    size = sum(p.stat().st_size for p in OUT.glob("*.parquet"))
    print(f"fixtures: {size / 1e6:.2f} MB")


if __name__ == "__main__":
    main()
