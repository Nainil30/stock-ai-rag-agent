"""Performance and risk metrics (SPEC §13.2, addendum C).

All functions are pure over pandas Series indexed by date. Returns are daily simple returns.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date

import numpy as np
import pandas as pd
from scipy.optimize import brentq

TRADING_DAYS = 252


def daily_twr_returns(nav: pd.Series, flows: pd.Series | None = None) -> pd.Series:
    """r_t = NAV_t / (NAV_{t-1} + F_t) − 1 with external flows F_t credited at the start of t."""
    nav = nav.astype(float)
    f = (
        (flows if flows is not None else pd.Series(0.0, index=nav.index))
        .reindex(nav.index)
        .fillna(0.0)
    )
    prev = nav.shift(1)
    r = nav / (prev + f) - 1
    return r.iloc[1:].replace([np.inf, -np.inf], np.nan).fillna(0.0)


def twr(r: pd.Series) -> float:
    return float(np.prod(1 + r.to_numpy()) - 1) if len(r) else 0.0


def annualize(total: float, n_days: int) -> float:
    if n_days <= 0 or total <= -1:
        return float("nan") if total <= -1 else 0.0
    return float((1 + total) ** (TRADING_DAYS / n_days) - 1)


def twr_annualized(r: pd.Series) -> float:
    return annualize(twr(r), len(r))


def index_from_returns(r: pd.Series, base: float = 1.0) -> pd.Series:
    return base * (1 + r).cumprod()


def _xnpv(rate: float, dates: Sequence[date], amounts: Sequence[float]) -> float:
    t0 = dates[0]
    return float(
        sum(a / (1 + rate) ** ((d - t0).days / 365.0) for d, a in zip(dates, amounts, strict=True))
    )


def xirr(dates: Sequence[date], amounts: Sequence[float]) -> float:
    """Money-weighted return: rate solving Σ a_i / (1+r)^(t_i/365) = 0."""
    if len(dates) < 2 or all(a >= 0 for a in amounts) or all(a <= 0 for a in amounts):
        return float("nan")
    try:
        return float(brentq(lambda r: _xnpv(r, dates, amounts), -0.9999, 100.0, maxiter=500))
    except ValueError:
        return float("nan")


def mwr(nav: pd.Series, flows: pd.Series) -> float:
    """XIRR from the investor's view: initial NAV and deposits negative, final NAV positive."""
    if nav.empty:
        return float("nan")
    flows = flows.reindex(nav.index).fillna(0.0)
    dates: list[date] = [nav.index[0]]
    amounts: list[float] = [-float(nav.iloc[0])]
    for d, f in flows.iloc[1:].items():
        if f:
            dates.append(d)  # type: ignore[arg-type]
            amounts.append(-float(f))
    dates.append(nav.index[-1])
    amounts.append(float(nav.iloc[-1]))
    return xirr(dates, amounts)


def volatility(r: pd.Series) -> float:
    return float(r.std(ddof=1) * math.sqrt(TRADING_DAYS)) if len(r) > 1 else float("nan")


def _excess(r: pd.Series, rf: pd.Series | float) -> pd.Series:
    if isinstance(rf, pd.Series):
        return r - rf.reindex(r.index).ffill().fillna(0.0)
    return r - rf


def sharpe(r: pd.Series, rf: pd.Series | float = 0.0) -> float:
    ex = _excess(r, rf)
    sd = ex.std(ddof=1)
    return (
        float(ex.mean() / sd * math.sqrt(TRADING_DAYS)) if len(ex) > 1 and sd > 0 else float("nan")
    )


def sortino(r: pd.Series, rf: pd.Series | float = 0.0) -> float:
    ex = _excess(r, rf)
    downside = math.sqrt(float((np.minimum(ex.to_numpy(), 0) ** 2).mean())) if len(ex) else 0.0
    return float(ex.mean() / downside * math.sqrt(TRADING_DAYS)) if downside > 0 else float("nan")


def underwater(r: pd.Series) -> pd.Series:
    """Drawdown of the TWR index from its running peak (≤ 0)."""
    idx = index_from_returns(r)
    peak = np.maximum.accumulate(np.concatenate([[1.0], idx.to_numpy()]))[1:]
    return pd.Series(idx.to_numpy() / peak - 1, index=r.index)


def max_drawdown(r: pd.Series) -> tuple[float, int]:
    """(max drawdown as a negative fraction, longest drawdown duration in trading days)."""
    if r.empty:
        return 0.0, 0
    uw = underwater(r)
    longest = cur = 0
    for v in uw.to_numpy():
        cur = cur + 1 if v < 0 else 0
        longest = max(longest, cur)
    return float(uw.min()), longest


def calmar(r: pd.Series) -> float:
    mdd, _ = max_drawdown(r)
    return float(twr_annualized(r) / abs(mdd)) if mdd < 0 else float("nan")


def var_cvar(r: pd.Series, level: float = 0.95) -> tuple[float, float]:
    if r.empty:
        return float("nan"), float("nan")
    q = float(np.quantile(r.to_numpy(), 1 - level))
    tail = r[r <= q]
    return q, float(tail.mean()) if len(tail) else q


def beta_te_ir(r: pd.Series, rb: pd.Series) -> tuple[float, float, float]:
    rb = rb.reindex(r.index).fillna(0.0)
    var_b = float(rb.var(ddof=1))
    beta = float(r.cov(rb) / var_b) if var_b > 0 else float("nan")
    active = r - rb
    te = float(active.std(ddof=1) * math.sqrt(TRADING_DAYS)) if len(active) > 1 else float("nan")
    ir = float(active.mean() * TRADING_DAYS / te) if te and te > 0 else float("nan")
    return beta, te, ir


def rolling_sharpe(
    r: pd.Series, rf: pd.Series | float = 0.0, window: int = TRADING_DAYS
) -> pd.Series:
    ex = _excess(r, rf)
    mean = ex.rolling(window).mean()
    sd = ex.rolling(window).std(ddof=1)
    return (mean / sd * math.sqrt(TRADING_DAYS)).dropna()


def total_return_series(close: pd.Series, dividends: pd.Series | None = None) -> pd.Series:
    """Daily total returns from unadjusted closes plus cash dividends on ex-date."""
    div = (
        (dividends if dividends is not None else pd.Series(0.0, index=close.index))
        .reindex(close.index)
        .fillna(0.0)
    )
    r = (close + div) / close.shift(1) - 1
    return r.iloc[1:].fillna(0.0)


def turnover(sell_notional_by_year: dict[int, float], avg_nav_by_year: dict[int, float]) -> float:
    """Average annual one-sided turnover: Σ sells / average NAV, averaged over years."""
    vals = [
        sell_notional_by_year.get(y, 0.0) / nav for y, nav in avg_nav_by_year.items() if nav > 0
    ]
    return float(np.mean(vals)) if vals else 0.0


def headline(
    r: pd.Series,
    rf: pd.Series | float = 0.0,
    benchmark: pd.Series | None = None,
) -> dict[str, float]:
    mdd, dd_days = max_drawdown(r)
    var95, cvar95 = var_cvar(r)
    out = {
        "twr": twr(r),
        "twr_ann": twr_annualized(r),
        "volatility": volatility(r),
        "sharpe": sharpe(r, rf),
        "sortino": sortino(r, rf),
        "max_drawdown": mdd,
        "max_drawdown_days": float(dd_days),
        "calmar": calmar(r),
        "var95": var95,
        "cvar95": cvar95,
    }
    if benchmark is not None:
        beta, te, ir = beta_te_ir(r, benchmark)
        out.update({"beta": beta, "tracking_error": te, "information_ratio": ir})
    return out
