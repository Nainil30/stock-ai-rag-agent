"""Deterministic daily pipeline (SPEC §9.3). Shared by the LangGraph daily run and the backtester.

``start_day`` = steps 1-3 (deposits, splits, fills, dividends, interest, valuation),
``decide`` = steps 4-7 (sells, cash sweep, buy candidates through invariants → blackouts → gates →
modifiers), ``approve``/``reject`` = step 8, ``finish_day`` = step 9. The LLM is never called here
except indirectly through the R18 memo provider, which only returns a stored memo (P1).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from stock_agent.config import PortfolioConfig
from stock_agent.data.calendars import TradingCalendar
from stock_agent.data.market import MarketData
from stock_agent.portfolio.corporate_actions import (
    accrue_tbill,
    apply_split,
    credit_dividend,
    deposit,
    move_to_tbill,
)
from stock_agent.portfolio.fills import fill_buy, fill_sell, quote_buy
from stock_agent.portfolio.models import (
    Intent,
    Order,
    OrderStatus,
    PortfolioState,
    RuleEvent,
    WashWindow,
)
from stock_agent.portfolio.valuation import snapshot
from stock_agent.rules.builtin.buy_rules import is_new_position, wash_window
from stock_agent.rules.context import Blackouts, EvalContext, MemoProvider
from stock_agent.rules.precedence import (
    ALL_BUY_CHECKS,
    BUY_STAGES,
    REGISTRY,
    SELL_PASS,
    SUBJECT_TO,
    WASH,
)
from stock_agent.rules.schema import Decision, OrderDraft, RuleResult, RuleSet, RuleSpec

TERMINAL = {
    OrderStatus.FILLED,
    OrderStatus.REJECTED,
    OrderStatus.CANCELLED,
    OrderStatus.EXPIRED,
}


@dataclass
class DayResult:
    date: date
    run_id: str
    filled: list[int] = field(default_factory=list)
    created: list[int] = field(default_factory=list)
    pending_approval: list[int] = field(default_factory=list)
    weekly_report: bool = False
    nav: float = 0.0


@dataclass
class Outcome:
    decision: str  # pass | block | defer
    draft: OrderDraft
    blocked_by: str | None = None
    reason: str = ""


class Engine:
    def __init__(
        self,
        rules: RuleSet,
        cfg: PortfolioConfig,
        market: MarketData,
        calendar: TradingCalendar,
        blackouts: Blackouts,
        watchlist: set[str],
        memos: MemoProvider | None = None,
        *,
        profile: str,
        auto_approve: bool,
        record_passes: bool = True,
        trace_id: str | None = None,
    ) -> None:
        self.rules = rules
        self.cfg = cfg
        self.market = market
        self.calendar = calendar
        self.blackouts = blackouts
        self.watchlist = set(watchlist)
        self.memos = memos
        self.profile = profile
        self.auto_approve = auto_approve
        self.record_passes = record_passes
        self.trace_id = trace_id
        self.activity: Counter[tuple[str, str]] = Counter()
        self._wash_spec = RuleSpec(
            id="R17", name="harvest_losses", kind="scheduled", applies_to="stocks", ablatable=True
        )

    # ------------------------------------------------------------------ helpers
    def run_id(self, d: date) -> str:
        return f"{self.profile}:{d.isoformat()}"

    def _spec(self, rule_id: str) -> RuleSpec | None:
        spec = self.rules.get(rule_id)
        return spec if spec is not None and spec.enabled else None

    def _log(self, state: PortfolioState, d: date, res: RuleResult) -> None:
        self.activity[(res.rule_id, res.decision)] += 1
        if res.decision == "pass" and not self.record_passes:
            return
        state.rule_events.append(
            RuleEvent(
                run_id=self.run_id(d),
                date=d,
                rule_id=res.rule_id,
                ticker=res.ticker,
                decision=res.decision,
                reason=res.reason,
                inputs=res.inputs,
                trace_id=self.trace_id,
            )
        )

    def _event(
        self,
        state: PortfolioState,
        d: date,
        rule_id: str,
        decision: Decision,
        reason: str,
        ticker: str | None = None,
        **inputs: Any,
    ) -> None:
        self._log(
            state,
            d,
            RuleResult(
                rule_id=rule_id,
                decision=decision,
                reason=reason,
                ticker=ticker,
                inputs=inputs,
            ),
        )

    def context(self, state: PortfolioState, d: date) -> EvalContext:
        ctx = EvalContext(
            d,
            self.market,
            state,
            self.cfg,
            self.calendar,
            self.blackouts,
            self.watchlist,
            self.memos,
        )
        for o in state.open_orders("sell"):
            if o.lot_id is not None:
                ctx.day.pending_sell_lots.add(o.lot_id)
                ctx.day.sold_qty[o.lot_id] = ctx.day.sold_qty.get(o.lot_id, 0.0) + (o.qty or 0.0)
        return ctx

    def _price(self, ticker: str, d: date) -> float | None:
        return self.market.last_close(ticker, d)

    def _next(self, d: date) -> date:
        nxt = self.calendar.next_trading_day(d)
        return nxt if nxt is not None else d + timedelta(days=1)

    # ------------------------------------------------------------------ steps 1-3
    def start_day(self, state: PortfolioState, d: date) -> EvalContext:
        result_filled: list[int] = []
        # deposits are credited at the open of the first trading day of each month
        if self.calendar.is_first_trading_day_of_month(d):
            deposit(state, self.cfg.monthly_deposit, d)
        # splits before fills so existing lots match post-split opens
        for ticker in sorted(state.held_tickers()):
            ratio = self.market.split(ticker, d)
            if ratio:
                apply_split(state, ticker, ratio)
                self._event(state, d, "SPLIT", "fire", f"{ticker} split {ratio:g}:1", ticker)
        # stale approved orders (approved after their open): sells fill now, buys re-run
        for o in state.orders:
            if o.status is OrderStatus.APPROVED and o.fill_date < d and not o.meta.get("container"):
                if o.side == "sell":
                    o.fill_date = d
                else:
                    o.status = OrderStatus.DEFERRED
                    o.meta["rerun"] = True
                    o.reason = (o.reason + "; approved after its open, re-evaluating").strip("; ")
        # step 1: fills (sells first)
        due = [
            o
            for o in state.orders
            if o.status is OrderStatus.APPROVED and o.fill_date == d and not o.meta.get("container")
        ]
        due.sort(key=lambda o: (o.side != "sell", o.id))
        for o in due:
            if self._fill(state, o, d):
                result_filled.append(o.id)
        self._settle_parents(state)
        # dividends on ex-date (simplification), then T-bill interest
        ctx = self.context(state, d)
        for ticker in sorted(state.held_tickers()):
            per_share = self.market.dividend(ticker, d)
            if per_share > 0:
                amount = credit_dividend(state, ticker, per_share, d)
                if amount > 0:
                    ctx.day.dividends[ticker] = amount
        accrue_tbill(state, self.market.rf_daily(d), d)
        snapshot(state, self._price, d)
        ctx.invalidate()
        ctx.day.filled = result_filled
        return ctx

    def _fill(self, state: PortfolioState, o: Order, d: date) -> bool:
        open_px = self.market.open(o.ticker, d)
        if open_px is None:
            self._defer_at_fill(state, o, d, "NOBAR", "no open price")
            return False
        if o.side == "sell":
            realized = fill_sell(state, o, open_px, d, self.cfg.slippage_bps)
            if realized is None:
                return False
            if o.meta.get("trim"):
                state.lot(realized.lot_id).trimmed = True
            if o.meta.get("harvest"):
                days = int(o.meta.get("wash_days", 30))
                state.wash_windows.append(
                    WashWindow(
                        o.ticker,
                        d - timedelta(days=days),
                        d + timedelta(days=days),
                        realized.lot_id,
                    )
                )
            return True
        # buys: re-check R16 and R05 against the actual open
        q = quote_buy(
            o.notional or 0.0, open_px, self.cfg.slippage_bps, self.cfg.fractional_decimals
        )
        if o.notional is not None and o.notional < self.cfg.min_order_usd:
            o.status = OrderStatus.CANCELLED
            o.reason += f"; below min order ${self.cfg.min_order_usd}"
            return False
        funds = state.cash + state.tbill
        if self.rules.enabled("R16") and q.cost > funds + 1e-9:
            self._defer_at_fill(state, o, d, "R16", f"cost {q.cost:.2f} > funds {funds:.2f}")
            return False
        if self.rules.enabled("R05"):
            floor = self.rules.params("R05").floor
            hv = sum(
                lt.qty * (self.market.open(lt.ticker, d) or self._price(lt.ticker, d) or 0.0)
                for lt in state.open_lots()
            )
            nav_open = funds + hv
            ratio = (funds - q.cost) / nav_open if nav_open > 0 else 0.0
            if ratio < floor - 1e-12:
                self._defer_at_fill(
                    state, o, d, "R05", f"reserve at open {ratio:.1%} < {floor:.0%}"
                )
                return False
        lot = fill_buy(state, o, open_px, d, self.cfg.slippage_bps, self.cfg.fractional_decimals)
        if lot is None:
            return False
        if o.intent_id is not None:
            for it in state.intents:
                if it.id == o.intent_id:
                    it.status = "filled"
        return True

    def _defer_at_fill(self, state: PortfolioState, o: Order, d: date, rule: str, why: str) -> None:
        if o.side == "sell":
            o.fill_date = self._next(d)
            self._event(state, d, rule, "defer", f"sell rolled: {why}", o.ticker, order_id=o.id)
            return
        o.status = OrderStatus.DEFERRED
        o.defer_count += 1
        o.reason = (o.reason + f"; deferred at fill: {why}").strip("; ")
        self._event(
            state, d, rule, "defer", f"buy deferred at fill: {why}", o.ticker, order_id=o.id
        )

    def _settle_parents(self, state: PortfolioState) -> None:
        for parent in state.orders:
            if not parent.meta.get("container") or parent.status in TERMINAL:
                continue
            kids = [o for o in state.orders if o.parent_id == parent.id]
            if kids and all(k.status in TERMINAL for k in kids):
                filled = [k for k in kids if k.status is OrderStatus.FILLED]
                parent.status = OrderStatus.FILLED if filled else OrderStatus.CANCELLED
                parent.notional = sum(k.notional or 0.0 for k in filled)

    # ------------------------------------------------------------------ steps 4-7
    def decide(self, state: PortfolioState, ctx: EvalContext) -> list[Order]:
        d = ctx.as_of
        created: list[Order] = []
        t1 = ctx.next_trading_day()

        # step 4: sells
        for rid in SELL_PASS:
            spec = self._spec(rid)
            if spec is None:
                continue
            res = REGISTRY[rid](ctx, spec, None)
            self._log(state, d, res)
            for draft in res.orders:
                if draft.lot_id in ctx.day.pending_sell_lots and rid != "R03":
                    continue
                order = self._create(state, draft, d)
                created.append(order)
                if draft.lot_id is not None:
                    ctx.day.pending_sell_lots.add(draft.lot_id)
                    ctx.day.sold_qty[draft.lot_id] = ctx.day.sold_qty.get(draft.lot_id, 0.0) + (
                        draft.qty or 0.0
                    )

        # step 5: cash sweep
        spec = self._spec("R06")
        if spec is not None:
            res = REGISTRY["R06"](ctx, spec, None)
            self._log(state, d, res)
            if res.decision == "fire" and res.modification:
                move_to_tbill(state, float(res.modification["move_to_tbill"]))

        if t1 is None:
            return created

        # expire stale intents / deferred orders
        for it in state.intents:
            if it.status == "open" and it.expires_at < d:
                it.status = "expired"
                self._event(
                    state, d, "INTENT", "block", "intent expired", it.ticker, intent_id=it.id
                )
        for o in state.orders:
            if o.status is OrderStatus.DEFERRED and o.defer_count > self.cfg.defer_max_trading_days:
                o.status = OrderStatus.EXPIRED
                self._event(
                    state,
                    d,
                    "DEFER",
                    "block",
                    "deferred too long; expired",
                    o.ticker,
                    order_id=o.id,
                )
            if (
                o.status is OrderStatus.PROPOSED
                and self.calendar.trading_days_between(o.decision_date, d)
                > self.cfg.defer_max_trading_days
            ):
                o.status = OrderStatus.EXPIRED
                self._event(
                    state,
                    d,
                    "APPROVAL",
                    "block",
                    "not approved in time; expired",
                    o.ticker,
                    order_id=o.id,
                )
        self._settle_parents(state)

        # step 6: buy candidates
        candidates: list[tuple[OrderDraft, Order | None]] = []
        spec01 = self._spec("R01")
        if spec01 is not None:
            res = REGISTRY["R01"](ctx, spec01, None)
            self._log(state, d, res)
            for draft in res.orders:
                spec02 = self._spec("R02")
                if spec02 is not None:
                    mod = REGISTRY["R02"](ctx, spec02, draft)
                    self._log(state, d, mod)
                    if mod.decision == "modify" and mod.modification:
                        draft.notional = float(mod.modification["notional"])
                        draft.meta["locked_multiplier"] = mod.modification["locked_multiplier"]
                candidates.append((draft, None))
        # existing orders to (re)check for fill on t1: tranche children and deferred orders
        for o in state.orders:
            if o.side != "buy" or o.meta.get("container"):
                continue
            if (
                o.status is OrderStatus.APPROVED and o.parent_id is not None and o.fill_date == t1
            ) or o.status is OrderStatus.DEFERRED:
                candidates.append((self._draft_of(o, d, t1), o))
        spec12 = self._spec("R12")
        if spec12 is not None:
            res = REGISTRY["R12"](ctx, spec12, None)
            self._log(state, d, res)
            candidates += [(dr, None) for dr in res.orders]
        busy_intents = {
            o.intent_id for o in state.orders if o.intent_id and o.status not in TERMINAL
        }
        for it in state.intents:
            if it.status == "open" and it.id not in busy_intents and it.created_at <= d:
                candidates.append((self._draft_of_intent(it, d, t1), None))

        # step 7: evaluate each candidate in order
        for draft, existing in candidates:
            outcome = self._evaluate_buy(state, ctx, draft, existing)
            if existing is not None:
                created += self._apply_existing(state, ctx, existing, outcome, t1)
                continue
            if outcome.decision == "pass":
                created += self._create_buy(state, ctx, outcome.draft, d)
            elif outcome.decision == "defer" and draft.intent_id is None:
                order = self._create(state, outcome.draft, d)
                order.status = OrderStatus.DEFERRED
                order.reason = (order.reason + f"; deferred by {outcome.blocked_by}").strip("; ")
                created.append(order)
        return created

    def _draft_of(self, o: Order, d: date, t1: date) -> OrderDraft:
        return OrderDraft(
            ticker=o.ticker,
            side="buy",
            decision_date=d,
            fill_date=t1,
            notional=o.notional,
            rule_id=o.rule_id,
            intent_id=o.intent_id,
            order_id=o.id,
            reason=o.reason,
            thesis=o.thesis,
            memo_id=o.memo_id,
            meta={**o.meta, **({"tranche_idx": o.tranche_idx} if o.parent_id else {})},
        )

    def _draft_of_intent(self, it: Intent, d: date, t1: date) -> OrderDraft:
        return OrderDraft(
            ticker=it.ticker,
            side="buy",
            decision_date=d,
            fill_date=t1,
            notional=it.amount,
            intent_id=it.id,
            reason=f"intent #{it.id}: {it.note}".strip(": "),
        )

    def _subject(self, draft: OrderDraft, existing: Order | None) -> frozenset[str]:
        if existing is not None and existing.parent_id is not None:
            return SUBJECT_TO["tranche"]
        if draft.rule_id == "R12":
            return SUBJECT_TO["R12"]
        return ALL_BUY_CHECKS

    def _evaluate_buy(
        self, state: PortfolioState, ctx: EvalContext, draft: OrderDraft, existing: Order | None
    ) -> Outcome:
        d = ctx.as_of
        subject = self._subject(draft, existing)
        if draft.side == "buy" and is_new_position(ctx, draft):
            draft.meta["new_position"] = True
        for stage in BUY_STAGES:
            for rid in stage:
                if rid not in subject:
                    continue
                if rid == WASH:
                    if not self.rules.enabled("R17"):
                        continue
                    res = wash_window(ctx, self._wash_spec, draft)
                else:
                    spec = self._spec(rid)
                    if spec is None:
                        continue
                    if rid == "R04" and ctx.is_index(draft.ticker):
                        continue
                    res = REGISTRY[rid](ctx, spec, draft)
                self._log(state, d, res)
                if res.decision == "modify" and res.modification:
                    if "notional" in res.modification:
                        draft.notional = float(res.modification["notional"])
                    continue
                if res.decision in ("block", "defer"):
                    return Outcome(res.decision, draft, res.rule_id, res.reason)
                if res.modification and "thesis" in res.modification:
                    draft.thesis = res.modification["thesis"]
                    draft.memo_id = res.modification.get("memo_id")
        return Outcome("pass", draft)

    def _apply_existing(
        self, state: PortfolioState, ctx: EvalContext, o: Order, outcome: Outcome, t1: date
    ) -> list[Order]:
        if outcome.decision == "pass":
            o.fill_date = t1
            o.notional = outcome.draft.notional
            if o.parent_id is not None:  # tranche child: stays approved
                return []
            o.status = OrderStatus.APPROVED if self.auto_approve else OrderStatus.PROPOSED
            if o.meta.pop("rerun", None):
                o.decision_date = outcome.draft.decision_date
            # a deferred order that finally passes is split like any new buy (R13)
            return self._split_existing(state, ctx, o, outcome.draft)
        # any block/defer of an existing order defers it; expiry is handled by defer_count
        if o.status is OrderStatus.APPROVED:  # tranche child
            o.fill_date = self._next(t1)
        else:
            o.status = OrderStatus.DEFERRED
        o.defer_count += 1
        o.reason = o.reason.split("; deferred by")[0] + f"; deferred by {outcome.blocked_by}"
        return []

    def _tranche_dates(self, ctx: EvalContext, draft: OrderDraft) -> list[str]:
        spec13 = self._spec("R13")
        if spec13 is None or draft.rule_id == "R12":
            return []
        res = REGISTRY["R13"](ctx, spec13, draft)
        self._log(state=ctx.state, d=ctx.as_of, res=res)
        if res.decision == "modify" and res.modification:
            return list(res.modification["tranches"])
        return []

    def _add_children(
        self, state: PortfolioState, parent: Order, draft: OrderDraft, tranches: list[str], d: date
    ) -> list[Order]:
        parent.meta["container"] = True
        each = (draft.notional or 0.0) / len(tranches)
        out: list[Order] = []
        for i, iso in enumerate(tranches, start=1):
            child = self._create(
                state,
                draft.model_copy(update={"notional": each, "fill_date": date.fromisoformat(iso)}),
                d,
            )
            child.status = parent.status
            child.approved_by, child.approved_at = parent.approved_by, parent.approved_at
            child.parent_id = parent.id
            child.tranche_idx = i
            child.meta.pop("new_position", None)
            child.reason = f"{draft.reason} (tranche {i}/{len(tranches)})"
            out.append(child)
        return out

    def _split_existing(
        self, state: PortfolioState, ctx: EvalContext, o: Order, draft: OrderDraft
    ) -> list[Order]:
        tranches = self._tranche_dates(ctx, draft)
        if not tranches:
            return []
        return self._add_children(state, o, draft, tranches, ctx.as_of)

    def _create(self, state: PortfolioState, draft: OrderDraft, d: date) -> Order:
        order = Order(
            id=state.new_order_id(),
            created_at=d,
            decision_date=d,
            fill_date=draft.fill_date,
            ticker=draft.ticker,
            side=draft.side,
            notional=draft.notional,
            qty=draft.qty,
            lot_id=draft.lot_id,
            rule_id=draft.rule_id,
            intent_id=draft.intent_id,
            status=OrderStatus.APPROVED if self.auto_approve else OrderStatus.PROPOSED,
            reason=draft.reason,
            thesis=draft.thesis,
            memo_id=draft.memo_id,
            slippage_bps=self.cfg.slippage_bps,
            trace_id=self.trace_id,
            meta={k: v for k, v in draft.meta.items() if k != "tranche_idx"},
        )
        if self.auto_approve:
            order.approved_by = f"auto:{self.profile}"
            order.approved_at = d
        state.orders.append(order)
        return order

    def _create_buy(
        self, state: PortfolioState, ctx: EvalContext, draft: OrderDraft, d: date
    ) -> list[Order]:
        if (draft.notional or 0.0) < self.cfg.min_order_usd:
            self._event(state, d, "MIN", "block", "below minimum order size", draft.ticker)
            return []
        if draft.meta.get("new_position"):
            draft.meta["first_fill_date"] = draft.fill_date
        tranches = self._tranche_dates(ctx, draft)
        parent = self._create(state, draft, d)
        if not tranches:
            return [parent]
        return [parent, *self._add_children(state, parent, draft, tranches, d)]

    # ------------------------------------------------------------------ step 8
    def pending(self, state: PortfolioState) -> list[Order]:
        return [o for o in state.orders if o.status is OrderStatus.PROPOSED and o.parent_id is None]

    def approve(self, state: PortfolioState, order_id: int, by: str, d: date) -> Order:
        o = state.order(order_id)
        if o.status is not OrderStatus.PROPOSED:
            raise ValueError(f"order {order_id} is {o.status.value}, not proposed")
        for x in [o, *[k for k in state.orders if k.parent_id == o.id]]:
            x.status = OrderStatus.APPROVED
            x.approved_by = by
            x.approved_at = d
        self._event(state, d, "APPROVAL", "fire", f"approved by {by}", o.ticker, order_id=o.id)
        return o

    def reject(self, state: PortfolioState, order_id: int, by: str, d: date, reason: str) -> Order:
        o = state.order(order_id)
        if o.status is not OrderStatus.PROPOSED:
            raise ValueError(f"order {order_id} is {o.status.value}, not proposed")
        for x in [o, *[k for k in state.orders if k.parent_id == o.id]]:
            x.status = OrderStatus.REJECTED
            x.reason = (x.reason + f"; rejected by {by}: {reason}").strip("; ")
        if o.intent_id is not None:
            for it in state.intents:
                if it.id == o.intent_id:
                    it.status = "rejected"
        self._event(
            state, d, "APPROVAL", "block", f"rejected by {by}: {reason}", o.ticker, order_id=o.id
        )
        return o

    # ------------------------------------------------------------------ step 9
    def finish_day(
        self, state: PortfolioState, ctx: EvalContext, created: list[Order]
    ) -> DayResult:
        d = ctx.as_of
        weekly = False
        spec15 = self._spec("R15")
        if spec15 is not None:
            res = REGISTRY["R15"](ctx, spec15, None)
            self._log(state, d, res)
            weekly = res.decision == "fire"
        nav = state.nav_history[-1].nav if state.nav_history else 0.0
        return DayResult(
            date=d,
            run_id=self.run_id(d),
            filled=list(ctx.day.filled),
            created=[o.id for o in created],
            pending_approval=[o.id for o in self.pending(state)],
            weekly_report=weekly,
            nav=nav,
        )

    def run_day(self, state: PortfolioState, d: date) -> DayResult:
        """Steps 1-9 without human approval (auto-approve profiles and backtests)."""
        ctx = self.start_day(state, d)
        created = self.decide(state, ctx)
        return self.finish_day(state, ctx, created)

    def add_intent(
        self, state: PortfolioState, ticker: str, amount: float, note: str, d: date
    ) -> Intent:
        it = Intent(
            id=state.new_intent_id(),
            ticker=ticker.upper(),
            amount=amount,
            note=note,
            created_at=d,
            expires_at=d + timedelta(days=self.cfg.intent_ttl_days),
        )
        state.intents.append(it)
        return it
