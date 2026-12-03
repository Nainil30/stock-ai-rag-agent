from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd

from stock_agent.data.calendars import TradingCalendar
from stock_agent.data.market import MarketData, SectorMap
from stock_agent.data.quality import run_quality
from stock_agent.data.warehouse import Warehouse
from tests.factories import fact, facts_frame


def _prices() -> pd.DataFrame:
    days = TradingCalendar.xnys(date(2020, 1, 2), date(2020, 1, 10)).sessions
    rows = [
        {
            "ticker": "AAA",
            "date": d,
            "open": 10.0 + i,
            "high": 11.0 + i,
            "low": 9.0 + i,
            "close": 10.5 + i,
            "volume": 100,
        }
        for i, d in enumerate(days)
    ]
    return pd.DataFrame(rows)


def test_upsert_replaces_on_primary_key_and_parquet_round_trip(tmp_path: Path) -> None:
    wh = Warehouse(":memory:")
    wh.upsert("prices", _prices())
    changed = _prices().iloc[:1].assign(close=99.0)
    wh.upsert("prices", changed)
    t = wh.table("prices")
    assert len(t) == 7
    assert t.loc[t["date"] == date(2020, 1, 2), "close"].item() == 99.0
    wh.export_parquet(tmp_path)
    wh2 = Warehouse(":memory:")
    wh2.import_parquet(tmp_path)
    assert len(wh2.table("prices")) == 7


def test_market_data_accessors() -> None:
    wh = Warehouse(":memory:")
    wh.upsert("prices", _prices())
    wh.upsert(
        "corporate_actions",
        pd.DataFrame(
            [{"ticker": "AAA", "date": date(2020, 1, 6), "action": "dividend", "value": 0.5}]
        ),
    )
    wh.upsert("rf_daily", pd.DataFrame([{"date": date(2020, 1, 2), "dtb3": 1.5, "rf_daily": 1e-4}]))
    wh.upsert(
        "earnings_events",
        pd.DataFrame(
            [
                {
                    "ticker": "AAA",
                    "report_date": date(2019, 10, 30),
                    "source": "sec_8k_2.02",
                    "is_estimated": False,
                }
            ]
        ),
    )
    wh.upsert(
        "fundamentals_facts",
        facts_frame(
            [
                fact(
                    "NetIncomeLoss",
                    5,
                    date(2019, 1, 1),
                    date(2019, 12, 31),
                    date(2020, 1, 3),
                    ticker="AAA",
                    form="10-K",
                    fp="FY",
                )
            ]
        ),
    )
    md = MarketData.from_warehouse(wh)
    assert md.close("AAA", date(2020, 1, 3)) == 11.5
    assert md.open("AAA", date(2020, 1, 4)) is None
    assert md.last_close("AAA", date(2020, 1, 4)) == 11.5
    assert md.closes("AAA", date(2020, 1, 8), n=3).tolist() == [12.5, 13.5, 14.5]
    assert md.dividend("AAA", date(2020, 1, 6)) == 0.5
    assert md.rf_daily(date(2020, 1, 9)) == 1e-4
    assert md.next_report_date("AAA", date(2020, 1, 2)) == (date(2020, 1, 29), True)
    assert md.fundamentals("AAA", date(2020, 1, 2)).ttm_net_income is None
    assert md.fundamentals("AAA", date(2020, 1, 3)).ttm_net_income == 5
    assert md.sector("AAA") == "Other"


def test_quality_flags_problems() -> None:
    p = _prices()
    p = pd.concat([p.drop(index=3), p.iloc[[0]]])  # missing day + duplicate
    p.loc[p.index[1], "close"] = -1.0
    p.loc[p.index[4], "close"] = 100.0  # big move, no split
    cal = TradingCalendar.xnys(date(2020, 1, 1), date(2020, 1, 31))
    facts = facts_frame([fact("NetIncomeLoss", 1, None, date(2020, 3, 31), date(2020, 1, 1))])
    report = run_quality(p, pd.DataFrame(columns=["ticker", "date", "action", "value"]), facts, cal)
    checks = {i.check for i in report.issues}
    assert {
        "duplicate_rows",
        "non_positive_price",
        "missing_trading_days",
        "big_move_without_split",
        "filed_before_period_end",
    } <= checks
    assert "issue" in report.to_markdown()


def test_sector_map(config_dir: Path) -> None:
    smap = SectorMap.load(config_dir)
    assert smap.sector(3571) == "Technology"
    assert smap.sector(7372) == "Technology"
    assert smap.sector(3674) == "Technology"
    assert smap.sector(6021) == "Financials"
    assert smap.sector(None) == "Other"
