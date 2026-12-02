"""Each rule: fires / doesn't / edge (SPEC §18)."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError

from stock_agent.portfolio.models import Order, OrderStatus, PortfolioState, WashWindow
from stock_agent.rules.context import EvalContext, LookAheadError
from stock_agent.rules.precedence import REGISTRY
from stock_agent.rules.schema import OrderDraft, RuleSet, RuleSpec
from tests.world import Blackout, Memos, World, default_rules, holding, memo

RULES = default_rules()


def spec(rule_id: str, **params: Any) -> RuleSpec:
    s = RULES.get(rule_id)
    assert s is not None
    return RuleSpec.model_validate({**s.model_dump(), "params": {**s.params, **params}})


def run(rule_id: str, ctx: EvalContext, cand: OrderDraft | None = None, **params: Any):  # type: ignore[no-untyped-def]
    return REGISTRY[rule_id](ctx, spec(rule_id, **params), cand)


def buy(ticker: str, d: date, fill: date, notional: float = 100, **kw: Any) -> OrderDraft:
    kw.setdefault("intent_id", 1)
    return OrderDraft(
        ticker=ticker, side="buy", decision_date=d, fill_date=fill, notional=notional, **kw
    )


JAN28, JAN29, FEB1 = date(2021, 1, 28), date(2021, 1, 29), date(2021, 2, 1)


# ---------------------------------------------------------------- schema
def test_rules_yaml_has_twenty_valid_rules() -> None:
    assert [r.id for r in RULES.rules] == [f"R{i:02d}" for i in range(1, 21)]
    assert RULES.hash() == RuleSet.from_yaml(RULES.to_yaml()).hash()


def test_bad_params_and_non_ablatable_are_rejected() -> None:
    with pytest.raises(ValidationError):
        spec("R10", drawdown=1.5)
    with pytest.raises(ValidationError):
        RuleSpec(id="R16", name="no_margin", kind="invariant", applies_to="all", ablatable=True)
    with pytest.raises(ValidationError):
        RuleSpec(id="R99", name="x", kind="gate", applies_to="all", ablatable=True)
    assert not RULES.with_disabled("R10").enabled("R10")
    assert RULES.with_params("R10", drawdown=0.2).params("R10").drawdown == 0.2


def test_context_blocks_look_ahead() -> None:
    w = World()
    ctx = w.ctx(PortfolioState("t", cash=1000), JAN28)
    with pytest.raises(LookAheadError):
        ctx.close("AAPL", JAN29)
    with pytest.raises(LookAheadError):
        ctx.closes("AAPL", end=FEB1)


# ---------------------------------------------------------------- R01 / R02
def test_r01_fires_only_on_last_trading_day_of_month() -> None:
    w = World()
    s = PortfolioState("t", cash=1000)
    res = run("R01", w.ctx(s, JAN29))
    assert res.decision == "fire"
    assert res.orders[0].fill_date == FEB1 and res.orders[0].ticker == "VOO"
    assert run("R01", w.ctx(s, JAN28)).decision == "pass"
    assert run("R01", w.ctx(s, JAN29), amount=250).orders[0].notional == 250


def test_r02_doubles_after_a_bad_month() -> None:
    w = World()
    w.price("VOO", JAN29, 100)
    w.price("VOO", date(2021, 2, 26), 94)
    s = PortfolioState("t", cash=1000)
    ctx = w.ctx(s, date(2021, 2, 26))
    r01 = buy("VOO", date(2021, 2, 26), date(2021, 3, 1), rule_id="R01", intent_id=None)
    res = run("R02", ctx, r01)
    assert res.decision == "modify"
    assert res.modification == {"notional": 200, "locked_multiplier": 2}
    w.price("VOO", date(2021, 2, 26), 96)
    assert run("R02", w.ctx(s, date(2021, 2, 26)), r01).decision == "pass"
    assert run("R02", ctx, buy("VOO", JAN29, FEB1)).decision == "pass"  # not R01


# ---------------------------------------------------------------- monitors
def test_r03_trims_a_third_once() -> None:
    w = World()
    s = PortfolioState("t", cash=0)
    lot = holding(s, "AAPL", 9, 30, date(2020, 1, 2))
    res = run("R03", w.ctx(s, JAN28))
    assert res.decision == "fire" and res.orders[0].qty == pytest.approx(3)
    lot.trimmed = True
    assert run("R03", w.ctx(s, JAN28)).decision == "pass"
    lot.trimmed, lot.basis_per_share = False, 33.4
    assert run("R03", w.ctx(s, JAN28)).decision == "pass"


def test_r10_stop_loss_whole_lot() -> None:
    w = World()
    s = PortfolioState("t", cash=0)
    holding(s, "AAPL", 5, 134, date(2020, 1, 2))
    res = run("R10", w.ctx(s, JAN28))
    assert res.decision == "fire" and res.orders[0].qty == 5
    s.lots[0].basis_per_share = 133
    assert run("R10", w.ctx(s, JAN28)).decision == "pass"
    s.lots[0].basis_per_share = 200
    ctx = w.ctx(s, JAN28)
    ctx.day.pending_sell_lots.add(s.lots[0].id)
    assert run("R10", ctx).decision == "pass"


def test_r07_trims_tech_hifo_from_largest() -> None:
    w = World()
    s = PortfolioState("t", cash=600)
    holding(s, "AAPL", 2, 50, date(2020, 1, 2))
    high = holding(s, "AAPL", 2, 90, date(2020, 1, 3))
    holding(s, "MSFT", 1, 50, date(2020, 1, 2))
    holding(s, "VOO", 10, 100, date(2020, 1, 2))
    # nav = 600 + 400 + 100 + 1000 = 2100; tech 500 = 23.8% → pass
    assert run("R07", w.ctx(s, JAN28)).decision == "pass"
    s.cash = 0  # nav 1500, tech 33% → pass; trigger 30% → fire
    res = run("R07", w.ctx(s, JAN28), trigger=0.30, target=0.20)
    assert res.decision == "fire"
    assert res.orders[0].ticker == "AAPL" and res.orders[0].lot_id == high.id
    assert sum((o.qty or 0) * 100 for o in res.orders) == pytest.approx(500 - 0.2 * 1500)


def test_r17_harvest_window_threshold_and_wash_risk() -> None:
    w = World()
    s = PortfolioState("t", cash=0)
    w.price_from("AAPL", date(2021, 11, 1), 80)
    holding(s, "AAPL", 30, 100, date(2021, 3, 1))  # loss 600
    holding(s, "VOO", 100, 120, date(2021, 3, 1))  # index excluded
    dec1 = date(2021, 12, 1)
    res = run("R17", w.ctx(s, dec1))
    assert res.decision == "fire" and [o.ticker for o in res.orders] == ["AAPL"]
    assert run("R17", w.ctx(s, date(2021, 11, 30))).decision == "pass"
    assert run("R17", w.ctx(s, dec1), min_loss=700).decision == "pass"


# ---------------------------------------------------------------- scheduled
def test_r06_sweeps_cash_above_target_on_fridays() -> None:
    w = World()
    s = PortfolioState("t", cash=500)
    holding(s, "VOO", 5, 100, date(2020, 1, 2))
    fri = date(2021, 1, 8)
    res = run("R06", w.ctx(s, fri))
    assert res.decision == "fire" and res.modification == {"move_to_tbill": pytest.approx(400)}
    assert run("R06", w.ctx(s, date(2021, 1, 7))).decision == "pass"
    s.cash = 50
    assert run("R06", w.ctx(s, fri)).decision == "pass"


def test_r15_weekly_summary_day() -> None:
    w = World()
    s = PortfolioState("t", cash=1)
    assert run("R15", w.ctx(s, date(2021, 1, 8))).decision == "fire"
    assert run("R15", w.ctx(s, date(2021, 1, 7))).decision == "pass"
    assert run("R15", w.ctx(s, date(2021, 4, 1))).decision == "fire"  # Good Friday 2021-04-02


# ---------------------------------------------------------------- invariants
def test_r16_no_margin_counts_tbills_and_deposits() -> None:
    w = World()
    s = PortfolioState("t", cash=100)
    assert run("R16", w.ctx(s, JAN28), buy("VOO", JAN28, JAN29, 150)).decision == "block"
    s.tbill = 100
    assert run("R16", w.ctx(s, JAN28), buy("VOO", JAN28, JAN29, 150)).decision == "pass"
    s.tbill = 0
    eng = w.engine(cfg=None)
    eng.cfg = eng.cfg.model_copy(update={"monthly_deposit": 500})
    ctx = eng.context(s, JAN29)
    assert run("R16", ctx, buy("VOO", JAN29, FEB1, 150)).decision == "pass"


def test_r05_cash_floor_block_and_downsize() -> None:
    w = World()
    s = PortfolioState("t", cash=1000)
    ctx = w.ctx(s, JAN28)
    assert run("R05", ctx, buy("AAPL", JAN28, JAN29, 950)).decision == "block"
    assert run("R05", ctx, buy("AAPL", JAN28, JAN29, 800)).decision == "pass"
    res = run("R05", ctx, buy("AAPL", JAN28, JAN29, 950), on_breach="downsize")
    assert res.decision == "modify" and res.modification == {"notional": pytest.approx(900)}


def test_r20_only_traceable_orders_in_scope() -> None:
    w = World()
    s = PortfolioState("t", cash=1000)
    ctx = w.ctx(s, JAN28)
    assert run("R20", ctx, buy("AAPL", JAN28, JAN29)).decision == "pass"
    assert run("R20", ctx, buy("AAPL", JAN28, JAN29, intent_id=None)).decision == "block"
    assert run("R20", ctx, buy("NVDA", JAN28, JAN29)).decision == "block"


# ---------------------------------------------------------------- blackouts
def test_r08_fomc_week() -> None:
    w = World()
    s = PortfolioState("t", cash=1000)
    ctx = w.ctx(s, JAN29, blackouts=Blackout(weeks={(2021, 5)}))
    r01 = buy("VOO", JAN29, FEB1, rule_id="R01", intent_id=None)
    assert run("R08", ctx, r01).decision == "defer"
    assert run("R08", ctx, r01, dca_behavior="skip").decision == "block"
    assert run("R08", ctx, buy("AAPL", JAN29, FEB1)).decision == "block"  # intent waits
    assert run("R08", ctx, buy("AAPL", JAN28, JAN29)).decision == "pass"


def test_r09_pre_earnings_window() -> None:
    w = World()
    w.report("AAPL", date(2020, 10, 29))  # next estimated 2021-01-28
    s = PortfolioState("t", cash=1000)
    ctx = w.ctx(s, date(2021, 1, 20))
    assert run("R09", ctx, buy("AAPL", date(2021, 1, 20), date(2021, 1, 21))).decision == "block"
    assert run("R09", ctx, buy("MSFT", date(2021, 1, 20), date(2021, 1, 21))).decision == "block"
    assert run("R09", ctx, buy("VOO", date(2021, 1, 20), date(2021, 1, 21))).decision == "pass"
    w.report("MSFT", date(2020, 12, 1))
    ctx = w.ctx(s, date(2021, 1, 20))
    assert run("R09", ctx, buy("MSFT", date(2021, 1, 20), date(2021, 1, 21))).decision == "pass"


# ---------------------------------------------------------------- gates
def test_r04_no_chasing() -> None:
    w = World()
    w.path("AAPL", date(2021, 1, 4), [100, 105, 110, 120, 130, 135])
    s = PortfolioState("t", cash=1000)
    d = date(2021, 1, 11)
    assert run("R04", w.ctx(s, d), buy("AAPL", d, date(2021, 1, 12))).decision == "block"
    assert (
        run("R04", w.ctx(s, d), buy("AAPL", d, date(2021, 1, 12)), max_return=0.4).decision
        == "pass"
    )
    early = date(2021, 1, 6)
    assert run("R04", w.ctx(s, early), buy("AAPL", early, date(2021, 1, 7))).decision == "pass"


def test_r11_rebuy_needs_close_above_sma() -> None:
    w = World()
    s = PortfolioState("t", cash=1000)
    d = date(2021, 6, 1)
    assert run("R11", w.ctx(s, d), buy("AAPL", d, date(2021, 6, 2))).decision == "pass"
    s.ever_exited.add("AAPL")
    assert run("R11", w.ctx(s, d), buy("AAPL", d, date(2021, 6, 2))).decision == "block"  # flat
    w.price("AAPL", d, 110)
    assert run("R11", w.ctx(s, d), buy("AAPL", d, date(2021, 6, 2))).decision == "pass"


def test_r14_one_new_position_per_week() -> None:
    w = World()
    s = PortfolioState("t", cash=1000)
    d, f = date(2021, 1, 11), date(2021, 1, 12)
    assert run("R14", w.ctx(s, d), buy("AAPL", d, f)).decision == "pass"
    s.orders.append(
        Order(
            id=1,
            created_at=d,
            decision_date=d,
            fill_date=f,
            ticker="AAPL",
            side="buy",
            notional=100,
            intent_id=1,
            status=OrderStatus.APPROVED,
            meta={"new_position": True},
        )
    )
    assert run("R14", w.ctx(s, d), buy("MSFT", d, f)).decision == "defer"
    holding(s, "MSFT", 1, 100, date(2020, 1, 2))
    assert run("R14", w.ctx(s, d), buy("MSFT", d, f)).decision == "pass"  # add, not new


def test_r18_needs_fresh_short_thesis() -> None:
    w = World()
    s = PortfolioState("t", cash=1000)
    d, f = date(2021, 3, 10), date(2021, 3, 11)
    assert run("R18", w.ctx(s, d), buy("AAPL", d, f)).decision == "block"
    good = Memos({"AAPL": memo("AAPL", date(2021, 3, 8))})
    res = run("R18", w.ctx(s, d, memos=good), buy("AAPL", d, f))
    assert res.decision == "pass" and res.modification and res.modification["thesis"]
    stale = Memos({"AAPL": memo("AAPL", date(2021, 2, 1))})
    assert run("R18", w.ctx(s, d, memos=stale), buy("AAPL", d, f)).decision == "block"
    long = Memos({"AAPL": memo("AAPL", d, thesis=" ".join(["word"] * 26))})
    assert run("R18", w.ctx(s, d, memos=long), buy("AAPL", d, f)).decision == "block"
    none = Memos({"AAPL": memo("AAPL", d, thesis="", no_thesis=True)})
    assert run("R18", w.ctx(s, d, memos=none), buy("AAPL", d, f)).decision == "block"


def test_r19_profitable_as_filed() -> None:
    w = World()
    s = PortfolioState("t", cash=1000)
    d, f = date(2021, 3, 10), date(2021, 3, 11)
    assert run("R19", w.ctx(s, d), buy("AAPL", d, f)).decision == "pass"
    w.facts = []
    assert run("R19", w.ctx(s, d), buy("AAPL", d, f)).decision == "block"  # missing
    w.profitable("AAPL", value=-5)
    assert run("R19", w.ctx(s, d), buy("AAPL", d, f)).decision == "block"
    assert run("R19", w.ctx(s, d), buy("VOO", d, f)).decision == "pass"


# ---------------------------------------------------------------- modifiers / events
def test_r13_splits_into_consecutive_trading_days() -> None:
    w = World()
    s = PortfolioState("t", cash=1000)
    res = run("R13", w.ctx(s, JAN29), buy("VOO", JAN29, FEB1, rule_id="R01", intent_id=None))
    assert res.modification == {"tranches": ["2021-02-01", "2021-02-02", "2021-02-03"]}
    assert run("R13", w.ctx(s, JAN29), buy("VOO", JAN29, FEB1, rule_id="R12")).decision == "pass"
    assert run("R13", w.ctx(s, JAN29), buy("VOO", JAN29, FEB1), tranches=1).decision == "pass"


def test_r12_reinvests_unless_wash_window() -> None:
    w = World()
    s = PortfolioState("t", cash=1000)
    ctx = w.ctx(s, JAN28)
    assert run("R12", ctx).decision == "pass"
    ctx.day.dividends["AAPL"] = 50
    res = run("R12", ctx)
    assert res.decision == "fire" and res.orders[0].notional == 50
    s.wash_windows.append(WashWindow("AAPL", date(2021, 1, 1), date(2021, 2, 28), 1))
    res = run("R12", ctx)
    assert res.decision == "pass" and res.inputs["kept_cash"] == ["AAPL"]
