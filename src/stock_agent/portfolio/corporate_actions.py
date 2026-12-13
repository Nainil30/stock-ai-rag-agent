"""Splits, dividends, T-bill interest and deposits (SPEC §8.1, §8.4)."""

from __future__ import annotations

from datetime import date

from stock_agent.portfolio.models import PortfolioState


def apply_split(state: PortfolioState, ticker: str, ratio: float) -> int:
    """Multiply qty and divide basis for every open lot of ``ticker``. Returns lots touched."""
    if ratio <= 0:
        raise ValueError("split ratio must be positive")
    n = 0
    for lot in state.open_lots(ticker):
        lot.qty *= ratio
        lot.basis_per_share /= ratio
        n += 1
    return n


def credit_dividend(state: PortfolioState, ticker: str, per_share: float, ex_date: date) -> float:
    """Credit cash for lots held before the ex-date (paid on ex-date: documented simplification)."""
    qty = sum(lt.qty for lt in state.open_lots(ticker) if lt.acquired_date < ex_date)
    amount = qty * per_share
    if amount > 0:
        state.cash += amount
        state.add_flow(ex_date, amount, "dividend")
    return amount


def accrue_tbill(state: PortfolioState, rf_daily: float, d: date) -> float:
    interest = state.tbill * rf_daily
    if interest:
        state.tbill += interest
        state.add_flow(d, interest, "interest")
    return interest


def deposit(state: PortfolioState, amount: float, d: date) -> None:
    if amount <= 0:
        return
    state.cash += amount
    state.add_flow(d, amount, "deposit")


def move_to_tbill(state: PortfolioState, amount: float) -> float:
    amount = min(amount, state.cash)
    if amount <= 0:
        return 0.0
    state.cash -= amount
    state.tbill += amount
    return amount
