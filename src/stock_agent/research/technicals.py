"""Technical snapshot and Weinstein stage, ported from the original ``agents/technical_agent.py``.

Pure functions over a close-price series that the caller has already truncated at ``as_of``
(the PIT accessors in phase A2 guarantee that). Classification order and thresholds are kept
from the original:

1. Stage 2 (uptrend)      last > SMA50 > SMA200
2. Stage 1 (base)         EMA20 > EMA50 and last < EMA20
3. Stage 4 (downtrend)    last < EMA50 < SMA200
4. Stage 3 (distribution) otherwise

Added: fewer than 200 valid closes returns ``insufficient_data`` instead of silently averaging
a shorter window.
"""

from __future__ import annotations

from typing import Literal

import pandas as pd
from pydantic import BaseModel, ConfigDict

SMA_SHORT = 50
SMA_LONG = 200
EMA_SHORT = 20
EMA_LONG = 50
BREAKOUT_WINDOW = 10

Stage = Literal[
    "stage_1_base",
    "stage_2_uptrend",
    "stage_3_distribution",
    "stage_4_downtrend",
    "insufficient_data",
]


class TechnicalSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)

    last: float
    sma50: float | None
    sma200: float | None
    ema20: float | None
    ema50: float | None
    breakout: bool
    stage: Stage
    n_obs: int


def sma(closes: pd.Series, window: int) -> float | None:
    """Simple moving average of the last ``window`` closes; ``None`` if not enough data."""
    clean = closes.dropna()
    if len(clean) < window:
        return None
    return float(clean.iloc[-window:].mean())


def ema(closes: pd.Series, span: int) -> float | None:
    """Exponential moving average (pandas ``adjust=True``, as in the original)."""
    clean = closes.dropna()
    if len(clean) < span:
        return None
    return float(clean.ewm(span=span).mean().iloc[-1])


def classify_stage(last: float, sma50: float, sma200: float, ema20: float, ema50: float) -> Stage:
    if last > sma50 > sma200:
        return "stage_2_uptrend"
    if ema20 > ema50 and last < ema20:
        return "stage_1_base"
    if last < ema50 < sma200:
        return "stage_4_downtrend"
    return "stage_3_distribution"


def technical_snapshot(closes: pd.Series) -> TechnicalSnapshot:
    """Compute moving averages, a 10-day breakout flag and the Weinstein stage."""
    clean = closes.dropna()
    if clean.empty:
        raise ValueError("no closes")
    last = float(clean.iloc[-1])

    sma50 = sma(clean, SMA_SHORT)
    sma200 = sma(clean, SMA_LONG)
    ema20 = ema(clean, EMA_SHORT)
    ema50 = ema(clean, EMA_LONG)

    # Breakout: last close above the highest of the previous BREAKOUT_WINDOW - 1 closes.
    prior = clean.iloc[-BREAKOUT_WINDOW:-1]
    breakout = bool(len(prior) > 0 and last > float(prior.max()))

    if sma50 is None or sma200 is None or ema20 is None or ema50 is None:
        stage: Stage = "insufficient_data"
    else:
        stage = classify_stage(last, sma50, sma200, ema20, ema50)

    return TechnicalSnapshot(
        last=last,
        sma50=sma50,
        sma200=sma200,
        ema20=ema20,
        ema50=ema50,
        breakout=breakout,
        stage=stage,
        n_obs=len(clean),
    )
