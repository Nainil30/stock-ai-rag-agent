"""Deterministic FakeLLM policies for the news enricher and the ask agent (router, text-to-SQL,
answer). They behave like a careful but unimaginative model so the full pipeline — including
validation, repair and verification — runs offline in CI and the demo."""

from __future__ import annotations

import json
import re
from typing import Any

from stock_agent.llm.providers import fake_text
from stock_agent.llm.types import LLMResponse, Message, ToolSpec

NAMES = {
    "apple": "AAPL",
    "microsoft": "MSFT",
    "jpmorgan": "JPM",
    "costco": "COST",
    "johnson & johnson": "JNJ",
    "exxon": "XOM",
    "intel": "INTC",
    "walmart": "WMT",
    "nvidia": "NVDA",
    "pfizer": "PFE",
    "disney": "DIS",
    "oracle": "ORCL",
    "cisco": "CSCO",
    "verizon": "VZ",
    "chevron": "CVX",
    "pepsico": "PEP",
    "coca-cola": "KO",
}
TICKER = re.compile(r"\b([A-Z]{2,5})\b")
KNOWN = set(NAMES.values()) | {"SPY", "VOO"}


def _tickers(text: str) -> list[str]:
    low = text.lower()
    found = {t for n, t in NAMES.items() if n in low}
    found |= {t for t in TICKER.findall(text) if t in KNOWN}
    return sorted(found)


def news_enrich(
    system: str,
    messages: list[Message],
    tools: list[ToolSpec] | None,
    schema: dict[str, Any] | None,
) -> LLMResponse:
    from stock_agent.news import nlp  # noqa: PLC0415

    body = messages[-1].content.split("<headlines>", 1)[1].split("</headlines>", 1)[0]
    labels = []
    for item in json.loads(body):
        s = nlp.sentiment(item["headline"])
        ev = nlp.event_type(item["headline"])
        labels.append(
            {
                "id": item["id"],
                "sentiment": s.score,
                "event_type": ev,
                "materiality": 3
                if ev in ("earnings", "guidance", "m&a", "legal_regulatory")
                else 2,
                "rationale": f"lexicon: {', '.join(s.positive + s.negative) or 'no cue words'}"[
                    :80
                ],
            }
        )
    return fake_text(json.dumps({"labels": labels}))


def ask_router(
    system: str,
    messages: list[Message],
    tools: list[ToolSpec] | None,
    schema: dict[str, Any] | None,
) -> LLMResponse:
    from stock_agent.ask.router import KEYWORDS, SOURCES, lookback  # noqa: PLC0415

    q = messages[-1].content
    sources = [s for s in SOURCES if KEYWORDS[s].search(q)] or ["news", "documents"]
    return fake_text(
        json.dumps(
            {
                "sources": sources,
                "tickers": _tickers(q),
                "lookback_days": lookback(q),
                "rewritten_query": q,
            }
        )
    )


CONCEPTS = {
    "revenue": "Revenues",
    "sales": "Revenues",
    "net income": "NetIncomeLoss",
    "profit": "NetIncomeLoss",
    "operating income": "OperatingIncomeLoss",
    "gross profit": "GrossProfit",
    "debt": "LongTermDebt",
    "cash flow": "NetCashProvidedByUsedInOperatingActivities",
    "equity": "StockholdersEquity",
}


def ask_sql(
    system: str,
    messages: list[Message],
    tools: list[ToolSpec] | None,
    schema: dict[str, Any] | None,
) -> LLMResponse:
    text = messages[-1].content
    q = text.split("Question:", 1)[1].split("\n", 1)[0].strip()
    low = q.lower()
    ts = _tickers(q)
    t = ts[0] if ts else None
    sql = ""
    concept = next((c for k, c in CONCEPTS.items() if k in low), None)
    if concept and ("which" in low or "highest" in low or "largest" in low or "rank" in low):
        sql = (
            f"WITH latest AS (SELECT ticker, value, row_number() OVER (PARTITION BY ticker ORDER BY period_end DESC, filed DESC) rn "
            f"FROM fundamentals_v WHERE concept = '{concept}' AND fp = 'FY') "
            f"SELECT ticker, value FROM latest WHERE rn = 1 ORDER BY value DESC"
        )
    elif concept and t:
        sql = (
            f"SELECT period_end, fp, value, filed FROM fundamentals_v WHERE ticker = '{t}' AND concept = '{concept}' "
            f"ORDER BY period_end DESC, filed DESC LIMIT 4"
        )
    elif ("highest close" in low or "52-week high" in low or "highest price" in low) and t:
        sql = (
            f"SELECT max(close) AS high_close FROM prices_v WHERE ticker = '{t}' "
            f"AND date > (SELECT max(date) FROM prices_v) - INTERVAL 365 DAY"
        )
    elif "lowest close" in low and t:
        sql = (
            f"SELECT min(close) AS low_close FROM prices_v WHERE ticker = '{t}' "
            f"AND date > (SELECT max(date) FROM prices_v) - INTERVAL 365 DAY"
        )
    elif ("how many" in low or "count" in low) and (
        "headline" in low or "news" in low or "stories" in low
    ):
        where = f"WHERE tickers LIKE '%,{t},%'" if t else ""
        sql = f"SELECT count(*) AS headlines, round(avg(sentiment), 3) AS avg_sentiment FROM news_v {where}"
    elif "average sentiment" in low or "news sentiment" in low:
        where = f"WHERE tickers LIKE '%,{t},%'" if t else ""
        sql = f"SELECT round(avg(sentiment), 3) AS avg_sentiment, count(*) AS headlines FROM news_v {where}"
    elif "10-year" in low or "ten-year" in low:
        sql = "SELECT date, value FROM macro_v WHERE series = 'DGS10' ORDER BY date DESC LIMIT 1"
    elif "2-year" in low or "two-year" in low:
        sql = "SELECT date, value FROM macro_v WHERE series = 'DGS2' ORDER BY date DESC LIMIT 1"
    elif ("best" in low or "worst" in low or "top" in low) and (
        "perform" in low or "return" in low
    ):
        order = "ASC" if "worst" in low else "DESC"
        sql = (
            "WITH b AS (SELECT ticker, arg_max(close, date) AS last, arg_min(close, date) AS first FROM prices_v "
            "WHERE date > (SELECT max(date) FROM prices_v) - INTERVAL 30 DAY GROUP BY ticker) "
            f"SELECT ticker, round(last / first - 1, 4) AS return_1m FROM b ORDER BY return_1m {order} LIMIT 5"
        )
    explanation = "template query" if sql else "no template matches this question"
    return fake_text(json.dumps({"sql": sql, "explanation": explanation}))


EVIDENCE_LINE = re.compile(r"^(?:\d+\. )?\[([^\]]+)\] \(([^,]+), [^)]*\) (.*)$")


def ask_answer(
    system: str,
    messages: list[Message],
    tools: list[ToolSpec] | None,
    schema: dict[str, Any] | None,
) -> LLMResponse:
    """Extractive: one sentence per top evidence item, copied (so numbers are grounded)."""
    text = messages[-1].content
    q = text.split("Question:", 1)[1].split("\n", 1)[0].lower()
    qwords = {w for w in re.findall(r"[a-z]{4,}", q)}
    lines = [
        m
        for line in text.split("Evidence:", 1)[1].splitlines()
        if (m := EVIDENCE_LINE.match(line.strip()))
    ]
    sentences = []
    for m in lines:
        eid, kind, body = m.group(1), m.group(2), m.group(3)
        if kind in ("news", "document") and not (
            qwords & set(re.findall(r"[a-z]{4,}", body.lower()))
        ):
            continue
        if kind in ("price", "fundamentals", "macro", "sql"):
            text_ = body  # cards are short and fully grounded: copy them whole
        else:
            dated = re.match(r"^\[(\d{4}-\d{2}-\d{2})\] [^:]+: (.*)$", body)
            core = dated.group(2) if dated else body
            core = re.sub(r"\s*\(sentiment [^)]*\)\s*$", "", core)
            text_ = re.split(r"(?<=[a-z0-9%)])\. (?=[A-Z])", core)[0].strip()
            if dated:
                text_ = f"On {dated.group(1)}: {text_.rstrip('.')}"
        sentences.append({"text": text_[:600].rstrip(".") + ".", "cites": [eid]})
        if len(sentences) == 4:
            break
    return fake_text(
        json.dumps(
            {
                "sentences": sentences,
                "abstain": not sentences,
                "confidence": "medium" if sentences else "low",
            }
        )
    )


def market_brief(
    system: str,
    messages: list[Message],
    tools: list[ToolSpec] | None,
    schema: dict[str, Any] | None,
) -> LLMResponse:
    from stock_agent.terminal.brief import templated  # noqa: PLC0415

    return fake_text(templated(json.loads(messages[-1].content.split("\n", 1)[1])))
