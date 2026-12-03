"""Buy-side rules evaluated per candidate: invariants (R16, R05, R20), blackouts (R08, R09, wash
window), gates (R04, R11, R14, R18, R19), modifiers (R02, R13) and the R12 dividend event."""

from __future__ import annotations

from datetime import date, timedelta

from stock_agent.portfolio.models import OrderStatus
from stock_agent.rules.builtin._common import result
from stock_agent.rules.context import EvalContext
from stock_agent.rules.schema import (
    Decision,
    OrderDraft,
    R02Params,
    R04Params,
    R05Params,
    R08Params,
    R09Params,
    R11Params,
    R13Params,
    R14Params,
    R18Params,
    R19Params,
    RuleResult,
    RuleSpec,
)

CLOSED = {OrderStatus.REJECTED, OrderStatus.CANCELLED, OrderStatus.EXPIRED}


def _cand(c: OrderDraft | None) -> OrderDraft:
    if c is None:
        raise ValueError("buy rule needs a candidate")
    return c


def committed_buys(ctx: EvalContext, exclude_order: int | None = None) -> float:
    """Cash already committed to open buy orders plus buys accepted earlier today."""
    total = sum(
        o.notional or 0.0
        for o in ctx.state.open_orders("buy")
        if o.id != exclude_order and not o.meta.get("container")
    )
    total += sum(d.notional or 0.0 for d in ctx.day.accepted_buys if d.order_id != exclude_order)
    return total


# --- invariants -------------------------------------------------------------------------------


def r16_no_margin(ctx: EvalContext, spec: RuleSpec, c: OrderDraft | None) -> RuleResult:
    c = _cand(c)
    available = ctx.state.cash + ctx.state.tbill + ctx.deposit_on(c.fill_date)
    after = available - committed_buys(ctx, c.order_id) - (c.notional or 0.0)
    inputs = {"available": available, "after": after}
    if after < -1e-6:
        return result(spec, "block", "would need borrowed funds", ticker=c.ticker, inputs=inputs)
    return result(spec, "pass", "funded without margin", ticker=c.ticker, inputs=inputs)


def r05_cash_floor(ctx: EvalContext, spec: RuleSpec, c: OrderDraft | None) -> RuleResult:
    c = _cand(c)
    p: R05Params = spec.p()
    dep = ctx.deposit_on(c.fill_date)
    nav = ctx.nav() + dep
    reserve = ctx.state.cash + ctx.state.tbill + dep - committed_buys(ctx, c.order_id)
    after = reserve - (c.notional or 0.0)
    ratio = after / nav if nav > 0 else 0.0
    inputs = {"reserve_after": after, "nav": nav, "ratio_after": ratio, "floor": p.floor}
    if ratio >= p.floor - 1e-12:
        return result(
            spec, "pass", f"reserve {ratio:.1%} >= {p.floor:.0%}", ticker=c.ticker, inputs=inputs
        )
    if p.on_breach == "downsize":
        allowed = reserve - p.floor * nav
        if allowed >= ctx.cfg.min_order_usd:
            return result(
                spec,
                "modify",
                f"downsized to ${allowed:,.2f} to keep reserve at {p.floor:.0%}",
                ticker=c.ticker,
                modification={"notional": allowed},
                inputs=inputs,
            )
    return result(
        spec,
        "block",
        f"reserve would fall to {ratio:.1%} < {p.floor:.0%}",
        ticker=c.ticker,
        inputs=inputs,
    )


def r20_my_rules_only(ctx: EvalContext, spec: RuleSpec, c: OrderDraft | None) -> RuleResult:
    c = _cand(c)
    allowed = ctx.watchlist | ctx.state.held_tickers() | {ctx.index_fund}
    if not (c.rule_id or c.intent_id):
        return result(spec, "block", "order has no rule or intent", ticker=c.ticker)
    if c.ticker not in allowed:
        return result(spec, "block", f"{c.ticker} not in watchlist/holdings/index", ticker=c.ticker)
    return result(spec, "pass", "traceable to a rule or intent", ticker=c.ticker)


# --- blackouts --------------------------------------------------------------------------------


def r08_fomc_pause(ctx: EvalContext, spec: RuleSpec, c: OrderDraft | None) -> RuleResult:
    c = _cand(c)
    p: R08Params = spec.p()
    if not ctx.blackouts.is_fomc_week(c.fill_date):
        return result(spec, "pass", "fill date outside FOMC week", ticker=c.ticker)
    if c.rule_id == "R01" and p.dca_behavior == "skip":
        return result(
            spec, "block", "FOMC week: DCA skipped", ticker=c.ticker, fill_date=c.fill_date
        )
    if c.intent_id is not None and c.order_id is None:
        return result(
            spec, "block", "FOMC week: intent waits", ticker=c.ticker, fill_date=c.fill_date
        )
    return result(spec, "defer", "FOMC week: deferred", ticker=c.ticker, fill_date=c.fill_date)


def r09_after_earnings_only(ctx: EvalContext, spec: RuleSpec, c: OrderDraft | None) -> RuleResult:
    c = _cand(c)
    p: R09Params = spec.p()
    if ctx.is_index(c.ticker) or c.rule_id == "R12":
        return result(spec, "pass", "not a stock buy subject to R09", ticker=c.ticker)
    nxt, estimated = ctx.next_report_date(c.ticker)
    if nxt is None:
        decision: Decision = "block" if p.unknown == "block" else "pass"
        return result(spec, decision, "next report date unknown", ticker=c.ticker)
    gap = (nxt - c.fill_date).days
    inputs = {"next_report": nxt, "estimated": estimated, "days_before": gap}
    if 0 <= gap <= p.pre_window_days:
        return result(
            spec, "block", f"{gap} days before earnings ({nxt})", ticker=c.ticker, inputs=inputs
        )
    return result(spec, "pass", f"{gap} days to next report", ticker=c.ticker, inputs=inputs)


def wash_window(ctx: EvalContext, spec: RuleSpec, c: OrderDraft | None) -> RuleResult:
    """Wash-sale window opened by R17 blocks all buys of the ticker (logged under R17)."""
    c = _cand(c)
    if ctx.state.in_wash_window(c.ticker, c.fill_date):
        return result(spec, "block", "ticker in wash-sale window", ticker=c.ticker)
    return result(spec, "pass", "no wash window", ticker=c.ticker)


# --- gates ------------------------------------------------------------------------------------


def r04_no_chasing(ctx: EvalContext, spec: RuleSpec, c: OrderDraft | None) -> RuleResult:
    c = _cand(c)
    p: R04Params = spec.p()
    closes = ctx.closes(c.ticker, n=p.window + 1)
    if len(closes) < p.window + 1:
        return result(spec, "pass", "not enough history", ticker=c.ticker)
    ret = float(closes.iloc[-1] / closes.iloc[0] - 1)
    if ret > p.max_return:
        return result(spec, "block", f"up {ret:.1%} in {p.window} days", ticker=c.ticker, ret=ret)
    return result(spec, "pass", f"{ret:.1%} over {p.window} days", ticker=c.ticker, ret=ret)


def r11_rebuy_above_50dma(ctx: EvalContext, spec: RuleSpec, c: OrderDraft | None) -> RuleResult:
    c = _cand(c)
    p: R11Params = spec.p()
    if ctx.is_index(c.ticker) and spec.applies_to == "stocks":
        return result(spec, "pass", "index fund", ticker=c.ticker)
    if c.ticker not in ctx.state.ever_exited:
        return result(spec, "pass", "never fully exited", ticker=c.ticker)
    closes = ctx.closes(c.ticker, n=p.window)
    if len(closes) < p.window:
        return result(spec, "block", "not enough history for SMA", ticker=c.ticker)
    sma = float(closes.mean())
    close = float(closes.iloc[-1])
    inputs = {"close": close, "sma": sma}
    if close > sma:
        return result(
            spec,
            "pass",
            f"close {close:.2f} > SMA{p.window} {sma:.2f}",
            ticker=c.ticker,
            inputs=inputs,
        )
    return result(
        spec,
        "block",
        f"close {close:.2f} <= SMA{p.window} {sma:.2f}",
        ticker=c.ticker,
        inputs=inputs,
    )


def is_new_position(ctx: EvalContext, c: OrderDraft) -> bool:
    if c.side != "buy" or ctx.is_index(c.ticker) or c.rule_id in {"R01", "R12"}:
        return False
    return c.ticker not in ctx.state.held_tickers()


def _week(d: date | str) -> tuple[int, int]:
    # order.meta round-trips through the ledger's JSON column, so dates may come back as strings
    iso = (date.fromisoformat(d[:10]) if isinstance(d, str) else d).isocalendar()
    return (iso[0], iso[1])


def r14_one_new_position_weekly(
    ctx: EvalContext, spec: RuleSpec, c: OrderDraft | None
) -> RuleResult:
    c = _cand(c)
    p: R14Params = spec.p()
    if not is_new_position(ctx, c):
        return result(spec, "pass", "not a new position", ticker=c.ticker)
    wk = _week(c.fill_date)
    used = {
        o.ticker
        for o in ctx.state.orders
        if o.meta.get("new_position")
        and o.status not in CLOSED
        and _week(o.meta.get("first_fill_date", o.fill_date)) == wk
        and o.parent_id is None
    }
    used |= {
        d.ticker
        for d in ctx.day.accepted_buys
        if d.meta.get("new_position") and _week(d.fill_date) == wk
    }
    used.discard(c.ticker)
    if len(used) >= p.max_new:
        return result(
            spec, "defer", f"already opened {sorted(used)} in ISO week {wk[1]}", ticker=c.ticker
        )
    return result(spec, "pass", "first new position this week", ticker=c.ticker)


def r18_explain_simply(ctx: EvalContext, spec: RuleSpec, c: OrderDraft | None) -> RuleResult:
    c = _cand(c)
    p: R18Params = spec.p()
    if not is_new_position(ctx, c):
        return result(spec, "pass", "not a new stock position", ticker=c.ticker)
    memo = ctx.memos.get(c.ticker, ctx.as_of)
    if memo is None:
        return result(spec, "block", "no research memo", ticker=c.ticker)
    age = (ctx.as_of - memo.as_of).days
    words = len(memo.thesis.split())
    inputs = {"memo_id": memo.id, "memo_age_days": age, "words": words}
    if memo.no_thesis or not memo.thesis.strip():
        return result(
            spec, "block", "memo could not ground a thesis", ticker=c.ticker, inputs=inputs
        )
    if age > p.memo_max_age_days or memo.as_of > ctx.as_of:
        return result(spec, "block", f"memo is {age} days old", ticker=c.ticker, inputs=inputs)
    if words > p.max_words:
        return result(
            spec,
            "block",
            f"thesis has {words} words > {p.max_words}",
            ticker=c.ticker,
            inputs=inputs,
        )
    return result(
        spec,
        "pass",
        "explained in one sentence",
        ticker=c.ticker,
        modification={"thesis": memo.thesis, "memo_id": memo.id},
        inputs=inputs,
    )


def r19_profits_only(ctx: EvalContext, spec: RuleSpec, c: OrderDraft | None) -> RuleResult:
    c = _cand(c)
    p: R19Params = spec.p()
    if ctx.is_index(c.ticker) or c.rule_id == "R12":
        return result(spec, "pass", "not a stock buy subject to R19", ticker=c.ticker)
    f = ctx.fundamentals(c.ticker)
    flow = f.flows.get("net_income")
    if flow is None:
        decision: Decision = "block" if p.missing == "block" else "pass"
        return result(spec, decision, "TTM net income unavailable as filed", ticker=c.ticker)
    inputs = {
        "ttm_net_income": flow.value,
        "source": flow.source,
        "fact_ids": [x.fact_id for x in flow.facts],
    }
    if flow.value > p.min:
        return result(
            spec,
            "pass",
            f"TTM net income {flow.value:,.0f} > {p.min:,.0f}",
            ticker=c.ticker,
            inputs=inputs,
        )
    return result(
        spec,
        "block",
        f"TTM net income {flow.value:,.0f} <= {p.min:,.0f}",
        ticker=c.ticker,
        inputs=inputs,
    )


# --- modifiers --------------------------------------------------------------------------------


def _month_end_before(d: date) -> date:
    return d.replace(day=1) - timedelta(days=1)


def r02_double_the_dips(ctx: EvalContext, spec: RuleSpec, c: OrderDraft | None) -> RuleResult:
    """Applied at R01 draft time; the multiplier is locked even if the buy is later deferred."""
    c = _cand(c)
    p: R02Params = spec.p()
    if c.rule_id != "R01":
        return result(spec, "pass", "only modifies R01", ticker=c.ticker)
    # prior calendar month = the month that ends at this decision date's month end
    end_close = ctx.close_on_or_before(c.ticker, ctx.as_of)
    start_close = ctx.close_on_or_before(c.ticker, _month_end_before(ctx.as_of))
    if end_close is None or start_close is None:
        return result(spec, "pass", "not enough history", ticker=c.ticker)
    ret = end_close / start_close - 1
    if ret <= p.threshold:
        amount = (c.notional or 0.0) * p.multiplier
        return result(
            spec,
            "modify",
            f"index fell {ret:.1%} last month: x{p.multiplier:g} → ${amount:,.2f}",
            ticker=c.ticker,
            modification={"notional": amount, "locked_multiplier": p.multiplier},
            month_return=ret,
        )
    return result(spec, "pass", f"last month {ret:+.1%}", ticker=c.ticker, month_return=ret)


def r13_split_buys(ctx: EvalContext, spec: RuleSpec, c: OrderDraft | None) -> RuleResult:
    c = _cand(c)
    p: R13Params = spec.p()
    if c.rule_id == "R12" or p.tranches <= 1 or c.meta.get("tranche_idx") is not None:
        return result(spec, "pass", "not split", ticker=c.ticker)
    dates: list[date] = []
    d: date | None = c.fill_date
    for _ in range(p.tranches):
        if d is None:
            break
        dates.append(d)
        d = ctx.next_trading_day(d)
    if len(dates) < p.tranches:
        return result(spec, "pass", "calendar too short to split", ticker=c.ticker)
    return result(
        spec,
        "modify",
        f"split into {p.tranches} tranches",
        ticker=c.ticker,
        modification={"tranches": [d.isoformat() for d in dates]},
    )


# --- event ------------------------------------------------------------------------------------


def r12_reinvest_dividends(ctx: EvalContext, spec: RuleSpec, _c: OrderDraft | None) -> RuleResult:
    t1 = ctx.next_trading_day()
    drafts: list[OrderDraft] = []
    kept: list[str] = []
    for ticker, amount in sorted(ctx.day.dividends.items()):
        if amount < ctx.cfg.min_order_usd or t1 is None:
            continue
        if ctx.state.in_wash_window(ticker, ctx.as_of) or ctx.state.in_wash_window(ticker, t1):
            kept.append(ticker)
            continue
        drafts.append(
            OrderDraft(
                ticker=ticker,
                side="buy",
                decision_date=ctx.as_of,
                fill_date=t1,
                notional=amount,
                rule_id=spec.id,
                reason=f"R12 reinvest ${amount:,.2f} dividend from {ticker}",
            )
        )
    if not drafts and not kept:
        return result(spec, "pass", "no dividends today")
    return result(
        spec,
        "fire" if drafts else "pass",
        f"reinvest {len(drafts)} dividend(s); kept cash for {kept} (wash window)",
        orders=drafts,
        kept_cash=kept,
    )
