"""Free, no-access data path: yfinance statements → PIT facts; Wikipedia revisions → chunks."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from stock_agent.data.cache import RawCache
from stock_agent.data.pit import fundamentals_as_of
from stock_agent.data.sources import free_fundamentals as ff
from stock_agent.knowledge import wiki
from stock_agent.knowledge.index import HashEmbedder, load_in_memory
from stock_agent.knowledge.retrieve import Retriever
from stock_agent.runtime import PACKAGE_ROOT


class FakeTicker:
    def __init__(self, _: str) -> None:
        cols = [pd.Timestamp("2024-09-30"), pd.Timestamp("2023-09-30")]
        self.income_stmt = pd.DataFrame(
            {cols[0]: [100.0, 400.0], cols[1]: [-50.0, 380.0]},
            index=["Net Income", "Total Revenue"],
        )
        self.quarterly_income_stmt = pd.DataFrame()
        self.cashflow = pd.DataFrame({cols[0]: [-30.0]}, index=["Capital Expenditure"])
        self.quarterly_cashflow = pd.DataFrame()
        self.balance_sheet = pd.DataFrame(
            {cols[0]: [500.0, float("nan")]}, index=["Stockholders Equity", "Long Term Debt"]
        )
        self.quarterly_balance_sheet = pd.DataFrame()

    def get_earnings_dates(self, limit: int = 100) -> pd.DataFrame:
        idx = pd.DatetimeIndex(
            ["2023-11-02 16:00", "2024-10-31 16:00", "2027-01-28 16:00"]
        ).tz_localize("America/New_York")
        return pd.DataFrame({"EPS Estimate": [1, 1, 1]}, index=idx)


def test_statements_become_pit_facts_on_announcement_dates(monkeypatch: pytest.MonkeyPatch) -> None:
    import yfinance

    monkeypatch.setattr(yfinance, "Ticker", FakeTicker)
    facts, events = ff.fetch_facts("TST", today=date(2025, 1, 1))
    assert set(events["report_date"]) == {date(2023, 11, 2), date(2024, 10, 31)}  # no future dates
    ni = facts[facts["concept"] == "NetIncomeLoss"].set_index("period_end")
    assert ni.loc[date(2024, 9, 30), "filed"] == date(2024, 10, 31)
    assert ni.loc[date(2023, 9, 30), "filed"] == date(2023, 11, 2)
    capex = facts[facts["concept"] == "PaymentsToAcquirePropertyPlantAndEquipment"]
    assert capex["value"].tolist() == [30.0]  # sign normalised
    assert "LongTermDebt" not in set(facts["concept"])  # NaN → no fact, never 0
    assert fundamentals_as_of(facts, "TST", date(2024, 10, 30)).ttm_net_income == -50
    assert fundamentals_as_of(facts, "TST", date(2024, 10, 31)).ttm_net_income == 100
    assert fundamentals_as_of(facts, "TST", date(2023, 11, 1)).ttm_net_income is None


HTML = (
    """<div class="mw-parser-output">
<table class="infobox"><tr><td>junk</td></tr></table>
<p>Acme Corp is an American company that makes anvils and rockets for coyotes. """
    + "It sells widely. " * 40
    + """</p>
<div class="mw-heading mw-heading2"><h2 id="History">History</h2></div>
<p>Founded in 1949 in Arizona. """
    + "It grew quickly. " * 40
    + """</p>
<div class="mw-heading mw-heading2"><h2 id="See_also">See also</h2></div><p>Road Runner.</p>
</div>"""
)


def test_wikipedia_revision_chunks_are_dated(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def fake_get(url: str, **_: Any) -> Any:
        class R:
            def json(self) -> Any:
                if "prop=revisions" in url:
                    return {
                        "query": {
                            "pages": {
                                "1": {
                                    "revisions": [
                                        {"revid": 42, "timestamp": "2019-06-29T22:09:23Z"}
                                    ]
                                }
                            }
                        }
                    }
                return {"parse": {"text": HTML}}

        return R()

    monkeypatch.setattr(wiki, "get", fake_get)
    secs = wiki.sections(HTML)
    assert [t for t, _ in secs] == ["Overview", "History", "See also"]
    chunks = wiki.revision_chunks(RawCache(tmp_path), "ACME", "Acme Corp", date(2019, 6, 30))
    assert chunks and {c.section for c in chunks} == {"Wikipedia: Overview", "Wikipedia: History"}
    assert all(c.filed == date(2019, 6, 29) and c.form == "WIKI" for c in chunks)
    assert "junk" not in " ".join(c.text for c in chunks)
    assert wiki.snapshot_dates(date(2018, 1, 1), date(2020, 12, 31)) == [
        date(2018, 6, 30),
        date(2019, 6, 30),
        date(2020, 6, 30),
    ]
    assert wiki.titles(PACKAGE_ROOT / "config")["AAPL"] == "Apple Inc."


def test_fixture_knowledge_base_loads_in_memory_and_is_pit() -> None:
    idx = load_in_memory(
        PACKAGE_ROOT / "tests" / "fixtures" / "kb" / "chunks.parquet", HashEmbedder()
    )
    retr = Retriever(idx)
    hits = retr.search("who founded the company", "AAPL", date(2019, 12, 31), 5, "hybrid")
    assert hits and all(h["filed"] <= date(2019, 12, 31) for h in hits)
    assert retr.search("anything", "AAPL", date(2017, 1, 1), 5, "hybrid") == []
