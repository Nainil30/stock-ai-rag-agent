"""Copilot verdict policy (SPEC §11.4) — computed by code, never by the LLM.

adopt:        on out-of-sample, the 95% CI of ΔSharpe (candidate − current) excludes 0 on the
              positive side AND ΔMaxDD is not worse by more than 2 percentage points;
reject:       the ΔSharpe CI is entirely negative;
inconclusive: otherwise.
"""

from __future__ import annotations

from typing import Literal

Verdict = Literal["adopt", "reject", "inconclusive"]
MAX_DD_TOLERANCE = 0.02


def verdict(d_sharpe: tuple[float, float, float], d_max_dd: tuple[float, float, float]) -> Verdict:
    _, lo, hi = d_sharpe
    dd_point = d_max_dd[0]  # max drawdown is negative; a negative Δ means a deeper drawdown
    if lo > 0 and dd_point >= -MAX_DD_TOLERANCE:
        return "adopt"
    if hi < 0:
        return "reject"
    return "inconclusive"
