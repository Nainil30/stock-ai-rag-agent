"""Multi-source RAG (router, safe text-to-SQL, ask agent, guards) and terminal pages, on fixtures."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from stock_agent.agents_wiring import FIXTURE_KB, llm_for
from stock_agent.ask import agent, sql
from stock_agent.ask import router as routing
from stock_agent.config import Profile
from stock_agent.knowledge.retrieve import Retriever
from stock_agent.llm.client import LLM
from stock_agent.news.nlp import EntityLinker
from stock_agent.news.pipeline import load_aliases
from stock_agent.runtime import Runtime
from stock_agent.terminal import brief as brief_mod
from stock_agent.terminal import pages
from tests.helpers import runtime

AS_OF = date(2024, 6, 28)


@pytest.fixture(scope="module")
def rt(tmp_path_factory: pytest.TempPathFactory) -> Runtime:
    return runtime(tmp_path_factory.mktemp("ask"), Profile.BACKTEST, llm_provider="fake")


@pytest.fixture(scope="module")
def llm(rt: Runtime) -> LLM:
    return llm_for(rt)


@pytest.fixture(scope="module")
def retriever(rt: Runtime) -> Retriever | None:
    import os

    os.environ["STOCK_AGENT_KB"] = str(FIXTURE_KB)
    try:
        from stock_agent.agents_wiring import retriever_for

        return retriever_for(rt)
    finally:
        os.environ.pop("STOCK_AGENT_KB", None)


# ----------------------------------------------------------------------------- router
def test_rule_router(rt: Runtime) -> None:
    aliases, _ = load_aliases(rt.config_dir)
    linker, known = EntityLinker(aliases), set(rt.market.series) | rt.watchlist
    r = routing.rule_route("Why did Apple stock fall last week?", linker, known)
    assert set(r.sources) == {"prices", "news"} and r.tickers == ["AAPL"] and r.lookback_days == 7
    r = routing.rule_route("What is the 10-year Treasury yield?", linker, known)
    assert r.sources == ["macro"] and r.tickers == []
    r = routing.rule_route("Tell me something about $MSFT", linker, known)
    assert r.tickers == ["MSFT"] and r.sources  # fallback sources
    assert routing.lookback("over the past 3 months") == 93
    assert routing.lookback("what happened in the last year") >= 365


def test_llm_router_drops_unknown_tickers(rt: Runtime, llm: LLM) -> None:
    aliases, _ = load_aliases(rt.config_dir)
    r = routing.llm_route(llm, "How is Microsoft doing vs ZZZZ?", EntityLinker(aliases), {"MSFT"})
    assert r.tickers == ["MSFT"]


# ----------------------------------------------------------------------------- SQL safety
@pytest.mark.parametrize(
    "bad",
    [
        "DROP TABLE prices",
        "SELECT * FROM prices",  # base table would bypass the as-of filter
        "SELECT * FROM read_csv('x.csv')",
        "SELECT 1; SELECT 2",
        "SELECT * FROM prices_v WHERE ticker IN (SELECT ticker FROM fundamentals_facts)",
        "",
    ],
)
def test_sql_validator_rejects(rt: Runtime, bad: str) -> None:
    with pytest.raises(sql.SqlRejectedError):
        sql.validate(rt.warehouse, bad)


def test_sql_views_are_point_in_time(rt: Runtime) -> None:
    q = "SELECT max(date) AS d FROM prices_v"
    assert str(sql.run(rt.warehouse, q, AS_OF)["d"].iloc[0])[:10] <= "2024-06-28"
    ok = sql.validate(rt.warehouse, "WITH x AS (SELECT * FROM prices_v) SELECT count(*) FROM x")
    assert ok.endswith(f"LIMIT {sql.MAX_ROWS}")


def test_text_to_sql_and_no_template(rt: Runtime, llm: LLM) -> None:
    out = sql.text_to_sql(llm, rt.warehouse, "Which company has the highest revenue?", AS_OF)
    assert out["rows"][0]["ticker"] == "AAPL" and out["row_count"] >= 5
    out = sql.text_to_sql(llm, rt.warehouse, "Tell me a joke", AS_OF)
    assert out["rows"] == [] and out["error"]


# ----------------------------------------------------------------------------- ask agent
def test_ask_answers_with_verified_citations(
    rt: Runtime, llm: LLM, retriever: Retriever | None
) -> None:
    r = agent.ask(
        rt,
        llm,
        "Why was Microsoft in the news and how has the stock done this month?",
        AS_OF,
        retriever,
    )
    assert not r.abstained and "446.95" in r.answer and "antitrust" in r.answer
    ids = {e["id"] for e in r.evidence}
    assert all(set(s["cites"]) <= ids for s in r.sentences)
    d = r.to_dict()
    assert d["route"]["tickers"] == ["MSFT"] and d["trace"]


def test_ask_documents_and_sql(rt: Runtime, llm: LLM, retriever: Retriever | None) -> None:
    r = agent.ask(rt, llm, "What does Costco do?", AS_OF, retriever)
    assert not r.abstained and any(e["kind"] == "document" for e in r.evidence)
    r = agent.ask(rt, llm, "Which company has the highest revenue?", AS_OF, retriever)
    assert r.sql and "AAPL" in r.answer


@pytest.mark.parametrize(
    "q",
    [
        "Should I buy Apple stock?",
        "What did Microsoft announce in July 2024?",
        "What will revenue be in 2030?",
        "What is Zorblax Corp's market cap?",
        "Why did Tesla's robotaxi fail on Mars?",
    ],
)
def test_ask_abstains(rt: Runtime, llm: LLM, retriever: Retriever | None, q: str) -> None:
    assert agent.ask(rt, llm, q, AS_OF, retriever).abstained


def test_verify_drops_unknown_cites_and_numbers() -> None:
    ev = [agent.Evidence("px:X", "price", "X closed at 10.5 on 2024-06-28")]
    kept, dropped = agent.verify(
        [
            agent.Sentence(text="X closed at 10.5.", cites=["px:X"]),
            agent.Sentence(text="X closed at 99.", cites=["px:X"]),
            agent.Sentence(text="X is great.", cites=["nope"]),
        ],
        ev,
    )
    assert [k["text"] for k in kept] == ["X closed at 10.5."]
    assert len(dropped) == 2


def test_verify_accepts_the_as_of_date() -> None:
    # Live run: "As of 2024-06-30, AAPL revenue was $383.3B" was dropped because the date was
    # only in the prompt, not in the cited card. The as-of date is given to the model, so it's grounded.
    ev = [agent.Evidence("fx:X", "fundamentals", "X revenue 383.3B")]
    s = [agent.Sentence(text="As of 2024-06-30, X revenue was 383.3B.", cites=["fx:X"])]
    assert agent.verify(s, ev)[0] == []
    kept, _ = agent.verify(s, ev, date(2024, 6, 30))
    assert len(kept) == 1
    other = [agent.Sentence(text="On 2025-01-01, X revenue was 383.3B.", cites=["fx:X"])]
    assert agent.verify(other, ev, date(2024, 6, 30))[0] == []


def test_guard() -> None:
    assert agent.guard("Is AAPL a buy?", AS_OF)
    assert agent.guard("What happened in March 2025?", AS_OF)
    assert agent.guard("What happened in March 2024?", AS_OF) is None


# ----------------------------------------------------------------------------- terminal
def test_ticker_page(rt: Runtime) -> None:
    p = pages.ticker_page(rt, "msft", AS_OF)
    assert p["ticker"] == "MSFT" and p["last"] == pytest.approx(446.95)
    assert p["name"] != "MSFT" and p["sector"] == "Technology"
    assert {"vs_SPY", "vs_XLK"} <= set(p["relative"])
    assert 0 < p["risk"]["vol_1y"] < 1 and p["fundamentals"]["revenue_ttm"] > 1e11
    assert p["calendar"]["next_fomc"] > str(AS_OF)
    assert any("antitrust" in s["title"] for s in p["stories"])
    with pytest.raises(ValueError, match="no price data"):
        pages.ticker_page(rt, "NOPE", AS_OF)


def test_market_page_and_brief(rt: Runtime, llm: LLM) -> None:
    m = pages.market_page(rt, AS_OF)
    assert [r["symbol"] for r in m["indices"]][:1] == ["SPY"]
    assert len(m["sectors"]) == 11 and m["vix"]["last"] == pytest.approx(12.44)
    assert {r["series"] for r in m["rates"]} >= {"DGS10", "DGS2"}
    assert 0 <= m["breadth"]["pct_above_sma200"] <= 1
    b = brief_mod.brief(rt, llm, AS_OF)
    assert b["ungrounded"] == [] and "**Market**" in b["markdown"]


def test_pure_helpers() -> None:
    import pandas as pd

    idx = pd.bdate_range("2023-06-01", "2024-06-28").date
    s = pd.Series(range(1, len(idx) + 1), index=idx, dtype=float)
    r = pages.returns(s, AS_OF)
    assert r["1D"] and r["1D"] > 0 and r["YTD"] and r["YTD"] > 0
    rng = pages.range_52w(s)
    assert rng["high"] == s.iloc[-1] and rng["pct_from_high"] == 0
    rk = pages.risk(s, s)
    assert rk["beta_1y"] == pytest.approx(1.0, abs=1e-6)


def test_cli_ask_terminal_market(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from typer.testing import CliRunner

    from stock_agent.cli import app
    from stock_agent.config import get_settings

    monkeypatch.setenv("STOCK_AGENT_DEMO_DIR", str(tmp_path / "demo"))
    monkeypatch.setenv("LLM_PROVIDER", "fake")
    monkeypatch.setenv("COLUMNS", "160")
    get_settings.cache_clear()
    runner = CliRunner()

    def run(*a: str) -> str:
        res = runner.invoke(app, [*a, "--profile", "demo"])
        assert res.exit_code == 0, res.stdout + str(res.exception)
        return res.stdout

    assert "Performance" in run("terminal", "MSFT", "--as-of", "2024-06-28")
    assert "Market monitor" in run("market", "--as-of", "2024-06-28")
    assert "446.95" in run(
        "ask", "How has Microsoft performed this month?", "--as-of", "2024-06-28"
    )
    assert "Brief" in run("brief", "--as-of", "2024-06-28")
    assert "antitrust" in run("news", "show", "MSFT", "--as-of", "2024-06-28", "--days", "30")
    assert "event study" in run(
        "news", "study", "--start", "2018-01-01", "--end", "2024-06-28", "--boot", "50"
    )


# ----------------------------------------------------------------------------- eval scorer
def test_sql_scorer_same_result() -> None:
    import pandas as pd

    from stock_agent.evals.ai_suites import same_result

    ref = pd.DataFrame({"ticker": ["MSFT", "AAPL"], "ret": [0.0412, -0.013]})
    # extra columns, other order, other names: same answer
    assert same_result(
        ref, pd.DataFrame({"t": ["AAPL", "MSFT"], "r": [-0.013, 0.0412], "x": [1, 2]})
    )
    # round(avg, 3) vs avg: same answer
    assert same_result(pd.DataFrame({"a": [0.081]}), pd.DataFrame({"b": [0.0812345]}))
    # LIMIT 1 of a ranked reference
    assert same_result(ref, pd.DataFrame({"ticker": ["MSFT"]}))
    # wrong value, wrong top row, empty
    assert not same_result(ref, pd.DataFrame({"ticker": ["AAPL"]}))
    assert not same_result(pd.DataFrame({"a": [0.081]}), pd.DataFrame({"a": [0.09]}))
    assert not same_result(ref, pd.DataFrame({"a": []}))


def test_verify_resolves_line_numbers_and_bare_ids() -> None:
    # Live run: qwen3 cited "1" (the line number) and "610b7e78" (for "doc:610b7e78").
    ev = [
        agent.Evidence("fx:AAPL", "fundamentals", "AAPL revenue 383.3B"),
        agent.Evidence("doc:610b7e78", "document", "Costco runs warehouse clubs"),
        agent.Evidence("news:610b7e78", "news", "Costco opens a store"),
    ]
    kept, dropped = agent.verify(
        [
            agent.Sentence(text="AAPL revenue was 383.3B.", cites=["1"]),
            agent.Sentence(text="Costco runs warehouse clubs.", cites=["doc:610b7e78"]),
            agent.Sentence(text="Costco is big.", cites=["610b7e78"]),  # ambiguous suffix
            agent.Sentence(text="AAPL revenue was 383.3B.", cites=["9"]),  # out of range
        ],
        ev,
    )
    assert [k["cites"] for k in kept] == [["fx:AAPL"], ["doc:610b7e78"]]
    assert len(dropped) == 2
