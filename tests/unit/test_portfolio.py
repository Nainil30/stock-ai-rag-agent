from __future__ import annotations

from datetime import date

import pytest

from stock_agent.portfolio.corporate_actions import (
    accrue_tbill,
    apply_split,
    credit_dividend,
    deposit,
    move_to_tbill,
)
from stock_agent.portfolio.fills import InsufficientFundsError, fill_buy, fill_sell, fund
from stock_agent.portfolio.ledger import Ledger
from stock_agent.portfolio.models import Order, OrderStatus, PortfolioState, RuleEvent
from stock_agent.portfolio.tax import TaxRates, compute_taxes
from stock_agent.portfolio.valuation import nav, sector_weights, snapshot

D1, D2 = date(2020, 1, 2), date(2021, 6, 1)


def _buy(state: PortfolioState, ticker: str, notional: float, d: date = D1) -> Order:
    o = Order(
        id=state.new_order_id(),
        created_at=d,
        decision_date=d,
        fill_date=d,
        ticker=ticker,
        side="buy",
        notional=notional,
        rule_id="R01",
        status=OrderStatus.APPROVED,
    )
    state.orders.append(o)
    return o


def test_buy_pays_slippage_and_rounds_down() -> None:
    s = PortfolioState("t", cash=1000)
    lot = fill_buy(s, _buy(s, "VOO", 100), open_price=300.0, d=D1, slippage_bps=5, decimals=6)
    assert lot is not None
    assert lot.basis_per_share == pytest.approx(300.15)
    assert lot.qty == pytest.approx(0.333166, abs=1e-6)
    assert s.cash == pytest.approx(1000 - lot.qty * 300.15)
    assert s.orders[0].status is OrderStatus.FILLED


def test_funding_uses_cash_then_tbills_and_never_borrows() -> None:
    s = PortfolioState("t", cash=30, tbill=100)
    fund(s, 50)
    assert (s.cash, s.tbill) == (0, 80)
    with pytest.raises(InsufficientFundsError):
        fund(s, 81)


def test_sell_realizes_gain_with_term_and_marks_exit() -> None:
    s = PortfolioState("t", cash=1000)
    lot = fill_buy(s, _buy(s, "AAPL", 500), 100.0, D1, 0, 6)
    assert lot is not None
    sell = Order(
        id=s.new_order_id(),
        created_at=D2,
        decision_date=D2,
        fill_date=D2,
        ticker="AAPL",
        side="sell",
        lot_id=lot.id,
        rule_id="R10",
    )
    r = fill_sell(s, sell, 150.0, D2, slippage_bps=10)
    assert r is not None
    assert r.term == "LT"
    assert r.gain == pytest.approx(5 * 150 * 0.999 - 500)
    assert not lot.is_open
    assert "AAPL" in s.ever_exited


def test_partial_sell_keeps_lot_open() -> None:
    s = PortfolioState("t", cash=1000)
    lot = fill_buy(s, _buy(s, "AAPL", 300), 100.0, D1, 0, 6)
    assert lot is not None
    sell = Order(
        id=s.new_order_id(),
        created_at=D1,
        decision_date=D1,
        fill_date=D1,
        ticker="AAPL",
        side="sell",
        lot_id=lot.id,
        qty=1.0,
    )
    r = fill_sell(s, sell, 100.0, date(2020, 3, 1), 0)
    assert r is not None and r.term == "ST"
    assert lot.qty == pytest.approx(2.0)
    assert "AAPL" not in s.ever_exited


def test_split_dividend_interest_deposit() -> None:
    s = PortfolioState("t", cash=1000)
    lot = fill_buy(s, _buy(s, "AAPL", 400), 400.0, D1, 0, 6)
    assert lot is not None
    assert apply_split(s, "AAPL", 4) == 1
    assert (lot.qty, lot.basis_per_share) == (4.0, 100.0)
    assert credit_dividend(s, "AAPL", 0.5, date(2020, 2, 1)) == 2.0
    assert credit_dividend(s, "AAPL", 0.5, D1) == 0.0  # bought on ex-date: not entitled
    assert move_to_tbill(s, 100) == 100
    assert accrue_tbill(s, 0.001, D1) == pytest.approx(0.1)
    deposit(s, 500, D2)
    assert s.external_flows_on(D2) == 500
    kinds = sorted(f.kind for f in s.cash_flows)
    assert kinds == ["deposit", "dividend", "interest"]


def test_valuation_and_sector_weights() -> None:
    s = PortfolioState("t", cash=500)
    fill_buy(s, _buy(s, "MSFT", 250), 100.0, D1, 0, 6)
    fill_buy(s, _buy(s, "JPM", 250), 50.0, D1, 0, 6)
    px = {"MSFT": 110.0, "JPM": 50.0}

    def price(t: str, _d: date) -> float | None:
        return px[t]

    assert nav(s, price, D1) == pytest.approx(275 + 250)
    w = sector_weights(s, price, {"MSFT": "Technology", "JPM": "Financials"}.__getitem__, D1)
    assert w["Technology"] == pytest.approx(275 / 525)
    point = snapshot(s, price, D1)
    assert point.holdings_value == pytest.approx(525)


def test_tax_netting_offset_and_carryforward() -> None:
    from stock_agent.portfolio.models import CashFlow, Realized

    rates = TaxRates(short_term=0.24, long_term=0.15, loss_offset_cap=3000)
    realized = [
        Realized(1, 1, date(2020, 5, 1), 1, 0, 0, gain=-10_000, term="ST"),
        Realized(2, 2, date(2020, 6, 1), 1, 0, 0, gain=2_000, term="LT"),
        Realized(3, 3, date(2021, 6, 1), 1, 0, 0, gain=8_000, term="LT"),
    ]
    flows = [
        CashFlow(date(2021, 3, 1), 100, "dividend"),
        CashFlow(date(2021, 3, 1), 50, "interest"),
    ]
    y2020, y2021 = compute_taxes(realized, flows, rates)
    assert y2020.ordinary_offset == 3000
    assert y2020.carry_out == 5000
    assert y2020.tax == pytest.approx(-3000 * 0.24)
    # 2021: carry 5000 absorbs LT via netting → 3000 LT taxable
    assert y2021.carry_in == 5000
    assert y2021.tax == pytest.approx(3000 * 0.15 + 100 * 0.15 + 50 * 0.24)


def test_ledger_round_trip(tmp_path: object) -> None:
    ledger = Ledger(":memory:")
    s = ledger.create_account("personal", 1000)
    lot = fill_buy(s, _buy(s, "VOO", 100), 300.0, D1, 5, 6)
    assert lot is not None
    s.orders[0].meta["locked_multiplier"] = 2
    s.ever_exited.add("XYZ")
    s.rule_events.append(
        RuleEvent("personal:2020-01-02", D1, "R01", "VOO", "fire", "monthly", {"amount": 100})
    )
    deposit(s, 500, D1)
    ledger.save_state(s)
    loaded = ledger.load_state("personal")
    assert loaded.cash == pytest.approx(s.cash)
    assert loaded.lots[0].qty == pytest.approx(lot.qty)
    assert loaded.orders[0].status is OrderStatus.FILLED
    assert loaded.orders[0].meta == {"locked_multiplier": 2}
    assert loaded.ever_exited == {"XYZ"}
    assert loaded.new_order_id() == 2
    assert ledger.events("personal")[0]["rule_id"] == "R01"
    ledger.save_state(loaded)  # events are not duplicated on re-save
    assert len(ledger.events("personal")) == 1
