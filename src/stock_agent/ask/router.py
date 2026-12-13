"""Query routing: which sources does a question need, for which tickers, over what window?

Two routers with the same output schema:

* ``rule_route`` — keyword + entity rules. Transparent, instant, the offline baseline.
* ``llm_route`` — the LLM fills the same ``Route`` schema (structured output). Unknown tickers it
  invents are dropped (only tickers the entity linker or the watchlist knows survive).

``evals/router`` scores both on labelled questions (source-set accuracy, ticker accuracy).
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field

from stock_agent.llm.client import LLM
from stock_agent.news.nlp import EntityLinker

Source = Literal["prices", "fundamentals", "news", "documents", "macro"]
SOURCES: tuple[Source, ...] = ("prices", "fundamentals", "news", "documents", "macro")


class Route(BaseModel):
    sources: list[Source] = Field(description="data sources needed to answer")
    tickers: list[str] = Field(description="company tickers the question is about")
    lookback_days: int = Field(ge=1, le=3650, description="how far back to look")
    rewritten_query: str = Field(description="the question as a standalone search query")


KEYWORDS: dict[Source, re.Pattern[str]] = {
    "prices": re.compile(
        r"\b(price|prices|close|closed|returns?(?! on)|perform\w*|rall(y|ied)|fell|fall\w*|rose|"
        r"drop\w*|gain\w*|up|down|volatil\w*|drawdown|52.week|high|low|moving average|beta|momentum|"
        r"outperform\w*|underperform\w*|stock move\w*|moved?|done|(stock|shares) do|trad(e|ed|ing)|"
        r"chart|(up|down)?trend\w*|affect\w*|impact\w*)\b",
        re.I,
    ),
    "fundamentals": re.compile(
        r"\b(revenue\w*|sales|earnings|eps|profit\w*|margin\w*|net income|income|cash flow|fcf|debt|"
        r"equity|valuation|p/?e|price.to|multiple|balance sheet|capex|shares outstanding|roe|"
        r"profitab\w*|financials?)\b",
        re.I,
    ),
    "news": re.compile(
        r"\b(news|headline\w*|why|announce\w*|report(ed|s)?|said|sentiment|lawsuit|deal|acqui\w*|"
        r"merger|launch\w*|layoff\w*|recall|probe|investigation|latest|recent\w*|happen\w*|affect\w*|"
        r"event\w*|story|stories|coverage|tone|guidance|downgrade\w*|upgrade\w*)\b",
        re.I,
    ),
    "documents": re.compile(
        r"\b(business|what does|products?|segment\w*|history|founded|strategy|competitor\w*|"
        r"compet\w*|risk factors?|risks?|ceo|executives?|describe|overview|who (is|are)|headquarter\w*|subsidiar\w*|"
        r"brand\w*|moat|industry)\b",
        re.I,
    ),
    "macro": re.compile(
        r"\b(rates?|yield\w*|treasur\w*|fed|fomc|inflation|macro|economy|recession|credit spread\w*|"
        r"curve|bond\w*|vix|dollar)\b",
        re.I,
    ),
}
WINDOW = re.compile(
    r"\b(today|yesterday|this week|last week|past week|this month|last month|"
    r"past month|this year|ytd|last year|past year|(\d+)\s*(day|week|month|year)s?)\b",
    re.I,
)
TICKER_TOKEN = re.compile(r"\$?\b([A-Z]{2,5})\b")


def lookback(question: str) -> int:
    m = WINDOW.search(question)
    if not m:
        return 30
    w = m.group(0).lower()
    if m.group(2):
        n = int(m.group(2))
        unit = m.group(3).lower()
        return max(1, n * {"day": 1, "week": 7, "month": 31, "year": 366}[unit])
    if "day" in w or "yesterday" in w:
        return 3
    if "week" in w:
        return 7
    if "month" in w:
        return 31
    return 366


def find_tickers(question: str, linker: EntityLinker, known: set[str]) -> list[str]:
    found = set(linker.link(question))
    found |= {t for t in TICKER_TOKEN.findall(question) if t in known}
    return sorted(found)


def rule_route(question: str, linker: EntityLinker, known: set[str]) -> Route:
    sources: list[Source] = [s for s in SOURCES if KEYWORDS[s].search(question)]
    tickers = find_tickers(question, linker, known)
    if not sources:
        sources = ["news", "documents"] if tickers else ["news", "macro"]
    if "why" in question.lower() and "prices" in sources and "news" not in sources:
        sources.append("news")  # "why did X fall" needs the move *and* the story
    return Route(
        sources=sources,
        tickers=tickers,
        lookback_days=lookback(question),
        rewritten_query=question.strip(),
    )


ROUTER_SYSTEM = """You route questions for a point-in-time equity research assistant.
Choose every source needed:
- prices: price moves, returns, volatility, highs/lows, relative performance
- fundamentals: revenue, earnings, margins, cash flow, debt, valuation multiples
- news: what happened, why something moved, announcements, headlines, sentiment
- documents: what a company does, its products, segments, history, strategy, competitors
- macro: interest rates, Treasury yields, inflation, the Fed, credit spreads, VIX
tickers: US tickers of companies named (e.g. Microsoft -> MSFT); [] for market-wide questions.
lookback_days: the time window the question implies (default 30).
rewritten_query: the question as a standalone search query."""


def llm_route(llm: LLM, question: str, linker: EntityLinker, known: set[str]) -> Route:
    r = llm.complete_structured("ask_router", ROUTER_SYSTEM, question, Route)
    allowed = known | set(linker.aliases)
    linked = set(find_tickers(question, linker, known))
    tickers = sorted(
        {t.upper().lstrip("$") for t in r.tickers if t.upper().lstrip("$") in allowed} | linked
    )
    sources = list(dict.fromkeys(r.sources)) or ["news", "documents"]
    return Route(
        sources=sources,
        tickers=tickers,
        lookback_days=r.lookback_days,
        rewritten_query=r.rewritten_query or question,
    )
