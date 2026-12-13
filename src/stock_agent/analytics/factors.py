"""Fama-French 5 + momentum regression (SPEC §13.7, optional): OLS with Newey-West (lags=5)."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
import statsmodels.api as sm

FACTORS = ["mkt_rf", "smb", "hml", "rmw", "cma", "mom"]


def factor_regression(r: pd.Series, factors: pd.DataFrame, lags: int = 5) -> dict[str, Any] | None:
    if factors.empty:
        return None
    f = factors.set_index("date")
    idx = r.index.intersection(f.index)
    if len(idx) < 60:
        return None
    y = r.loc[idx] - f.loc[idx, "rf"]
    x = sm.add_constant(f.loc[idx, FACTORS])
    model = sm.OLS(y.astype(float), x.astype(float)).fit(cov_type="HAC", cov_kwds={"maxlags": lags})
    return {
        "n": len(idx),
        "alpha_ann": float(model.params["const"] * 252),
        "alpha_t": float(model.tvalues["const"]),
        "betas": {k: float(model.params[k]) for k in FACTORS},
        "t_stats": {k: float(model.tvalues[k]) for k in FACTORS},
        "r2": float(model.rsquared),
        "resid_vol_ann": float(np.std(model.resid, ddof=1) * np.sqrt(252)),
    }
