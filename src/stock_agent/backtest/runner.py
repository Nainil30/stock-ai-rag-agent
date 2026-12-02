"""Backtest runner (SPEC §13.1): the live engine, day by day, with auto-approval.

Same code path as the daily graph (``Engine.run_day`` = start_day + decide + finish_day), so a
backtest and a live run make identical decisions on the same data (tested).
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import pandas as pd

from stock_agent.config import PortfolioConfig
from stock_agent.data.calendars import TradingCalendar
from stock_agent.data.market import MarketData
from stock_agent.logging import get_logger
from stock_agent.portfolio.models import OrderStatus, PortfolioState
from stock_agent.rules.context import Blackouts, Memo, MemoProvider
from stock_agent.rules.engine import Engine
from stock_agent.rules.schema import RuleSet

log = get_logger(__name__)


class IntentGenerator:
    """First trading day of each quarter: one $amount intent for the next universe ticker."""

    def __init__(self, universe: list[str], amount: float = 500.0, every_months: int = 3) -> None:
        self.universe = list(universe)
        self.amount = amount
        self.every = every_months
        self._i = 0

    def due(self, cal: TradingCalendar, d: date) -> bool:
        return cal.is_first_trading_day_of_month(d) and (d.month - 1) % self.every == 0

    def next_ticker(self) -> str:
        t = self.universe[self._i % len(self.universe)]
        self._i += 1
        return t


class PlaceholderMemos:
    """``--no-llm``: R18 passes with a logged warning (fast sweeps; reported runs use real memos)."""

    def __init__(self, cached: MemoProvider | None = None) -> None:
        self.cached = cached
        self.placeholders: Counter[str] = Counter()

    def get(self, ticker: str, as_of: date) -> Memo | None:
        if self.cached is not None:
            m = self.cached.get(ticker, as_of)
            if m is not None:
                return m
        self.placeholders[ticker] += 1
        return Memo(
            id=None, ticker=ticker, as_of=as_of, thesis="no-llm placeholder thesis", no_thesis=False
        )


def baseline_rules(rules: RuleSet) -> RuleSet:
    """Same deposits, monthly index buys only: every rule off except R01 (and the R16/R20
    invariants, which can never make a baseline buy happen that wouldn't otherwise)."""
    keep = {"R01", "R16", "R20"}
    return RuleSet(
        version=rules.version,
        rules=[r.model_copy(update={"enabled": r.id in keep}) for r in rules.rules],
    )


@dataclass
class BacktestResult:
    run_id: str
    start: date
    end: date
    rules_hash: str
    nav: pd.DataFrame  # date, nav, cash, tbill, holdings, flows
    state: PortfolioState
    activity: dict[str, dict[str, int]]
    intents: int
    placeholders: dict[str, int] = field(default_factory=dict)

    @property
    def nav_series(self) -> pd.Series:
        return self.nav.set_index("date")["nav"]

    @property
    def flow_series(self) -> pd.Series:
        return self.nav.set_index("date")["flows"]


def run_backtest(
    *,
    market: MarketData,
    calendar: TradingCalendar,
    blackouts: Blackouts,
    cfg: PortfolioConfig,
    rules: RuleSet,
    universe: list[str],
    start: date,
    end: date,
    memos: MemoProvider | None = None,
    intent_amount: float = 500.0,
    label: str = "",
) -> BacktestResult:
    days = calendar.range(start, end)
    days = [d for d in days if market.open(cfg.index_fund, d) is not None]
    if not days:
        raise ValueError(f"no trading days with {cfg.index_fund} prices in {start}..{end}")
    state = PortfolioState(profile="backtest", cash=cfg.starting_cash)
    engine = Engine(
        rules,
        cfg,
        market,
        calendar,
        blackouts,
        set(universe) or {cfg.index_fund},
        memos,
        profile="backtest",
        auto_approve=True,
        record_passes=False,
    )
    gen = IntentGenerator(universe, intent_amount)
    n_intents = 0
    for d in days:
        if universe and gen.due(calendar, d):
            ticker = gen.next_ticker()
            engine.add_intent(state, ticker, intent_amount, "intent_generator", d)
            n_intents += 1
        engine.run_day(state, d)
    nav = pd.DataFrame(
        [
            {
                "date": p.date,
                "nav": p.nav,
                "cash": p.cash,
                "tbill": p.tbill,
                "holdings": p.holdings_value,
                "flows": p.flows,
            }
            for p in state.nav_history
        ]
    )
    activity: dict[str, dict[str, int]] = {}
    for (rid, decision), n in engine.activity.items():
        activity.setdefault(rid, {})[decision] = n
    blob = json.dumps(
        {
            "rules": rules.hash(),
            "start": str(start),
            "end": str(end),
            "universe": universe,
            "label": label,
        },
        sort_keys=True,
    )
    run_id = (label + "-" if label else "") + hashlib.sha256(blob.encode()).hexdigest()[:10]
    ph = dict(memos.placeholders) if isinstance(memos, PlaceholderMemos) else {}
    log.info(
        "backtest done",
        run_id=run_id,
        days=len(days),
        orders=len(state.orders),
        nav=round(float(nav["nav"].iloc[-1]), 2),
    )
    return BacktestResult(
        run_id, days[0], days[-1], rules.hash(), nav, state, activity, n_intents, ph
    )


def filled_orders(state: PortfolioState) -> list[Any]:
    return [
        o for o in state.orders if o.status is OrderStatus.FILLED and not o.meta.get("container")
    ]
