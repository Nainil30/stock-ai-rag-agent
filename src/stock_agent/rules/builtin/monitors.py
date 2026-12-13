"""Sell-side rules: R10 stop loss, R03 trim triples, R07 cap tech (rebalance)."""

from __future__ import annotations

from stock_agent.rules.builtin._common import result
from stock_agent.rules.context import EvalContext
from stock_agent.rules.schema import (
    OrderDraft,
    R03Params,
    R07Params,
    R10Params,
    RuleResult,
    RuleSpec,
)


def _applies(spec: RuleSpec, ctx: EvalContext, ticker: str) -> bool:
    if spec.applies_to == "all":
        return True
    return ctx.is_index(ticker) == (spec.applies_to == "index")


def r10_stop_loss(ctx: EvalContext, spec: RuleSpec, _c: OrderDraft | None) -> RuleResult:
    p: R10Params = spec.p()
    t1 = ctx.next_trading_day()
    drafts: list[OrderDraft] = []
    checked = 0
    for lot in ctx.state.open_lots():
        if not _applies(spec, ctx, lot.ticker) or lot.id in ctx.day.pending_sell_lots:
            continue
        close = ctx.close(lot.ticker)
        if close is None or t1 is None:
            continue
        checked += 1
        if close <= (1 - p.drawdown) * lot.basis_per_share:
            drafts.append(
                OrderDraft(
                    ticker=lot.ticker,
                    side="sell",
                    decision_date=ctx.as_of,
                    fill_date=t1,
                    qty=lot.qty,
                    lot_id=lot.id,
                    rule_id=spec.id,
                    reason=(
                        f"R10 stop loss: close {close:.2f} <= {1 - p.drawdown:.0%} of basis "
                        f"{lot.basis_per_share:.2f} (lot {lot.id})"
                    ),
                )
            )
    if not drafts:
        return result(spec, "pass", "no lot below stop", lots_checked=checked)
    return result(spec, "fire", f"stop out {len(drafts)} lot(s)", orders=drafts)


def r03_trim_triples(ctx: EvalContext, spec: RuleSpec, _c: OrderDraft | None) -> RuleResult:
    p: R03Params = spec.p()
    t1 = ctx.next_trading_day()
    drafts: list[OrderDraft] = []
    for lot in ctx.state.open_lots():
        if lot.trimmed or not _applies(spec, ctx, lot.ticker):
            continue
        if lot.id in ctx.day.pending_sell_lots:
            continue
        close = ctx.close(lot.ticker)
        if close is None or t1 is None:
            continue
        if close >= p.multiple * lot.basis_per_share:
            qty = lot.qty * p.fraction
            drafts.append(
                OrderDraft(
                    ticker=lot.ticker,
                    side="sell",
                    decision_date=ctx.as_of,
                    fill_date=t1,
                    qty=qty,
                    lot_id=lot.id,
                    rule_id=spec.id,
                    reason=(
                        f"R03 trim {p.fraction:.0%} of lot {lot.id}: close {close:.2f} >= "
                        f"{p.multiple:g}x basis {lot.basis_per_share:.2f}"
                    ),
                    meta={"trim": True},
                )
            )
    if not drafts:
        return result(spec, "pass", "no lot at trim multiple")
    return result(spec, "fire", f"trim {len(drafts)} lot(s)", orders=drafts)


def r07_cap_tech(ctx: EvalContext, spec: RuleSpec, _c: OrderDraft | None) -> RuleResult:
    """Runs after R10/R03 drafts: weights exclude quantities already being sold today."""
    p: R07Params = spec.p()
    nav = ctx.nav()
    if nav <= 0:
        return result(spec, "pass", "empty portfolio")
    sectors = set(p.sectors)
    values: dict[str, float] = {}
    for ticker in ctx.state.held_tickers():
        if ctx.is_index(ticker) and not p.index_lookthrough:
            continue
        if ctx.sector(ticker) in sectors:
            values[ticker] = ctx.position_value(ticker, exclude_sold=True)
    tech = sum(values.values())
    weight = tech / nav
    if weight <= p.trigger:
        return result(spec, "pass", f"tech weight {weight:.1%} <= {p.trigger:.0%}", weight=weight)
    excess = tech - p.target * nav
    t1 = ctx.next_trading_day()
    drafts: list[OrderDraft] = []
    for ticker in sorted(values, key=lambda t: -values[t]):
        if excess <= 0.005 or t1 is None:
            break
        price = ctx.close(ticker) or 0.0
        if price <= 0:
            continue
        lots = sorted(ctx.state.open_lots(ticker), key=lambda lt: -lt.basis_per_share)  # HIFO
        for lot in lots:
            if excess <= 0.005:
                break
            available = lot.qty - ctx.day.sold_qty.get(lot.id, 0.0)
            if available <= 0:
                continue
            qty = min(available, excess / price)
            excess -= qty * price
            drafts.append(
                OrderDraft(
                    ticker=ticker,
                    side="sell",
                    decision_date=ctx.as_of,
                    fill_date=t1,
                    qty=qty,
                    lot_id=lot.id,
                    rule_id=spec.id,
                    reason=f"R07 cap tech {weight:.1%} > {p.trigger:.0%}; trim toward {p.target:.0%}",
                )
            )
    return result(
        spec, "fire", f"sell {len(drafts)} tech lot slice(s)", orders=drafts, weight=weight
    )
