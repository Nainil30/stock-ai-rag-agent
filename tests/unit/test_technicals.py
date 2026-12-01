from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from stock_agent.research.technicals import classify_stage, ema, sma, technical_snapshot


def _series(values: np.ndarray) -> pd.Series:
    return pd.Series(values, index=pd.bdate_range("2020-01-01", periods=len(values)))


def test_sma_hand_computed() -> None:
    closes = _series(np.arange(1, 11, dtype=float))
    assert sma(closes, 5) == pytest.approx((6 + 7 + 8 + 9 + 10) / 5)
    assert sma(closes, 11) is None


def test_ema_matches_pandas_adjusted() -> None:
    closes = _series(np.linspace(10, 20, 30))
    assert ema(closes, 20) == pytest.approx(float(closes.ewm(span=20).mean().iloc[-1]))


def test_steady_uptrend_is_stage_2_with_breakout() -> None:
    snap = technical_snapshot(_series(np.linspace(50, 150, 260)))
    assert snap.stage == "stage_2_uptrend"
    assert snap.breakout is True
    assert snap.n_obs == 260


def test_steady_downtrend_is_stage_4() -> None:
    snap = technical_snapshot(_series(np.linspace(150, 50, 260)))
    assert snap.stage == "stage_4_downtrend"
    assert snap.breakout is False


def test_short_history_is_insufficient() -> None:
    snap = technical_snapshot(_series(np.linspace(10, 20, 120)))
    assert snap.stage == "insufficient_data"
    assert snap.sma50 is not None
    assert snap.sma200 is None


def test_nans_are_dropped() -> None:
    values = np.linspace(50, 150, 260)
    values[100] = np.nan
    snap = technical_snapshot(_series(values))
    assert snap.n_obs == 259


def test_empty_series_raises() -> None:
    with pytest.raises(ValueError, match="no closes"):
        technical_snapshot(pd.Series([], dtype=float))


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        ((110, 100, 90, 105, 100), "stage_2_uptrend"),
        ((95, 100, 105, 99, 97), "stage_1_base"),
        ((80, 90, 100, 85, 95), "stage_4_downtrend"),
        ((100, 105, 100, 99, 101), "stage_3_distribution"),
    ],
)
def test_classify_stage_order(args: tuple[float, ...], expected: str) -> None:
    assert classify_stage(*args) == expected
