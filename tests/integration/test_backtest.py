from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from stock_agent.backtest.lab import Lab, write_report
from stock_agent.backtest.runner import baseline_rules
from stock_agent.config import Profile
from stock_agent.graph.daily_run import run_daily
from stock_agent.portfolio.models import OrderStatus
from tests.helpers import runtime

START, END = date(2018, 1, 2), date(2021, 12, 31)
GOLDEN = Path(__file__).resolve().parents[1] / "golden" / "backtest_fixture.json"


@pytest.fixture(scope="module")
def lab(tmp_path_factory: pytest.TempPathFactory) -> Lab:
    rt = runtime(tmp_path_factory.mktemp("bt"), Profile.BACKTEST)
    return Lab(
        rt.market,
        rt.calendar,
        rt.fomc,
        rt.portfolio,
        rt.rules,
        sorted(rt.watchlist),
        regimes=rt.regimes,
        reps=100,
    )


def test_fixture_backtest_matches_golden(lab: Lab, tmp_path: Path) -> None:
    cur = lab.analyze(lab.run(lab.rules, START, END, "rules"))
    base = lab.analyze(lab.baseline(START, END))
    summary = write_report(tmp_path / "bt", lab, cur, base, command="test")
    assert summary.exists() and (tmp_path / "bt" / "equity_vs_baseline.png").exists()
    got = {
        k: round(v, 6)
        for k, v in cur.headline.items()
        if k in ("twr_ann", "sharpe", "max_drawdown", "final_nav", "mwr", "after_tax_twr_ann")
    }
    got["baseline_final_nav"] = round(base.headline["final_nav"], 6)
    got["orders_filled"] = cur.extra["orders_filled"]
    if not GOLDEN.exists():  # first run writes the golden file; review the diff when it changes
        GOLDEN.write_text(json.dumps(got, indent=2, sort_keys=True))
    expected = json.loads(GOLDEN.read_text())
    assert got == pytest.approx(expected, rel=1e-6)
    # baseline really is "R01 only"
    assert {o.rule_id for o in base.result.state.orders} == {"R01"}
    assert not baseline_rules(lab.rules).enabled("R10")


def test_ablation_runs_and_reports_deltas(lab: Lab) -> None:
    lab_small = Lab(
        lab.market, lab.calendar, lab.blackouts, lab.cfg, lab.rules, lab.universe, reps=50
    )
    lab_small._cache = lab._cache
    import stock_agent.backtest.lab as lab_mod

    old = lab_mod.FULL_WINDOW
    lab_mod.FULL_WINDOW = (START, END)
    try:
        table = lab_small.ablation("full", rule_ids=["R06", "R08"])
    finally:
        lab_mod.FULL_WINDOW = old
    assert list(table["rule_id"]) == ["R06", "R08"]
    r06 = table.iloc[0]
    assert r06["d_twr_ann_lo"] <= r06["d_twr_ann"] <= r06["d_twr_ann_hi"]


def test_backtest_and_graph_make_identical_decisions(tmp_path: Path) -> None:
    s, e = date(2019, 2, 25), date(2019, 3, 15)
    rt = runtime(tmp_path / "g", Profile.FORWARD_TEST)
    for d in rt.calendar.range(s, e):
        run_daily(rt, d)
    graph_state = rt.ledger.load_state("forward_test")
    bt = Lab(rt.market, rt.calendar, rt.fomc, rt.portfolio, rt.rules, [], reps=10)
    res = bt.run(rt.rules, s, e, "cmp", intents=False)

    def key(st):  # type: ignore[no-untyped-def]
        return sorted(
            (
                o.ticker,
                o.side,
                o.rule_id,
                o.decision_date,
                o.fill_date,
                round(o.notional or 0, 6),
                o.status.value,
            )
            for o in st.orders
        )

    assert key(graph_state) == key(res.state)
    assert any(o.status is OrderStatus.FILLED for o in res.state.orders)
    assert [round(p.nav, 6) for p in graph_state.nav_history] == [
        round(p.nav, 6) for p in res.state.nav_history
    ]
