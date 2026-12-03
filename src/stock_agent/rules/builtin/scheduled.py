"""Scheduled rules: R01 monthly index buy, R06 cash to treasuries, R15 Friday summary,
R17 harvest losses."""

from __future__ import annotations

from datetime import date

from stock_agent.rules.builtin._common import result
from stock_agent.rules.context import EvalContext
from stock_agent.rules.schema import (
    OrderDraft,
    R01Params,
    R06Params,
    R15Params,
    R17Params,
    RuleResult,
    RuleSpec,
)

WEEKDAYS = {"MON": 0, "TUE": 1, "WED": 2, "THU": 3, "FRI": 4}


def is_scheduled_weekday(ctx: EvalContext, weekday: str) -> bool:
    """FRI means the last trading day of the ISO week (handles Good Friday etc.)."""
    if weekday == "FRI":
        return ctx.calendar.is_last_trading_day_of_week(ctx.as_of)
    return ctx.as_of.weekday() == WEEKDAYS[weekday]


def r01_monthly_index_buy(ctx: EvalContext, spec: RuleSpec, _c: OrderDraft | None) -> RuleResult:
    p: R01Params = spec.p()
    t1 = ctx.next_trading_day()
    if t1 is None or not ctx.calendar.is_first_trading_day_of_month(t1):
        return result(spec, "pass", "not the last trading day of the month", next_day=t1)
    draft = OrderDraft(
        ticker=ctx.index_fund,
        side="buy",
        decision_date=ctx.as_of,
        fill_date=t1,
        notional=p.amount,
        rule_id=spec.id,
        reason=f"R01 monthly index buy ${p.amount:,.0f} for first trading day {t1}",
    )
    return result(
        spec, "fire", draft.reason, ticker=ctx.index_fund, orders=[draft], amount=p.amount
    )


def r06_cash_to_treasuries(ctx: EvalContext, spec: RuleSpec, _c: OrderDraft | None) -> RuleResult:
    p: R06Params = spec.p()
    if not is_scheduled_weekday(ctx, p.weekday):
        return result(spec, "pass", "not the weekly sweep day")
    nav = ctx.nav()
    excess = ctx.state.cash - p.target_cash * nav
    if excess <= 0.005:
        return result(spec, "pass", "cash at or below target", cash=ctx.state.cash, nav=nav)
    return result(
        spec,
        "fire",
        f"sweep ${excess:,.2f} of cash above {p.target_cash:.0%} of NAV into T-bills",
        modification={"move_to_tbill": excess},
        cash=ctx.state.cash,
        nav=nav,
        target=p.target_cash,
    )


def r15_friday_summary(ctx: EvalContext, spec: RuleSpec, _c: OrderDraft | None) -> RuleResult:
    p: R15Params = spec.p()
    if not is_scheduled_weekday(ctx, p.weekday):
        return result(spec, "pass", "not the weekly summary day")
    return result(spec, "fire", "generate weekly summary", modification={"weekly_report": True})


def _in_window(d: date, start: str, end: str) -> bool:
    sm, sd = (int(x) for x in start.split("-"))
    em, ed = (int(x) for x in end.split("-"))
    return date(d.year, sm, sd) <= d <= date(d.year, em, ed)


def r17_harvest_losses(ctx: EvalContext, spec: RuleSpec, _c: OrderDraft | None) -> RuleResult:
    p: R17Params = spec.p()
    if not _in_window(ctx.as_of, p.window_start, p.window_end):
        return result(spec, "pass", "outside harvest window")
    excluded = {ctx.index_fund if x == "index_fund" else x for x in p.exclude}
    t1 = ctx.next_trading_day()
    if t1 is None:
        return result(spec, "pass", "no next trading day")
    drafts: list[OrderDraft] = []
    skipped: list[str] = []
    for lot in ctx.state.open_lots():
        if lot.ticker in excluded or lot.id in ctx.day.pending_sell_lots:
            continue
        close = ctx.close(lot.ticker)
        if close is None:
            continue
        qty = lot.qty - ctx.day.sold_qty.get(lot.id, 0.0)
        loss = qty * (lot.basis_per_share - close)
        if loss <= p.min_loss:
            continue
        if ctx.bought_within(lot.ticker, p.wash_days):
            skipped.append(lot.ticker)
            continue
        drafts.append(
            OrderDraft(
                ticker=lot.ticker,
                side="sell",
                decision_date=ctx.as_of,
                fill_date=t1,
                qty=qty,
                lot_id=lot.id,
                rule_id=spec.id,
                reason=f"R17 harvest loss ${loss:,.0f} on lot {lot.id}",
                meta={"harvest": True, "wash_days": p.wash_days},
            )
        )
    if not drafts:
        return result(spec, "pass", "no harvestable lots", skipped_wash_risk=sorted(set(skipped)))
    return result(
        spec,
        "fire",
        f"harvest {len(drafts)} lot(s)",
        orders=drafts,
        skipped_wash_risk=sorted(set(skipped)),
    )
