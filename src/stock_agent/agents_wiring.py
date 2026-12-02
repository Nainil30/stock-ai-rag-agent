"""Wires optional LLM-backed helpers (weekly narrator, research prefetch) into the daily run.

Decisions never depend on these (P1); when no LLM is configured they return ``None`` and the
templated report / stored memos are used.
"""

from __future__ import annotations

from stock_agent.graph.daily_run import ResearchFn
from stock_agent.reports.weekly import Narrator
from stock_agent.runtime import Runtime


def narrator_for(rt: Runtime) -> Narrator | None:
    return None


def research_for(rt: Runtime) -> ResearchFn | None:
    return None
