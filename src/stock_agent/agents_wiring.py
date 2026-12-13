"""Wires the LLM-backed pieces (research agent, narrator, memo providers, knowledge base) into
the runtime. Decisions never depend on an LLM (P1): when the model is unavailable, R18 finds no
memo and blocks new positions (fail closed) and the weekly report uses the template.
"""

from __future__ import annotations

import json
import os
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from stock_agent.backtest.runner import PlaceholderMemos
from stock_agent.config import Profile
from stock_agent.graph.daily_run import ResearchFn
from stock_agent.knowledge.index import (
    FastEmbedder,
    FastReranker,
    HashEmbedder,
    KnowledgeIndex,
    OverlapReranker,
    load_in_memory,
)
from stock_agent.knowledge.retrieve import Retriever
from stock_agent.llm.client import LLM, CallRecord, make_llm
from stock_agent.logging import get_logger
from stock_agent.portfolio.models import PortfolioState
from stock_agent.reports.narrator import make_narrator
from stock_agent.reports.weekly import Narrator
from stock_agent.research.agent import research
from stock_agent.research.memo import ResearchMemo
from stock_agent.rules.context import Memo, MemoProvider
from stock_agent.runtime import PACKAGE_ROOT, Runtime

log = get_logger(__name__)
FIXTURE_KB = PACKAGE_ROOT / "tests" / "fixtures" / "kb"


def recorder_for(rt: Runtime):  # type: ignore[no-untyped-def]
    def record(rec: CallRecord) -> None:
        rt.warehouse.upsert("llm_calls", pd.DataFrame([vars(rec)]))

    return record


def llm_for(rt: Runtime, run_id: str | None = None) -> LLM:
    return make_llm(rt.settings, rt.config_dir, run_id=run_id, recorder=recorder_for(rt))


def kb_dir(rt: Runtime) -> Path:
    env = os.environ.get("STOCK_AGENT_KB")
    if env:
        return Path(env)
    if rt.profile is Profile.DEMO:
        return FIXTURE_KB
    return rt.data_dir / "kb"


def retriever_for(rt: Runtime) -> Retriever | None:
    d = kb_dir(rt)
    if not (d / "chunks.parquet").exists():
        return None
    fixture = rt.profile is Profile.DEMO or d.resolve() == FIXTURE_KB.resolve()
    mode = os.environ.get("KB_EMBEDDER", "hash" if fixture else "fastembed")
    if fixture:
        # committed fixture corpus: index it in memory, never write into the repo
        key = (str(d), mode)
        if key not in _MEM_INDEX:
            emb = (
                FastEmbedder(cache_dir=rt.data_dir / "models")
                if mode == "fastembed"
                else HashEmbedder()
            )
            _MEM_INDEX[key] = load_in_memory(d / "chunks.parquet", emb)
        rer = (
            FastReranker(cache_dir=rt.data_dir / "models")
            if mode == "fastembed"
            else OverlapReranker()
        )
        return Retriever(_MEM_INDEX[key], rer)
    if mode == "fastembed":
        cache = rt.data_dir / "models"
        idx = KnowledgeIndex(d, FastEmbedder(cache_dir=cache))
        return Retriever(idx, FastReranker(cache_dir=cache))
    return Retriever(KnowledgeIndex(d, HashEmbedder()), OverlapReranker())


_MEM_INDEX: dict[tuple[str, str], KnowledgeIndex] = {}


def narrator_for(rt: Runtime) -> Narrator | None:
    try:
        return make_narrator(llm_for(rt))
    except Exception as exc:
        log.warning("narrator unavailable", error=str(exc))
        return None


def memo_payload(memo: ResearchMemo) -> dict[str, object]:
    out: dict[str, object] = json.loads(memo.model_dump_json())
    return out


def research_for(rt: Runtime) -> ResearchFn | None:
    """Before evaluating buys, write fresh memos for open intents of new stock tickers (R18)."""
    max_age = rt.rules.params("R18").memo_max_age_days if rt.rules.enabled("R18") else None
    if max_age is None:
        return None

    def run(rt_: Runtime, state: PortfolioState, d: date) -> None:
        held = state.held_tickers()
        tickers = sorted(
            {i.ticker for i in state.intents if i.status == "open"}
            - held
            - {rt_.portfolio.index_fund}
        )
        if not tickers:
            return
        try:
            llm = llm_for(rt_, run_id=f"{rt_.profile.value}:{d}")
            retr = retriever_for(rt_)
        except Exception as exc:
            log.warning("research unavailable; R18 will block", error=str(exc))
            return
        for t in tickers:
            row = rt_.ledger.latest_memo(t, d)
            if row is not None and (d - row["as_of"]).days <= max_age:
                continue
            try:
                memo = research(
                    llm, t, d, rt_.market, retr, state=state, allowlist=rt_.watchlist | {t}
                )
            except Exception as exc:
                log.warning("research failed", ticker=t, error=str(exc))
                continue
            rt_.ledger.save_memo(t, d, memo_payload(memo), None)

    return run


class ResearchMemos:
    """Backtest R18 provider: memo per (ticker, ISO week of as_of), cached on disk."""

    def __init__(self, rt: Runtime, llm: LLM, retriever: Retriever | None) -> None:
        self.rt = rt
        self.llm = llm
        self.retriever = retriever
        self.dir = rt.data_dir / "memo_cache"
        self.dir.mkdir(parents=True, exist_ok=True)

    def get(self, ticker: str, as_of: date) -> Memo | None:
        y, w, _ = as_of.isocalendar()
        path = self.dir / f"{ticker}_{y}-W{w:02d}.json"
        week_start = as_of - timedelta(days=as_of.weekday())
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
        else:
            memo = research(
                self.llm,
                ticker,
                week_start if week_start <= as_of else as_of,
                self.rt.market,
                self.retriever,
                allowlist={ticker},
            )
            data = memo_payload(memo)
            path.write_text(json.dumps(data, default=str), encoding="utf-8")
        memo_date = date.fromisoformat(str(data["as_of"]))
        if memo_date > as_of:
            return None
        return Memo(
            id=None,
            ticker=ticker,
            as_of=memo_date,
            thesis=str(data.get("thesis", "")),
            no_thesis=bool(data.get("no_thesis", True)),
        )


def backtest_memos(rt: Runtime, no_llm: bool) -> MemoProvider:
    """``--no-llm``: cached/placeholder memos (logged). Otherwise real memos from the research
    agent (free with the default Ollama provider; deterministic with FakeLLM)."""
    if no_llm:
        return PlaceholderMemos(cached=rt.memos())
    return ResearchMemos(rt, llm_for(rt), retriever_for(rt))
