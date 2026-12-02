"""Wires optional LLM-backed helpers (weekly narrator, research prefetch) into the daily run.

Decisions never depend on these (P1); when no LLM is configured they return ``None`` and the
templated report / stored memos are used.
"""

from __future__ import annotations

from stock_agent.backtest.runner import PlaceholderMemos
from stock_agent.graph.daily_run import ResearchFn
from stock_agent.reports.weekly import Narrator
from stock_agent.rules.context import MemoProvider
from stock_agent.runtime import Runtime


def narrator_for(rt: Runtime) -> Narrator | None:
    return None


def research_for(rt: Runtime) -> ResearchFn | None:
    return None


def backtest_memos(rt: Runtime, no_llm: bool) -> MemoProvider:
    """R18 memos for backtests: cached real memos, else placeholders (logged) with --no-llm."""
    return PlaceholderMemos(cached=rt.memos())
