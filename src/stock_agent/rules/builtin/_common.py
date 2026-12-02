"""Helpers shared by builtin rules."""

from __future__ import annotations

from typing import Any

from stock_agent.rules.schema import Decision, OrderDraft, RuleResult, RuleSpec


def result(
    spec: RuleSpec,
    decision: Decision,
    reason: str,
    *,
    ticker: str | None = None,
    orders: list[OrderDraft] | None = None,
    modification: dict[str, Any] | None = None,
    inputs: dict[str, Any] | None = None,
    **extra: Any,
) -> RuleResult:
    return RuleResult(
        rule_id=spec.id,
        decision=decision,
        reason=reason,
        ticker=ticker,
        orders=orders or [],
        modification=modification,
        inputs={**(inputs or {}), **extra},
    )


def is_stock_buy(ctx_index: str, cand: OrderDraft) -> bool:
    return cand.side == "buy" and cand.ticker != ctx_index
