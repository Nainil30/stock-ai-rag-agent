"""Fill model (SPEC 8.3): fill at the open of t+1 with slippage (buys pay up, sells get less)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

from stock_agent.portfolio.models import (
    LT_HOLDING_DAYS,
    QTY_EPS,
    Lot,
    Order,
    OrderStatus,
    PortfolioState,
    Realized,
    Term,
)


class InsufficientFundsError(Exception):
    """A buy would need borrowed money (R16)."""


@dataclass(frozen=True)
class BuyQuote:
    price: float
    qty: float
    cost: float


def floor_to(value: float, decimals: int) -> float:
    scale = 10.0**decimals
    return math.floor(value * scale + 1e-6) / scale


def buy_price(open_price: float, slippage_bps: float) -> float:
    return open_price * (1 + slippage_bps / 10_000)


def sell_price(open_price: float, slippage_bps: float) -> float:
    return open_price * (1 - slippage_bps / 10_000)


def quote_buy(notional: float, open_price: float, slippage_bps: float, decimals: int) -> BuyQuote:
    price = buy_price(open_price, slippage_bps)
    qty = floor_to(notional / price, decimals)
    return BuyQuote(price=price, qty=qty, cost=qty * price)


def fund(state: PortfolioState, amount: float) -> None:
    """Pay ``amount`` from cash first, then the T-bill reserve (SPEC §8.1)."""
    if amount > state.cash + state.tbill + 1e-9:
        raise InsufficientFundsError(f"need {amount:.2f}, have {state.cash + state.tbill:.2f}")
    from_cash = min(state.cash, amount)
    state.cash -= from_cash
    state.tbill -= amount - from_cash
    state.cash = max(state.cash, 0.0)
    state.tbill = max(state.tbill, 0.0)


def fill_buy(
    state: PortfolioState,
    order: Order,
    open_price: float,
    d: date,
    slippage_bps: float,
    decimals: int,
) -> Lot | None:
    """Fill a buy at ``open_price``; returns the new lot or ``None`` if qty rounds to 0."""
    if order.notional is None:
        raise ValueError("buy order without notional")
    q = quote_buy(order.notional, open_price, slippage_bps, decimals)
    if q.qty <= 0:
        order.status = OrderStatus.CANCELLED
        order.reason = (order.reason + "; qty rounds to 0").strip("; ")
        return None
    fund(state, q.cost)
    lot = Lot(
        id=state.new_lot_id(),
        ticker=order.ticker,
        qty=q.qty,
        basis_per_share=q.price,
        acquired_date=d,
        source_order_id=order.id,
        source_rule=order.rule_id,
    )
    state.lots.append(lot)
    order.status = OrderStatus.FILLED
    order.fill_price = q.price
    order.qty = q.qty
    order.notional = q.cost
    order.slippage_bps = slippage_bps
    order.fill_date = d
    return lot


def term_for(acquired: date, sold: date) -> Term:
    return "LT" if (sold - acquired).days > LT_HOLDING_DAYS else "ST"


def fill_sell(
    state: PortfolioState,
    order: Order,
    open_price: float,
    d: date,
    slippage_bps: float,
) -> Realized | None:
    """Sell ``order.qty`` from ``order.lot_id`` (whole lot if qty is None). Sells always fill."""
    if order.lot_id is None:
        raise ValueError("sell order without lot_id")
    lot = state.lot(order.lot_id)
    if not lot.is_open:
        order.status = OrderStatus.CANCELLED
        order.reason = (order.reason + "; lot already closed").strip("; ")
        return None
    qty = lot.qty if order.qty is None else min(order.qty, lot.qty)
    price = sell_price(open_price, slippage_bps)
    proceeds = qty * price
    basis = qty * lot.basis_per_share
    lot.qty -= qty
    if lot.qty <= QTY_EPS:
        lot.qty = 0.0
        lot.closed_date = d
    state.cash += proceeds
    realized = Realized(
        lot_id=lot.id,
        sell_order_id=order.id,
        sell_date=d,
        qty=qty,
        proceeds=proceeds,
        basis=basis,
        gain=proceeds - basis,
        term=term_for(lot.acquired_date, d),
        ticker=lot.ticker,
    )
    state.realized.append(realized)
    if not state.open_lots(lot.ticker):
        state.ever_exited.add(lot.ticker)
    order.status = OrderStatus.FILLED
    order.fill_price = price
    order.qty = qty
    order.notional = proceeds
    order.slippage_bps = slippage_bps
    order.fill_date = d
    return realized
