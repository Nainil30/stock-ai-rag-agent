"""Stationary block bootstrap CIs (SPEC §13.5): mean block 20 days, 2,000 resamples, fixed seed.

Paired differences resample the same indices for both series, so CI(ΔSharpe) reflects the
correlation between strategy and baseline.
"""

from __future__ import annotations

import math
from collections.abc import Callable

import numpy as np
import pandas as pd
from arch.bootstrap import StationaryBootstrap

TRADING_DAYS = 252
BLOCK = 20
REPS = 2000
SEED = 20151231

MetricFn = Callable[[np.ndarray, np.ndarray], float]


def _ann_twr(r: np.ndarray, _rf: np.ndarray) -> float:
    total = float(np.prod(1 + r) - 1)
    return (1 + total) ** (TRADING_DAYS / len(r)) - 1 if total > -1 else -1.0


def _vol(r: np.ndarray, _rf: np.ndarray) -> float:
    return float(np.std(r, ddof=1) * math.sqrt(TRADING_DAYS))


def _sharpe(r: np.ndarray, rf: np.ndarray) -> float:
    ex = r - rf
    sd = np.std(ex, ddof=1)
    return float(np.mean(ex) / sd * math.sqrt(TRADING_DAYS)) if sd > 0 else float("nan")


def _sortino(r: np.ndarray, rf: np.ndarray) -> float:
    ex = r - rf
    dd = math.sqrt(float(np.mean(np.minimum(ex, 0) ** 2)))
    return float(np.mean(ex) / dd * math.sqrt(TRADING_DAYS)) if dd > 0 else float("nan")


def _mdd(r: np.ndarray, _rf: np.ndarray) -> float:
    idx = np.cumprod(1 + r)
    peak = np.maximum.accumulate(np.concatenate([[1.0], idx]))[1:]
    return float(np.min(idx / peak - 1))


def _calmar(r: np.ndarray, rf: np.ndarray) -> float:
    mdd = _mdd(r, rf)
    return _ann_twr(r, rf) / abs(mdd) if mdd < 0 else float("nan")


def _cvar(r: np.ndarray, _rf: np.ndarray) -> float:
    q = np.quantile(r, 0.05)
    tail = r[r <= q]
    return float(tail.mean()) if len(tail) else float(q)


METRICS: dict[str, MetricFn] = {
    "twr_ann": _ann_twr,
    "volatility": _vol,
    "sharpe": _sharpe,
    "sortino": _sortino,
    "max_drawdown": _mdd,
    "calmar": _calmar,
    "cvar95": _cvar,
}


def _align(r: pd.Series, rf: pd.Series | None) -> tuple[np.ndarray, np.ndarray]:
    rr = r.to_numpy(dtype=float)
    rfa = (
        rf.reindex(r.index).ffill().fillna(0.0).to_numpy(dtype=float)
        if rf is not None
        else np.zeros_like(rr)
    )
    return rr, rfa


def metric_cis(
    r: pd.Series,
    rf: pd.Series | None = None,
    reps: int = REPS,
    block: int = BLOCK,
    seed: int = SEED,
    metrics: dict[str, MetricFn] | None = None,
) -> dict[str, tuple[float, float, float]]:
    """{metric: (point, ci_low, ci_high)} with 95% percentile intervals."""
    metrics = metrics or METRICS
    rr, rfa = _align(r, rf)
    names = list(metrics)

    def stat(x: np.ndarray, y: np.ndarray) -> np.ndarray:
        return np.array([metrics[n](x, y) for n in names])

    point = stat(rr, rfa)
    bs = StationaryBootstrap(block, rr, rfa, seed=seed)
    draws = bs.apply(stat, reps)
    lo = np.nanpercentile(draws, 2.5, axis=0)
    hi = np.nanpercentile(draws, 97.5, axis=0)
    return {n: (float(point[i]), float(lo[i]), float(hi[i])) for i, n in enumerate(names)}


def paired_diff_cis(
    r_a: pd.Series,
    r_b: pd.Series,
    rf: pd.Series | None = None,
    reps: int = REPS,
    block: int = BLOCK,
    seed: int = SEED,
    metrics: dict[str, MetricFn] | None = None,
) -> dict[str, tuple[float, float, float]]:
    """CIs of metric(a) − metric(b) under paired resampling (same indices)."""
    metrics = metrics or METRICS
    idx = r_a.index.intersection(r_b.index)
    a, rfa = _align(r_a.loc[idx], rf)
    b = r_b.loc[idx].to_numpy(dtype=float)
    names = list(metrics)

    def stat(x: np.ndarray, y: np.ndarray, z: np.ndarray) -> np.ndarray:
        return np.array([metrics[n](x, z) - metrics[n](y, z) for n in names])

    point = stat(a, b, rfa)
    bs = StationaryBootstrap(block, a, b, rfa, seed=seed)
    draws = bs.apply(stat, reps)
    lo = np.nanpercentile(draws, 2.5, axis=0)
    hi = np.nanpercentile(draws, 97.5, axis=0)
    return {n: (float(point[i]), float(lo[i]), float(hi[i])) for i, n in enumerate(names)}


def significant(ci: tuple[float, float, float]) -> bool:
    _, lo, hi = ci
    return bool(lo > 0 or hi < 0)
