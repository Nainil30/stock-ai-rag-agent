from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from stock_agent.data.sources.macro import parse_dtb3_csv, parse_french_csv, rf_daily_from_dtb3
from stock_agent.data.sources.sec import earnings_events, facts_frame, filings_frame
from stock_agent.data.sources.yf import unadjust


def test_unadjust_restores_pre_split_prices_and_dividends() -> None:
    idx = pd.to_datetime(["2020-08-27", "2020-08-28", "2020-08-31"]).tz_localize("America/New_York")
    hist = pd.DataFrame(
        {
            "Open": [125.0, 126.0, 127.0],
            "High": [126.0, 127.0, 131.0],
            "Low": [124.0, 125.0, 126.0],
            "Close": [125.0, 126.0, 129.0],
            "Volume": [400, 400, 100],
            "Dividends": [0.0, 0.205, 0.0],
            "Stock Splits": [0.0, 0.0, 4.0],
        },
        index=idx,
    )
    prices, actions = unadjust(hist)
    assert prices["close"].tolist() == [500.0, 504.0, 129.0]
    assert prices["volume"].tolist() == [100, 100, 100]
    div = actions[actions["action"] == "dividend"].iloc[0]
    assert div["value"] == pytest.approx(0.82)
    split = actions[actions["action"] == "split"].iloc[0]
    assert (split["date"], split["value"]) == (date(2020, 8, 31), 4.0)


def test_dtb3_parsing_and_rf() -> None:
    df = parse_dtb3_csv("observation_date,DTB3\n2020-01-02,1.52\n2020-01-03,\n2020-01-06,1.50\n")
    assert df["date"].tolist() == [date(2020, 1, 2), date(2020, 1, 6)]
    assert df["rf_daily"].iloc[0] == pytest.approx((1.0152) ** (1 / 252) - 1)
    assert rf_daily_from_dtb3(pd.Series([0.0])).iloc[0] == 0.0


def test_french_csv_parsing() -> None:
    text = (
        "This file was created by CMPT_ME_BEME_OP_INV_RETS_DAILY\n\n"
        ",Mkt-RF,SMB,HML,RMW,CMA,RF\n"
        "20200102,   0.86,  -0.97,  -0.35,  -0.10,  -0.14,  0.006\n"
        "20200103,  -0.67,   0.30,   0.00,  -0.20,  -0.10,  0.006\n"
        "\nCopyright 2026\n"
    )
    df = parse_french_csv(text)
    assert list(df.columns) == ["date", "mkt_rf", "smb", "hml", "rmw", "cma", "rf"]
    assert df["mkt_rf"].iloc[0] == pytest.approx(0.0086)
    assert len(df) == 2


def test_sec_parsers() -> None:
    companyfacts = {
        "cik": 320193,
        "facts": {
            "us-gaap": {
                "NetIncomeLoss": {
                    "units": {
                        "USD": [
                            {
                                "start": "2019-09-29",
                                "end": "2019-12-28",
                                "val": 22236000000,
                                "accn": "0000320193-20-000010",
                                "fy": 2020,
                                "fp": "Q1",
                                "form": "10-Q",
                                "filed": "2020-01-29",
                            }
                        ]
                    }
                },
                "Goodwill": {
                    "units": {
                        "USD": [{"end": "2019-12-28", "val": 1, "accn": "x", "filed": "2020-01-29"}]
                    }
                },
            }
        },
    }
    facts = facts_frame(companyfacts, "AAPL")
    assert len(facts) == 1
    assert facts.iloc[0]["filed"] == date(2020, 1, 29)
    filings = filings_frame(
        320193,
        "AAPL",
        [
            {
                "accessionNumber": "0000320193-20-000008",
                "form": "8-K",
                "filingDate": "2020-01-28",
                "reportDate": "2020-01-28",
                "items": "2.02,9.01",
                "primaryDocument": "a8-k.htm",
            },
            {"accessionNumber": "0000320193-20-000009", "form": "4", "filingDate": "2020-01-28"},
        ],
    )
    assert len(filings) == 1
    assert filings.iloc[0]["primary_url"].endswith("/320193/000032019320000008/a8-k.htm")
    assert earnings_events(filings)["report_date"].tolist() == [date(2020, 1, 28)]
