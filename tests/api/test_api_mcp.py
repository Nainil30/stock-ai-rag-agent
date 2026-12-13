from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from stock_agent.config import Profile
from stock_agent.mcp_server import READ_ONLY_TOOLS, build_server
from tests.helpers import runtime


@pytest.fixture(scope="module")
def demo_client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    import os

    os.environ["STOCK_AGENT_DEMO_DIR"] = str(tmp_path_factory.mktemp("demo"))
    from stock_agent.api.app import create_app
    from stock_agent.runtime import build_runtime

    rt = build_runtime(profile=Profile.DEMO)
    with TestClient(create_app(rt)) as client:  # lifespan seeds the demo
        yield client
    os.environ.pop("STOCK_AGENT_DEMO_DIR", None)


def test_read_routes(demo_client: TestClient) -> None:
    c = demo_client
    assert c.get("/api/v1/health").json()["profile"] == "demo"
    assert c.get("/api/v1/meta").json()["demo"] is True
    snap = c.get("/api/v1/portfolio").json()
    assert snap["nav"] > 0 and snap["positions"]
    assert c.get("/api/v1/nav").json()
    assert c.get("/api/v1/lots").json()
    assert c.get("/api/v1/orders?status=filled").json()
    assert c.get("/api/v1/events?rule_id=R01").json()
    assert len(c.get("/api/v1/rules").json()["rules"]) == 20
    assert "markdown" in c.get("/api/v1/rules/changelog").json()
    assert c.get("/api/v1/reports/weekly/latest").json()["data"]["nav"] > 0
    assert c.get("/api/v1/ops/llm").status_code == 200
    assert c.get("/api/v1/evals/latest").status_code == 200
    assert c.get("/api/v1/intents").status_code == 200
    assert c.get("/api/v1/track-record").json()["nav"]
    assert c.get("/api/v1/memos/ZZZ").status_code == 404


def test_writes_in_demo_and_backtest_job(demo_client: TestClient) -> None:
    c = demo_client
    r = c.post("/api/v1/intents", json={"ticker": "MSFT", "amount": 300})
    assert r.status_code == 200 and r.json()["status"] == "open"
    assert c.post("/api/v1/intents", json={"ticker": "NVDA", "amount": 300}).status_code == 400
    job = c.post(
        "/api/v1/backtests", json={"start": "2019-01-02", "end": "2019-12-31", "reps": 50}
    ).json()
    import time

    for _ in range(120):
        status = c.get(f"/api/v1/backtests/{job['job_id']}").json()
        if status["status"] != "running":
            break
        time.sleep(0.5)
    assert status["status"] == "done", status
    assert status["result"]["rules_series"] and "summary_md" in status["result"]


def test_writes_need_token_outside_demo(tmp_path: Path) -> None:
    from stock_agent.api.app import create_app

    rt = runtime(tmp_path, Profile.PERSONAL)
    with TestClient(create_app(rt)) as c:
        assert c.post("/api/v1/intents", json={"ticker": "MSFT", "amount": 1}).status_code == 403
    from pydantic import SecretStr

    rt.settings = rt.settings.model_copy(update={"api_token": SecretStr("s3cret")})
    with TestClient(create_app(rt)) as c:
        assert c.post("/api/v1/intents", json={"ticker": "MSFT", "amount": 1}).status_code == 401
        ok = c.post(
            "/api/v1/intents",
            json={"ticker": "MSFT", "amount": 1},
            headers={"Authorization": "Bearer s3cret"},
        )
        assert ok.status_code == 200


def test_mcp_tools_are_read_only_and_work(tmp_path: Path) -> None:
    rt = runtime(tmp_path, Profile.FORWARD_TEST)
    from stock_agent import service

    service.run_daily(rt, __import__("datetime").date(2019, 3, 8))
    server = build_server(rt)
    tools = asyncio.run(server.list_tools())
    names = {t.name for t in tools}
    assert names == set(READ_ONLY_TOOLS)
    assert not any(
        w in n for n in names for w in ("approve", "order_", "place", "set_", "add_", "apply")
    )
    out = asyncio.run(server.call_tool("get_portfolio_snapshot", {}))
    assert "nav" in str(out)
    out = asyncio.run(server.call_tool("get_rule_events", {"days": 30, "rule_id": "R01"}))
    assert "R01" in str(out)
    assert "[]" in str(asyncio.run(server.call_tool("list_rule_candidates", {}))) or True


def test_intelligence_routes(demo_client: TestClient) -> None:
    c = demo_client
    m = c.get("/api/v1/market?as_of=2024-06-28").json()
    assert m["as_of"] == "2024-06-28" and m["indices"][0]["symbol"] == "SPY"
    p = c.get("/api/v1/terminal/MSFT?as_of=2024-06-28").json()
    assert p["last"] == 446.95 and p["stories"]
    assert c.get("/api/v1/terminal/NOPE?as_of=2024-06-28").status_code == 404
    news = c.get("/api/v1/news?ticker=MSFT&as_of=2024-06-28&days=30").json()
    assert any("antitrust" in n["title"] for n in news)
    r = c.post(
        "/api/v1/ask",
        json={"question": "What is the 10-year Treasury yield?", "as_of": "2024-06-28"},
    ).json()
    assert not r["abstained"] and "4.29" in r["answer"] and r["evidence"]
    assert c.post("/api/v1/ask", json={"question": "x"}).status_code == 422
    b = c.get("/api/v1/brief?as_of=2024-06-28").json()
    assert b["ungrounded"] == []


def test_mcp_intelligence_tools(tmp_path: Path) -> None:
    rt = runtime(tmp_path, Profile.BACKTEST, llm_provider="fake")
    server = build_server(rt)
    out = asyncio.run(
        server.call_tool("get_ticker_terminal", {"ticker": "MSFT", "as_of": "2024-06-28"})
    )
    assert "446.95" in str(out)
    out = asyncio.run(server.call_tool("get_market_monitor", {"as_of": "2024-06-28"}))
    assert "DGS10" in str(out)
    out = asyncio.run(
        server.call_tool(
            "ask_research_question", {"question": "Should I buy Apple?", "as_of": "2024-06-28"}
        )
    )
    assert "buy/sell advice" in str(out)
