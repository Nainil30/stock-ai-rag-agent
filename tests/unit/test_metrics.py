from __future__ import annotations

import math
from datetime import date

import numpy as np
import pandas as pd
import pytest

from stock_agent.analytics import metrics as m
from stock_agent.analytics.bootstrap import metric_cis, paired_diff_cis, significant

D = [date(2021, 1, d) for d in (4, 5, 6, 7, 8)]


def test_twr_neutralises_flows() -> None:
    nav = pd.Series([100.0, 110.0, 210.0, 220.5], index=D[:4])
    flows = pd.Series([0.0, 0.0, 100.0, 0.0], index=D[:4])  # deposit at start of day 3
    r = m.daily_twr_returns(nav, flows)
    assert r.tolist() == pytest.approx([0.10, 0.0, 0.05])
    assert m.twr(r) == pytest.approx(1.1 * 1.05 - 1)


def test_xirr_matches_simple_case() -> None:
    assert m.xirr([date(2020, 1, 1), date(2021, 1, 1)], [-100, 110]) == pytest.approx(
        1.1 ** (365 / 366) - 1, rel=1e-6
    )
    assert math.isnan(m.xirr([date(2020, 1, 1)], [-100]))
    nav = pd.Series([100.0, 210.0], index=[date(2020, 1, 1), date(2021, 1, 1)])
    flows = pd.Series([0.0, 100.0], index=nav.index)
    assert m.mwr(nav, flows) == pytest.approx(0.10, abs=0.01)


def test_drawdown_sharpe_sortino_cvar_by_hand() -> None:
    r = pd.Series([0.10, -0.20, 0.05, 0.10], index=D[:4])
    mdd, days = m.max_drawdown(r)
    assert mdd == pytest.approx(0.88 / 1.1 - 1)
    assert days == 3  # still under water at the end
    ex = r.to_numpy()
    assert m.sharpe(r) == pytest.approx(ex.mean() / ex.std(ddof=1) * math.sqrt(252))
    assert m.sortino(r) == pytest.approx(ex.mean() / math.sqrt((0.04) / 4) * math.sqrt(252))
    var, cvar = m.var_cvar(pd.Series(np.linspace(-0.05, 0.05, 101)))
    assert var == pytest.approx(-0.045) and cvar < var
    assert m.calmar(r) == pytest.approx(m.twr_annualized(r) / abs(mdd))


def test_beta_te_and_total_return() -> None:
    rb = pd.Series([0.01, -0.02, 0.03, 0.00], index=D[:4])
    beta, te, ir = m.beta_te_ir(2 * rb, rb)
    assert beta == pytest.approx(2.0)
    assert te > 0 and not math.isnan(ir)
    close = pd.Series([100.0, 99.0, 101.0], index=D[:3])
    tr = m.total_return_series(close, pd.Series([0.0, 1.0, 0.0], index=D[:3]))
    assert tr.tolist() == pytest.approx([0.0, 101 / 99 - 1])


def test_rolling_sharpe_and_turnover() -> None:
    r = pd.Series(np.random.default_rng(0).normal(0.0005, 0.01, 300))
    assert len(m.rolling_sharpe(r, window=252)) == 300 - 251
    assert m.turnover({2020: 50.0}, {2020: 100.0, 2021: 100.0}) == pytest.approx(0.25)


def test_bootstrap_cis_contain_point_and_detect_differences() -> None:
    rng = np.random.default_rng(1)
    a = pd.Series(rng.normal(0.001, 0.01, 750))
    cis = metric_cis(a, reps=200)
    p, lo, hi = cis["sharpe"]
    assert lo <= p <= hi
    b = a - 0.0005  # same noise, strictly worse
    d = paired_diff_cis(a, b, reps=200)
    assert d["twr_ann"][1] > 0 and significant(d["twr_ann"])
    assert not significant(paired_diff_cis(a, a, reps=50)["sharpe"])
