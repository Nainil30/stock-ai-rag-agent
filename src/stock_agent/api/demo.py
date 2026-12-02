"""Demo seeding: fixture data, FakeLLM, ephemeral ledger. Runs a few months of the daily graph so
the dashboard has NAV history, orders, rule events, a weekly report and a copilot candidate."""

from __future__ import annotations

import os
from datetime import date
from typing import Any

from stock_agent import service
from stock_agent.config import Profile
from stock_agent.runtime import Runtime, build_runtime

DEMO_START = date(2020, 1, 2)
DEMO_END = date(2020, 4, 30)  # includes the COVID crash: stop losses, dip doubling, deferrals


def seed_demo(rt: Runtime | None = None) -> dict[str, Any]:
    os.environ["STOCK_AGENT_PROFILE"] = "demo"
    rt = rt or build_runtime(profile=Profile.DEMO)
    if rt.ledger.list_runs("demo", limit=1):
        return {"status": "already seeded", "data_dir": str(rt.data_dir)}
    service.run_daily(rt, DEMO_START, catch_up=False)
    for ticker, amount in (("JPM", 500.0), ("JNJ", 500.0)):
        service.add_intent(rt, ticker, amount, "demo intent", DEMO_START)
    out = service.run_daily(rt, DEMO_END)
    snap = service.portfolio_snapshot(rt)
    return {
        "status": "seeded",
        "days": len(out) + 1,
        "nav": round(snap["nav"], 2),
        "positions": [p["ticker"] for p in snap["positions"]],
        "data_dir": str(rt.data_dir),
    }
