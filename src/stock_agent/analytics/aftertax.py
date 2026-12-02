"""After-tax analytics (SPEC §13.6): shadow after-tax NAV and harvested-loss value.

Tax is computed per calendar year by ``portfolio.tax`` and subtracted cumulatively from the NAV
series from each year's last trading day onward. Cash is never touched, so rules are unaffected.
"""

from __future__ import annotations

import pandas as pd

from stock_agent.portfolio.models import PortfolioState
from stock_agent.portfolio.tax import TaxRates, TaxYear, compute_taxes


def after_tax_nav(
    nav: pd.Series, state: PortfolioState, rates: TaxRates
) -> tuple[pd.Series, list[TaxYear]]:
    years = compute_taxes(state.realized, state.cash_flows, rates)
    adjusted = nav.astype(float).copy()
    idx = pd.Index(nav.index)
    cumulative = 0.0
    for ty in years:
        in_year = [d for d in idx if d.year == ty.year]
        if not in_year:
            continue
        cumulative += ty.tax
        last = in_year[-1]
        adjusted.loc[[d for d in idx if d >= last]] -= ty.tax
    return adjusted, years


def harvested_loss_value(state: PortfolioState, rates: TaxRates) -> dict[str, float]:
    """Direct estimate: losses realised by R17 × the rate they offset (ST losses at ST rate)."""
    harvest_orders = {o.id for o in state.orders if o.rule_id == "R17"}
    st = sum(
        -r.gain
        for r in state.realized
        if r.sell_order_id in harvest_orders and r.term == "ST" and r.gain < 0
    )
    lt = sum(
        -r.gain
        for r in state.realized
        if r.sell_order_id in harvest_orders and r.term == "LT" and r.gain < 0
    )
    return {
        "harvested_st_loss": st,
        "harvested_lt_loss": lt,
        "estimated_tax_value": st * rates.short_term + lt * rates.long_term,
        "harvest_sales": float(len(harvest_orders)),
    }
