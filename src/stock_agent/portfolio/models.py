"""Portfolio domain objects (SPEC §8). Plain mutable dataclasses; the ledger persists them."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import Any, Literal

Side = Literal["buy", "sell"]
Term = Literal["ST", "LT"]
FlowKind = Literal["deposit", "withdrawal", "dividend", "interest", "tax_notional"]
EXTERNAL_FLOWS: frozenset[str] = frozenset({"deposit", "withdrawal"})
QTY_EPS = 1e-9
LT_HOLDING_DAYS = 365


class OrderStatus(StrEnum):
    PROPOSED = "proposed"
    APPROVED = "approved"
    REJECTED = "rejected"
    DEFERRED = "deferred"
    FILLED = "filled"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


OPEN_STATUSES = frozenset({OrderStatus.PROPOSED, OrderStatus.APPROVED, OrderStatus.DEFERRED})


@dataclass
class Lot:
    id: int
    ticker: str
    qty: float
    basis_per_share: float
    acquired_date: date
    source_order_id: int | None = None
    source_rule: str | None = None
    trimmed: bool = False
    closed_date: date | None = None

    @property
    def is_open(self) -> bool:
        return self.closed_date is None and self.qty > QTY_EPS

    @property
    def cost(self) -> float:
        return self.qty * self.basis_per_share


@dataclass
class Order:
    id: int
    created_at: date
    decision_date: date
    fill_date: date
    ticker: str
    side: Side
    notional: float | None = None
    qty: float | None = None
    lot_id: int | None = None
    parent_id: int | None = None
    tranche_idx: int | None = None
    rule_id: str | None = None
    intent_id: int | None = None
    status: OrderStatus = OrderStatus.PROPOSED
    reason: str = ""
    thesis: str | None = None
    memo_id: int | None = None
    approved_by: str | None = None
    approved_at: date | None = None
    fill_price: float | None = None
    slippage_bps: float = 0.0
    trace_id: str | None = None
    defer_count: int = 0
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def is_open(self) -> bool:
        return self.status in OPEN_STATUSES


@dataclass
class CashFlow:
    date: date
    amount: float
    kind: FlowKind
    id: int | None = None


@dataclass
class Realized:
    lot_id: int
    sell_order_id: int
    sell_date: date
    qty: float
    proceeds: float
    basis: float
    gain: float
    term: Term
    ticker: str = ""
    id: int | None = None


@dataclass
class WashWindow:
    ticker: str
    start_date: date
    end_date: date
    source_lot_id: int
    id: int | None = None

    def contains(self, d: date) -> bool:
        return self.start_date <= d <= self.end_date


@dataclass
class Intent:
    id: int
    ticker: str
    amount: float
    note: str
    created_at: date
    expires_at: date
    status: Literal["open", "filled", "rejected", "expired"] = "open"


@dataclass
class RuleEvent:
    run_id: str
    date: date
    rule_id: str
    ticker: str | None
    decision: Literal["fire", "pass", "block", "defer", "modify"]
    reason: str
    inputs: dict[str, Any]
    trace_id: str | None = None
    id: int | None = None


@dataclass
class NavPoint:
    date: date
    nav: float
    cash: float
    tbill: float
    holdings_value: float
    flows: float


@dataclass
class PortfolioState:
    profile: str
    cash: float = 0.0
    tbill: float = 0.0
    lots: list[Lot] = field(default_factory=list)
    orders: list[Order] = field(default_factory=list)
    intents: list[Intent] = field(default_factory=list)
    cash_flows: list[CashFlow] = field(default_factory=list)
    realized: list[Realized] = field(default_factory=list)
    wash_windows: list[WashWindow] = field(default_factory=list)
    nav_history: list[NavPoint] = field(default_factory=list)
    rule_events: list[RuleEvent] = field(default_factory=list)
    ever_exited: set[str] = field(default_factory=set)
    _next_lot: int = 1
    _next_order: int = 1
    _next_intent: int = 1

    def new_lot_id(self) -> int:
        i = self._next_lot
        self._next_lot += 1
        return i

    def new_order_id(self) -> int:
        i = self._next_order
        self._next_order += 1
        return i

    def new_intent_id(self) -> int:
        i = self._next_intent
        self._next_intent += 1
        return i

    def sync_counters(self) -> None:
        self._next_lot = max([lot.id for lot in self.lots], default=0) + 1
        self._next_order = max([o.id for o in self.orders], default=0) + 1
        self._next_intent = max([i.id for i in self.intents], default=0) + 1

    def open_lots(self, ticker: str | None = None) -> list[Lot]:
        return [lt for lt in self.lots if lt.is_open and (ticker is None or lt.ticker == ticker)]

    def lot(self, lot_id: int) -> Lot:
        for lt in self.lots:
            if lt.id == lot_id:
                return lt
        raise KeyError(f"lot {lot_id}")

    def order(self, order_id: int) -> Order:
        for o in self.orders:
            if o.id == order_id:
                return o
        raise KeyError(f"order {order_id}")

    def holdings(self) -> dict[str, float]:
        out: dict[str, float] = {}
        for lt in self.open_lots():
            out[lt.ticker] = out.get(lt.ticker, 0.0) + lt.qty
        return out

    def held_tickers(self) -> set[str]:
        return set(self.holdings())

    def in_wash_window(self, ticker: str, d: date) -> bool:
        return any(w.ticker == ticker and w.contains(d) for w in self.wash_windows)

    def open_orders(self, side: Side | None = None) -> list[Order]:
        return [o for o in self.orders if o.is_open and (side is None or o.side == side)]

    def add_flow(self, d: date, amount: float, kind: FlowKind) -> None:
        self.cash_flows.append(CashFlow(date=d, amount=amount, kind=kind))

    def external_flows_on(self, d: date) -> float:
        return sum(f.amount for f in self.cash_flows if f.date == d and f.kind in EXTERNAL_FLOWS)
