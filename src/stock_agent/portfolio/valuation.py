"""Valuation: holdings value, NAV, ticker and sector weights (SPEC §8.1)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date

from stock_agent.portfolio.models import NavPoint, PortfolioState

PriceFn = Callable[[str, date], float | None]


def holdings_value(state: PortfolioState, price: PriceFn, d: date) -> float:
    total = 0.0
    for lot in state.open_lots():
        p = price(lot.ticker, d)
        if p is None:
            raise LookupError(f"no price for {lot.ticker} on {d}")
        total += lot.qty * p
    return total


def nav(state: PortfolioState, price: PriceFn, d: date) -> float:
    return state.cash + state.tbill + holdings_value(state, price, d)


def ticker_values(state: PortfolioState, price: PriceFn, d: date) -> dict[str, float]:
    out: dict[str, float] = {}
    for lot in state.open_lots():
        p = price(lot.ticker, d)
        if p is None:
            raise LookupError(f"no price for {lot.ticker} on {d}")
        out[lot.ticker] = out.get(lot.ticker, 0.0) + lot.qty * p
    return out


def sector_weights(
    state: PortfolioState, price: PriceFn, sector: Callable[[str], str], d: date
) -> dict[str, float]:
    total = nav(state, price, d)
    out: dict[str, float] = {}
    if total <= 0:
        return out
    for ticker, value in ticker_values(state, price, d).items():
        s = sector(ticker)
        out[s] = out.get(s, 0.0) + value / total
    return out


def unrealized(state: PortfolioState, price: PriceFn, d: date) -> float:
    total = 0.0
    for lot in state.open_lots():
        p = price(lot.ticker, d)
        if p is None:
            raise LookupError(f"no price for {lot.ticker} on {d}")
        total += lot.qty * (p - lot.basis_per_share)
    return total


def snapshot(state: PortfolioState, price: PriceFn, d: date) -> NavPoint:
    hv = holdings_value(state, price, d)
    point = NavPoint(
        date=d,
        nav=state.cash + state.tbill + hv,
        cash=state.cash,
        tbill=state.tbill,
        holdings_value=hv,
        flows=state.external_flows_on(d),
    )
    state.nav_history = [p for p in state.nav_history if p.date != d]
    state.nav_history.append(point)
    return point
