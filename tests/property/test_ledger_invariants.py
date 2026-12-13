"""SPEC §8.5 invariants under random order/price sequences (hypothesis)."""

from __future__ import annotations

from datetime import date, timedelta

from hypothesis import given, settings
from hypothesis import strategies as st

from stock_agent.portfolio.corporate_actions import (
    accrue_tbill,
    apply_split,
    credit_dividend,
    deposit,
    move_to_tbill,
)
from stock_agent.portfolio.fills import InsufficientFundsError, fill_buy, fill_sell
from stock_agent.portfolio.models import Order, PortfolioState
from stock_agent.portfolio.valuation import nav, unrealized

TICKERS = ["AAA", "BBB", "CCC"]

action = st.one_of(
    st.tuples(st.just("buy"), st.sampled_from(TICKERS), st.floats(1, 5000)),
    st.tuples(st.just("sell"), st.integers(0, 20), st.floats(0.01, 1.0)),
    st.tuples(st.just("deposit"), st.just(""), st.floats(0, 2000)),
    st.tuples(st.just("split"), st.sampled_from(TICKERS), st.sampled_from([2.0, 3.0, 0.5])),
    st.tuples(st.just("dividend"), st.sampled_from(TICKERS), st.floats(0, 3)),
    st.tuples(st.just("sweep"), st.just(""), st.floats(0, 3000)),
    st.tuples(st.just("interest"), st.just(""), st.floats(0, 0.001)),
    st.tuples(st.just("move"), st.sampled_from(TICKERS), st.floats(0.5, 1.8)),
)


@settings(max_examples=150, deadline=None)
@given(st.lists(action, min_size=1, max_size=40), st.floats(0, 20))
def test_invariants_and_reconciliation(
    actions: list[tuple[str, object, float]], bps: float
) -> None:
    s = PortfolioState("prop", cash=10_000)
    px = dict.fromkeys(TICKERS, 100.0)

    def price(t: str, _d: date) -> float | None:
        return px[t]

    d = date(2020, 1, 2)
    nav0 = nav(s, price, d)
    unreal0 = unrealized(s, price, d)
    for kind, arg, x in actions:
        d += timedelta(days=1)
        if kind == "buy":
            o = Order(
                id=s.new_order_id(),
                created_at=d,
                decision_date=d - timedelta(days=1),
                fill_date=d,
                ticker=str(arg),
                side="buy",
                notional=x,
            )
            s.orders.append(o)
            try:
                fill_buy(s, o, px[o.ticker], d, bps, 6)
            except InsufficientFundsError:
                pass
        elif kind == "sell":
            lots = s.open_lots()
            if lots:
                lot = lots[int(str(arg)) % len(lots)]
                o = Order(
                    id=s.new_order_id(),
                    created_at=d,
                    decision_date=d,
                    fill_date=d,
                    ticker=lot.ticker,
                    side="sell",
                    lot_id=lot.id,
                    qty=lot.qty * x,
                )
                fill_sell(s, o, px[lot.ticker], d, bps)
        elif kind == "deposit":
            deposit(s, x, d)
        elif kind == "split":
            apply_split(s, str(arg), x)
            px[str(arg)] /= x
        elif kind == "dividend":
            credit_dividend(s, str(arg), x, d)
        elif kind == "sweep":
            move_to_tbill(s, x)
        elif kind == "interest":
            accrue_tbill(s, x, d)
        elif kind == "move":
            px[str(arg)] *= x

        assert s.cash >= -1e-9
        assert s.tbill >= -1e-9
        assert all(lt.qty >= 0 for lt in s.lots)
        assert all(
            o.fill_date > o.decision_date or o.side == "sell"
            for o in s.orders
            if o.status.value == "filled" and o.side == "buy"
        )

    flows = sum(f.amount for f in s.cash_flows if f.kind in ("deposit", "withdrawal"))
    income = sum(f.amount for f in s.cash_flows if f.kind in ("dividend", "interest"))
    realized = sum(r.gain for r in s.realized)
    d_unreal = unrealized(s, price, d) - unreal0
    lhs = nav(s, price, d) - nav0 - flows
    assert abs(lhs - (realized + d_unreal + income)) < 1e-6 * max(1.0, abs(lhs))
