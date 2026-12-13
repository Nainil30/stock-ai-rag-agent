"""Conflict test matrix C1-C14 (SPEC §9.4)."""

from __future__ import annotations

from datetime import date

import pytest

from stock_agent.portfolio.models import Order, OrderStatus, PortfolioState, WashWindow
from stock_agent.rules.engine import Engine
from stock_agent.rules.precedence import REGISTRY
from stock_agent.rules.schema import OrderDraft, RuleSet
from tests.world import Blackout, Memos, World, default_rules, holding, memo


def run_days(eng: Engine, state: PortfolioState, start: date, end: date) -> None:
    for d in eng.calendar.range(start, end):
        eng.run_day(state, d)


def filled(state: PortfolioState, ticker: str, side: str = "buy") -> list[Order]:
    return [
        o
        for o in state.orders
        if o.ticker == ticker
        and o.side == side
        and o.status is OrderStatus.FILLED
        and not o.meta.get("container")
    ]


def events(state: PortfolioState, rule_id: str, decision: str) -> list[str]:
    return [e.reason for e in state.rule_events if e.rule_id == rule_id and e.decision == decision]


def no_r13() -> RuleSet:
    return default_rules().with_disabled("R13")


def test_c1_first_trading_day_in_fomc_week_defers_r01() -> None:
    w = World()
    eng = w.engine(no_r13(), blackouts=Blackout(weeks={(2021, 5)}))  # Feb 1-5 2021
    s = PortfolioState("t", cash=10_000)
    run_days(eng, s, date(2021, 1, 29), date(2021, 2, 9))
    fills = filled(s, "VOO")
    assert [o.fill_date for o in fills] == [date(2021, 2, 8)]
    assert events(s, "R08", "defer")


def test_c1_skip_cancels_r01() -> None:
    w = World()
    rules = no_r13().with_params("R08", dca_behavior="skip")
    eng = w.engine(rules, blackouts=Blackout(weeks={(2021, 5)}))
    s = PortfolioState("t", cash=10_000)
    run_days(eng, s, date(2021, 1, 29), date(2021, 2, 9))
    assert filled(s, "VOO") == []
    assert events(s, "R08", "block")


def test_c2_deferred_tranche_does_not_shift_siblings() -> None:
    w = World()
    eng = w.engine(blackouts=Blackout(dates={date(2021, 2, 2)}))
    s = PortfolioState("t", cash=10_000)
    run_days(eng, s, date(2021, 1, 29), date(2021, 2, 5))
    kids = sorted(
        (o for o in s.orders if o.parent_id is not None), key=lambda o: o.tranche_idx or 0
    )
    assert [o.status for o in kids] == [OrderStatus.FILLED] * 3
    assert [o.fill_date for o in kids] == [date(2021, 2, 1), date(2021, 2, 3), date(2021, 2, 3)]


def test_c3_doubled_amount_locked_then_deferred() -> None:
    w = World()
    w.price("VOO", date(2021, 1, 29), 100)
    w.price_from("VOO", date(2021, 2, 26), 94)
    eng = w.engine(blackouts=Blackout(weeks={(2021, 9)}))  # Mar 1-5 2021
    s = PortfolioState("t", cash=10_000)
    run_days(eng, s, date(2021, 2, 26), date(2021, 3, 12))
    fills = filled(s, "VOO")
    assert sum(o.notional or 0 for o in fills) == pytest.approx(200, abs=0.01)
    assert min(o.fill_date for o in fills) == date(2021, 3, 8)


def test_c4_harvested_ticker_dividend_stays_cash() -> None:
    w = World()
    w.price_from("AAPL", date(2021, 11, 1), 100)
    w.dividend("AAPL", date(2021, 12, 20), 1.0)
    s = PortfolioState("t", cash=100_000)
    holding(s, "AAPL", 30, 120, date(2021, 3, 1))  # loss 600, within stop
    holding(s, "AAPL", 10, 50, date(2021, 3, 1))  # gain, kept
    eng = w.engine()
    run_days(eng, s, date(2021, 12, 1), date(2021, 12, 21))
    assert len(filled(s, "AAPL", "sell")) == 1
    assert s.wash_windows and s.wash_windows[0].ticker == "AAPL"
    assert filled(s, "AAPL", "buy") == []
    assert any(f.kind == "dividend" and f.amount == pytest.approx(10) for f in s.cash_flows)


def test_c5_stop_loss_and_trim_same_ticker_same_day() -> None:
    w = World()
    s = PortfolioState("t", cash=100_000)
    stop = holding(s, "JPM", 6, 200, date(2020, 1, 2))
    trim = holding(s, "JPM", 9, 30, date(2020, 1, 2))
    eng = w.engine()
    run_days(eng, s, date(2021, 1, 28), date(2021, 1, 29))
    sells = {o.lot_id: o.qty for o in filled(s, "JPM", "sell")}
    assert sells == {stop.id: pytest.approx(6), trim.id: pytest.approx(3)}
    assert trim.qty == pytest.approx(6) and trim.trimmed and not stop.is_open


@pytest.mark.parametrize(("msft_qty", "expected_msft_sold"), [(10, 0.0), (20, 500.0)])
def test_c6_stop_loss_runs_before_cap_tech(msft_qty: int, expected_msft_sold: float) -> None:
    w = World()
    s = PortfolioState("t", cash=2000)
    holding(s, "AAPL", 10, 200, date(2020, 1, 2))  # stop-loss lot (value 1000)
    holding(s, "MSFT", msft_qty, 90, date(2020, 1, 2))
    eng = w.engine(default_rules().with_disabled("R06"))
    ctx = eng.context(s, date(2021, 1, 28))
    eng.decide(s, ctx)
    msft = [o for o in s.orders if o.ticker == "MSFT" and o.side == "sell"]
    assert sum((o.qty or 0) * 100 for o in msft) == pytest.approx(expected_msft_sold)
    assert any(o.ticker == "AAPL" and o.rule_id == "R10" for o in s.orders)


@pytest.mark.parametrize(("cash", "tbill", "allowed"), [(50, 1150, True), (1000, 0, False)])
def test_c7_monday_r01_after_friday_sweep(cash: float, tbill: float, allowed: bool) -> None:
    w = World()
    s = PortfolioState("t", cash=cash, tbill=tbill)
    holding(s, "VOO", 90, 100, date(2020, 1, 2))
    eng = w.engine(no_r13())
    run_days(eng, s, date(2021, 1, 29), date(2021, 2, 1))  # Fri sweep + decision, Mon fill
    assert bool(filled(s, "VOO")) is allowed
    if allowed:
        assert s.cash == pytest.approx(0) and s.tbill == pytest.approx(cash + tbill - 100)
    else:
        assert events(s, "R05", "block")


def test_c8_intent_blocked_before_earnings_then_fills_after_report() -> None:
    w = World()
    w.report("AAPL", date(2021, 1, 27))  # next estimated 2021-04-28
    w.report("AAPL", date(2021, 4, 28))  # the actual report, known once filed
    eng = w.engine(no_r13(), memos=Memos({"AAPL": memo("AAPL", date(2021, 4, 27))}))
    s = PortfolioState("t", cash=100_000)
    eng.add_intent(s, "AAPL", 1000, "quality compounder", date(2021, 4, 20))
    run_days(eng, s, date(2021, 4, 20), date(2021, 4, 30))
    assert events(s, "R09", "block")
    assert [o.fill_date for o in filled(s, "AAPL")] == [date(2021, 4, 29)]
    assert s.intents[0].status == "filled"


def test_c9_second_new_ticker_waits_for_next_iso_week() -> None:
    w = World()
    w.no_reports_soon("AAPL", "MSFT")
    memos = Memos({t: memo(t, date(2021, 1, 10)) for t in ("AAPL", "MSFT")})
    memos.memos["MSFT"] = memo("MSFT", date(2021, 1, 14))
    eng = w.engine(no_r13(), memos=memos)
    s = PortfolioState("t", cash=100_000)
    eng.add_intent(s, "AAPL", 1000, "", date(2021, 1, 11))
    eng.add_intent(s, "MSFT", 1000, "", date(2021, 1, 11))
    run_days(eng, s, date(2021, 1, 11), date(2021, 1, 20))
    assert [o.fill_date for o in filled(s, "AAPL")] == [date(2021, 1, 12)]
    assert [o.fill_date for o in filled(s, "MSFT")] == [date(2021, 1, 19)]
    assert events(s, "R14", "defer")


@pytest.mark.parametrize(
    ("close", "wash", "expected", "by"),
    [(95.0, False, "block", "R11"), (110.0, True, "block", "R17"), (110.0, False, "pass", None)],
)
def test_c10_rebuy_after_stop_loss(close: float, wash: bool, expected: str, by: str | None) -> None:
    w = World()
    w.no_reports_soon("AAPL")
    d, f = date(2021, 6, 1), date(2021, 6, 2)
    w.price("AAPL", d, close)
    eng = w.engine(no_r13(), memos=Memos({"AAPL": memo("AAPL", d)}))
    s = PortfolioState("t", cash=100_000)
    s.ever_exited.add("AAPL")
    if wash:
        s.wash_windows.append(WashWindow("AAPL", date(2021, 5, 15), date(2021, 6, 14), 1))
    ctx = eng.context(s, d)
    draft = OrderDraft(
        ticker="AAPL", side="buy", decision_date=d, fill_date=f, notional=1000, intent_id=1
    )
    outcome = eng._evaluate_buy(s, ctx, draft, None)
    assert outcome.decision == expected
    assert outcome.blocked_by == by


def test_c11_profitability_is_point_in_time() -> None:
    w = World(
        start=date(2016, 1, 4),
        end=date(2018, 12, 31),
        base={"VOO": 100.0, "XYZ": 10.0},
        sectors={"VOO": "Index", "XYZ": "Industrials"},
    )
    w.facts = []
    from tests.factories import fact

    w.facts.append(
        fact(
            "NetIncomeLoss",
            -100,
            date(2015, 1, 1),
            date(2015, 12, 31),
            date(2016, 2, 15),
            ticker="XYZ",
            form="10-K",
            fp="FY",
            accn="a",
        )
    )
    w.facts.append(
        fact(
            "NetIncomeLoss",
            200,
            date(2017, 1, 1),
            date(2017, 12, 31),
            date(2018, 2, 15),
            ticker="XYZ",
            form="10-K",
            fp="FY",
            accn="b",
        )
    )
    rules = default_rules()
    s = PortfolioState("t", cash=1000)
    spec = rules.get("R19")
    assert spec is not None

    def decide(d: date) -> str:
        ctx = w.engine(rules, watchlist={"XYZ"}).context(s, d)
        draft = OrderDraft(
            ticker="XYZ", side="buy", decision_date=d, fill_date=d, notional=1, intent_id=1
        )
        return REGISTRY["R19"](ctx, spec, draft).decision

    assert decide(date(2016, 6, 1)) == "block"
    assert decide(date(2018, 3, 1)) == "pass"


def test_c12_chasing_block_lifts_as_window_rolls() -> None:
    w = World()
    w.path("AAPL", date(2021, 1, 4), [100, 104, 110, 120, 130, 135, 133, 130, 131, 133, 135])
    rules = default_rules()
    spec = rules.get("R04")
    assert spec is not None
    s = PortfolioState("t", cash=1000)

    def decide(d: date) -> str:
        ctx = w.engine(rules).context(s, d)
        draft = OrderDraft(
            ticker="AAPL", side="buy", decision_date=d, fill_date=d, notional=1, intent_id=1
        )
        return REGISTRY["R04"](ctx, spec, draft).decision

    assert decide(date(2021, 1, 11)) == "block"  # 135/100
    assert decide(date(2021, 1, 19)) == "pass"  # 135/108-ish: window rolled


def test_c13_buy_that_cannot_be_funded_at_open_is_deferred() -> None:
    w = World()
    eng = w.engine(no_r13().with_disabled("R05"))
    s = PortfolioState("t", cash=1000)
    d = date(2021, 3, 2)
    for i in (1, 2):
        s.orders.append(
            Order(
                id=i,
                created_at=d,
                decision_date=d,
                fill_date=date(2021, 3, 3),
                ticker="JPM",
                side="buy",
                notional=600,
                intent_id=i,
                status=OrderStatus.APPROVED,
            )
        )
    eng.start_day(s, date(2021, 3, 3))
    assert [o.status for o in s.orders] == [OrderStatus.FILLED, OrderStatus.DEFERRED]
    assert s.cash >= 0
    assert events(s, "R16", "defer")


def test_c14_recent_dca_buy_blocks_harvest() -> None:
    w = World()
    w.price_from("AAPL", date(2021, 11, 1), 80)
    s = PortfolioState("t", cash=0)
    holding(s, "AAPL", 30, 100, date(2021, 3, 1))
    s.orders.append(
        Order(
            id=1,
            created_at=date(2021, 11, 19),
            decision_date=date(2021, 11, 19),
            fill_date=date(2021, 11, 22),
            ticker="AAPL",
            side="buy",
            notional=100,
            intent_id=1,
            status=OrderStatus.FILLED,
        )
    )
    rules = default_rules()
    spec = rules.get("R17")
    assert spec is not None
    res = REGISTRY["R17"](w.engine(rules).context(s, date(2021, 12, 1)), spec, None)
    assert res.decision == "pass" and res.inputs["skipped_wash_risk"] == ["AAPL"]
