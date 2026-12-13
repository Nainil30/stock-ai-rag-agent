"""LangGraph daily run with a human-in-the-loop interrupt (SPEC §10).

Nodes: load_state → sync_data → research → open_day (fills, corporate actions, valuation) →
evaluate (sells, cash, buys, build orders) → human_approval (interrupt) → persist →
weekly_report → finish. The portfolio itself lives in the SQLite ledger; graph state carries only
ids, so a run interrupted for approval can be resumed from another process via the SQLite
checkpointer (``Command(resume=...)``).
"""

from __future__ import annotations

import sqlite3
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import date
from typing import Any, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from stock_agent.config import Profile
from stock_agent.logging import get_logger
from stock_agent.portfolio.models import PortfolioState
from stock_agent.reports.weekly import Narrator, build_weekly, write_weekly
from stock_agent.runtime import Runtime
from stock_agent.tracing import span

log = get_logger(__name__)


class DailyState(TypedDict, total=False):
    run_id: str
    profile: str
    date: str
    trace_id: str
    force: bool
    sync: bool
    status: str
    filled: list[int]
    dividends: dict[str, float]
    created: list[int]
    pending: list[int]
    decisions: dict[str, Any]
    weekly: bool
    weekly_paths: list[str]
    nav: float
    errors: list[str]


SyncFn = Callable[[Runtime, date], None]
ResearchFn = Callable[[Runtime, PortfolioState, date], None]


def ensure_account(rt: Runtime) -> PortfolioState:
    if not rt.ledger.exists(rt.profile.value):
        return rt.ledger.create_account(rt.profile.value, rt.portfolio.starting_cash)
    return rt.ledger.load_state(rt.profile.value)


def build_graph(
    rt: Runtime,
    checkpointer: SqliteSaver,
    *,
    sync_fn: SyncFn | None = None,
    research_fn: ResearchFn | None = None,
    narrator: Narrator | None = None,
) -> Any:
    def d_of(s: DailyState) -> date:
        return date.fromisoformat(s["date"])

    def load_state(s: DailyState) -> DailyState:
        d = d_of(s)
        ensure_account(rt)
        status = rt.ledger.run_status(s["run_id"])
        if status == "completed" and not s.get("force"):
            return {"status": "skipped"}
        if not rt.calendar.is_trading_day(d):
            return {"status": "not_trading_day"}
        rt.ledger.start_run(s["run_id"], rt.profile.value, d, s.get("trace_id"))
        return {"status": "running", "errors": []}

    def route_after_load(s: DailyState) -> str:
        return "sync_data" if s.get("status") == "running" else "finish"

    def sync_data(s: DailyState) -> DailyState:
        if s.get("sync") and sync_fn is not None:
            with span("sync_data", run_id=s["run_id"]):
                sync_fn(rt, d_of(s))
                rt.reload_market()
        return {}

    def research(s: DailyState) -> DailyState:
        if research_fn is not None:
            state = rt.ledger.load_state(rt.profile.value)
            with span("research", run_id=s["run_id"]):
                research_fn(rt, state, d_of(s))
        return {}

    def open_day(s: DailyState) -> DailyState:
        d = d_of(s)
        with span("open_day", run_id=s["run_id"]):
            state = rt.ledger.load_state(rt.profile.value)
            eng = rt.engine(trace_id=s.get("trace_id"))
            ctx = eng.start_day(state, d)
            rt.ledger.save_state(state)
        return {
            "filled": ctx.day.filled,
            "dividends": dict(ctx.day.dividends),
            "nav": state.nav_history[-1].nav if state.nav_history else 0.0,
        }

    def evaluate(s: DailyState) -> DailyState:
        d = d_of(s)
        with span("evaluate", run_id=s["run_id"]):
            state = rt.ledger.load_state(rt.profile.value)
            eng = rt.engine(trace_id=s.get("trace_id"))
            ctx = eng.context(state, d)
            ctx.day.dividends.update(s.get("dividends", {}))
            created = eng.decide(state, ctx)
            result = eng.finish_day(state, ctx, created)
            rt.ledger.save_state(state)
            pending = [o.id for o in eng.pending(state)]
            if pending:
                rt.ledger.finish_run(s["run_id"], "awaiting_approval")
        return {"created": result.created, "pending": pending, "weekly": result.weekly_report}

    def human_approval(s: DailyState) -> DailyState:
        pending = s.get("pending", [])
        if not pending or rt.auto_approve():
            return {"decisions": {}}
        state = rt.ledger.load_state(rt.profile.value)
        summary = [
            {
                "id": o.id,
                "ticker": o.ticker,
                "side": o.side,
                "notional": o.notional,
                "qty": o.qty,
                "rule_id": o.rule_id,
                "intent_id": o.intent_id,
                "reason": o.reason,
                "thesis": o.thesis,
                "fill_date": o.fill_date.isoformat(),
            }
            for o in state.orders
            if o.id in pending
        ]
        decisions: dict[str, Any] = interrupt({"run_id": s["run_id"], "pending": summary})
        d = d_of(s)
        state = rt.ledger.load_state(rt.profile.value)
        eng = rt.engine(trace_id=s.get("trace_id"))
        by = str(decisions.get("by", "human"))
        for oid in decisions.get("approve", []):
            if state.order(int(oid)).status.value == "proposed":
                eng.approve(state, int(oid), by, d)
        for oid, reason in dict(decisions.get("reject", {})).items():
            if state.order(int(oid)).status.value == "proposed":
                eng.reject(state, int(oid), by, d, str(reason))
        rt.ledger.save_state(state)
        return {"decisions": decisions}

    def persist(s: DailyState) -> DailyState:
        rt.ledger.finish_run(s["run_id"], "completed")
        return {"status": "completed"}

    def weekly_report(s: DailyState) -> DailyState:
        if not s.get("weekly"):
            return {}
        d = d_of(s)
        state = rt.ledger.load_state(rt.profile.value)
        data = build_weekly(state, rt.market, rt.calendar, rt.fomc, d, watchlist=rt.watchlist)
        j, m, source = write_weekly(data, rt.reports_dir / "weekly" / rt.profile.value, narrator)
        log.info("weekly report", path=str(m), source=source)
        return {"weekly_paths": [str(j), str(m)]}

    def finish(s: DailyState) -> DailyState:
        return {}

    g = StateGraph(DailyState)
    for name, fn in [
        ("load_state", load_state),
        ("sync_data", sync_data),
        ("research", research),
        ("open_day", open_day),
        ("evaluate", evaluate),
        ("human_approval", human_approval),
        ("persist", persist),
        ("weekly_report", weekly_report),
        ("finish", finish),
    ]:
        g.add_node(name, fn)  # type: ignore[call-overload]
    g.add_edge(START, "load_state")
    g.add_conditional_edges("load_state", route_after_load, ["sync_data", "finish"])
    g.add_edge("sync_data", "research")
    g.add_edge("research", "open_day")
    g.add_edge("open_day", "evaluate")
    g.add_edge("evaluate", "human_approval")
    g.add_edge("human_approval", "persist")
    g.add_edge("persist", "weekly_report")
    g.add_edge("weekly_report", "finish")
    g.add_edge("finish", END)
    return g.compile(checkpointer=checkpointer)


@contextmanager
def checkpointer(rt: Runtime) -> Iterator[SqliteSaver]:
    conn = sqlite3.connect(str(rt.checkpoint_path), check_same_thread=False)
    try:
        yield SqliteSaver(conn)
    finally:
        conn.close()


def run_daily(
    rt: Runtime,
    d: date,
    *,
    force: bool = False,
    sync: bool = False,
    sync_fn: SyncFn | None = None,
    research_fn: ResearchFn | None = None,
    narrator: Narrator | None = None,
) -> dict[str, Any]:
    """Run (or resume) the daily graph for ``d``. Returns the final state or the interrupt."""
    run_id = f"{rt.profile.value}:{d.isoformat()}"
    config = {"configurable": {"thread_id": run_id + (f":{uuid.uuid4().hex[:6]}" if force else "")}}
    with checkpointer(rt) as cp:
        graph = build_graph(rt, cp, sync_fn=sync_fn, research_fn=research_fn, narrator=narrator)
        snapshot = graph.get_state(config)
        if snapshot.next and not force:  # interrupted or failed earlier: resume from checkpoint
            out = graph.invoke(None, config)
        else:
            out = graph.invoke(
                {
                    "run_id": run_id,
                    "profile": rt.profile.value,
                    "date": d.isoformat(),
                    "trace_id": uuid.uuid4().hex,
                    "force": force,
                    "sync": sync,
                },
                config,
            )
        interrupts = graph.get_state(config).interrupts
        if interrupts:
            out = {**out, "status": "awaiting_approval", "interrupt": [i.value for i in interrupts]}
        return dict(out)


def resume(
    rt: Runtime, run_id: str, decisions: dict[str, Any], *, narrator: Narrator | None = None
) -> dict[str, Any]:
    config = {"configurable": {"thread_id": run_id}}
    with checkpointer(rt) as cp:
        graph = build_graph(rt, cp, narrator=narrator)
        if not graph.get_state(config).interrupts:
            raise LookupError(f"run {run_id} is not awaiting approval")
        return dict(graph.invoke(Command(resume=decisions), config))


def awaiting_runs(rt: Runtime) -> list[str]:
    return [
        r["run_id"]
        for r in rt.ledger.list_runs(rt.profile.value)
        if r["status"] == "awaiting_approval"
    ]


def is_live(profile: Profile) -> bool:
    return profile in (Profile.PERSONAL, Profile.FORWARD_TEST)
