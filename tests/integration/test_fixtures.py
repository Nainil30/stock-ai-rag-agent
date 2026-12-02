from __future__ import annotations

from datetime import date
from pathlib import Path

from stock_agent.data.calendars import TradingCalendar
from stock_agent.data.quality import run_quality
from stock_agent.data.warehouse import Warehouse

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "market"


def test_fixtures_are_small_and_clean() -> None:
    size = sum(p.stat().st_size for p in FIXTURES.glob("*.parquet"))
    assert size < 10_000_000
    wh = Warehouse(":memory:")
    wh.import_parquet(FIXTURES)
    prices = wh.table("prices")
    assert set(prices["ticker"]) >= {"AAPL", "MSFT", "JPM", "JNJ", "COST", "VOO", "SPY"}
    cal = TradingCalendar.xnys(date(2018, 1, 1), date(2021, 12, 31))
    report = run_quality(prices, wh.table("corporate_actions"), wh.table("fundamentals_facts"), cal)
    assert report.ok, report.to_markdown()


def test_prices_are_unadjusted_around_aapl_split() -> None:
    wh = Warehouse(":memory:")
    wh.import_parquet(FIXTURES)
    p = wh.table("prices").set_index(["ticker", "date"])["close"]
    before, after = p[("AAPL", date(2020, 8, 28))], p[("AAPL", date(2020, 8, 31))]
    assert before > 450  # printed ~$499 pre-split
    assert 0.2 < after / before < 0.3
