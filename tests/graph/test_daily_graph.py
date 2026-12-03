from __future__ import annotations

from datetime import date
from pathlib import Path

from stock_agent import service
from stock_agent.config import Profile
from stock_agent.portfolio.models import OrderStatus
from tests.helpers import runtime

JAN31_2019 = date(2019, 2, 28)  # last trading day of Feb → R01 decision (Mar 1 not FOMC week)


def test_personal_run_interrupts_then_resumes_from_another_process(tmp_path: Path) -> None:
    rt = runtime(tmp_path, Profile.PERSONAL)
    out = service.run_daily(rt, JAN31_2019)
    assert out[-1]["status"] == "awaiting_approval"
    pending = service.pending(rt)
    assert [p["ticker"] for p in pending] == ["VOO"]
    assert pending[0]["tranches"] == 3
    # a fresh runtime (new process) resumes the interrupted graph through the checkpointer
    rt2 = runtime(tmp_path, Profile.PERSONAL)
    res = service.approve(rt2, [pending[0]["id"]], by="test")
    assert res["resumed"] == "personal:2019-02-28"
    assert rt2.ledger.run_status("personal:2019-02-28") == "completed"
    st = service.state(rt2)
    kids = [o for o in st.orders if o.parent_id == pending[0]["id"]]
    assert all(k.status is OrderStatus.APPROVED and k.approved_by == "test" for k in kids)
    # next days fill the tranches
    service.run_daily(rt2, date(2019, 3, 6))
    st = service.state(rt2)
    assert len([o for o in st.orders if o.status is OrderStatus.FILLED and o.parent_id]) == 3
    assert st.cash < 10_000


def test_reject_resumes_and_marks_rejected(tmp_path: Path) -> None:
    rt = runtime(tmp_path, Profile.PERSONAL)
    service.run_daily(rt, JAN31_2019)
    oid = service.pending(rt)[0]["id"]
    service.reject(rt, oid, "not now")
    st = service.state(rt)
    assert st.order(oid).status is OrderStatus.REJECTED
    assert service.pending(rt) == []


def test_completed_runs_are_idempotent(tmp_path: Path) -> None:
    rt = runtime(tmp_path, Profile.FORWARD_TEST)
    first = service.run_daily(rt, JAN31_2019)
    assert first[-1]["status"] == "completed"
    n_orders = len(service.state(rt).orders)
    again = service.run_daily(rt, JAN31_2019, catch_up=False)
    assert again[-1]["status"] == "skipped"
    assert len(service.state(rt).orders) == n_orders


def test_catch_up_runs_missed_days_and_weekly_report(tmp_path: Path) -> None:
    rt = runtime(tmp_path, Profile.FORWARD_TEST)
    service.run_daily(rt, date(2019, 1, 28))
    out = service.run_daily(rt, date(2019, 2, 8))
    assert next(r["date"] for r in out) == "2019-01-29"
    assert all(r["status"] == "completed" for r in out)
    fridays = [r for r in out if r.get("weekly_paths")]
    assert fridays and Path(fridays[0]["weekly_paths"][1]).exists()
    snap = service.portfolio_snapshot(rt)
    assert snap["positions"][0]["ticker"] == "VOO"
    assert service.events(rt, rule_id="R01")


def test_intents_flow_through_rules(tmp_path: Path) -> None:
    rt = runtime(tmp_path, Profile.FORWARD_TEST)
    service.run_daily(rt, date(2019, 3, 1))
    it = service.add_intent(rt, "JPM", 500, "bank")
    assert it["status"] == "open"
    service.run_daily(rt, date(2019, 3, 8))
    # no SEC facts or memo in the fixtures yet → R18/R19/R09 keep it blocked; nothing bought
    st = service.state(rt)
    assert "JPM" not in st.held_tickers()
    assert any(
        e["rule_id"] in {"R09", "R18", "R19"} and e["decision"] == "block"
        for e in service.events(rt)
    )
