"""Rule registry and evaluation order (SPEC §9.3)."""

from __future__ import annotations

from collections.abc import Callable

from stock_agent.rules.builtin import buy_rules as b
from stock_agent.rules.builtin import monitors as m
from stock_agent.rules.builtin import scheduled as s
from stock_agent.rules.context import EvalContext
from stock_agent.rules.schema import OrderDraft, RuleResult, RuleSpec

RuleFn = Callable[[EvalContext, RuleSpec, OrderDraft | None], RuleResult]

REGISTRY: dict[str, RuleFn] = {
    "R01": s.r01_monthly_index_buy,
    "R02": b.r02_double_the_dips,
    "R03": m.r03_trim_triples,
    "R04": b.r04_no_chasing,
    "R05": b.r05_cash_floor,
    "R06": s.r06_cash_to_treasuries,
    "R07": m.r07_cap_tech,
    "R08": b.r08_fomc_pause,
    "R09": b.r09_after_earnings_only,
    "R10": m.r10_stop_loss,
    "R11": b.r11_rebuy_above_50dma,
    "R12": b.r12_reinvest_dividends,
    "R13": b.r13_split_buys,
    "R14": b.r14_one_new_position_weekly,
    "R15": s.r15_friday_summary,
    "R16": b.r16_no_margin,
    "R17": s.r17_harvest_losses,
    "R18": b.r18_explain_simply,
    "R19": b.r19_profits_only,
    "R20": b.r20_my_rules_only,
}
WASH = "WASH"  # wash-window blackout, logged under R17

# Step 4: sells (stop loss first so cap-tech only sells the remaining excess — C6)
SELL_PASS = ["R10", "R03", "R07", "R17"]
# Step 7a-c for each buy candidate; first block wins within a stage
INVARIANTS = ["R16", "R05", "R20"]
BLACKOUTS = ["R08", "R09", WASH]
GATES = ["R04", "R11", "R14", "R18", "R19"]
BUY_STAGES = [INVARIANTS, BLACKOUTS, GATES]

# Which buy-side checks each kind of candidate is subject to
ALL_BUY_CHECKS = frozenset(INVARIANTS + BLACKOUTS + GATES)
SUBJECT_TO: dict[str, frozenset[str]] = {
    # R12: only R05, R08, R16 (+R20 invariant); wash window handled inside R12
    "R12": frozenset({"R16", "R05", "R20", "R08"}),
    # tranche children re-check R05, R08, R16 on their own day
    "tranche": frozenset({"R16", "R05", "R08"}),
}
