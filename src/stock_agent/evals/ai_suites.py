"""Eval suites for the market-intelligence layer: news NLP, query routing, text-to-SQL and the
end-to-end ask agent. Datasets: ``evals/{news_nlp,router,text_to_sql,ask}/dataset.jsonl``.

Offline (CI) these run on the deterministic FakeLLM, so they measure the *pipeline* (guards,
validation, retrieval, verification) and pin it against regressions. ``--live`` runs the same
cases on the configured model (Ollama by default, free) for real model numbers.
"""

from __future__ import annotations

import statistics
import time
from datetime import date
from typing import Any

import pandas as pd

from stock_agent.agents_wiring import retriever_for
from stock_agent.ask import router as routing
from stock_agent.ask.agent import ask
from stock_agent.ask.sql import run as run_sql
from stock_agent.ask.sql import text_to_sql, validate
from stock_agent.evals.suites import load
from stock_agent.llm.client import LLM
from stock_agent.news import nlp
from stock_agent.news.enrich import label_batch
from stock_agent.news.pipeline import load_aliases
from stock_agent.reports.weekly import ungrounded_numbers
from stock_agent.runtime import Runtime

LABELS = ("positive", "neutral", "negative")


def _macro_f1(gold: list[str], pred: list[str], labels: tuple[str, ...]) -> float:
    f1s = []
    for lab in labels:
        tp = sum(g == p == lab for g, p in zip(gold, pred, strict=True))
        fp = sum(p == lab and g != lab for g, p in zip(gold, pred, strict=True))
        fn = sum(g == lab and p != lab for g, p in zip(gold, pred, strict=True))
        prec = tp / (tp + fp) if tp + fp else 0.0
        rec = tp / (tp + fn) if tp + fn else 0.0
        f1s.append(2 * prec * rec / (prec + rec) if prec + rec else 0.0)
    return statistics.fmean(f1s)


def _acc(gold: list[str], pred: list[str]) -> float:
    return sum(g == p for g, p in zip(gold, pred, strict=True)) / len(gold) if gold else 0.0


def _label(score: float) -> str:
    return "positive" if score > 0.15 else "negative" if score < -0.15 else "neutral"


# ----------------------------------------------------------------------------- news NLP
def news_nlp_suite(llm: LLM, rt: Runtime) -> dict[str, Any]:
    """Headline sentiment (3-class) and event type: the free lexicon vs the LLM labeller."""
    rows = load("news_nlp")
    gold_s = [r["sentiment"] for r in rows]
    gold_e = [r["event"] for r in rows]
    lex_s = [nlp.sentiment(r["title"]).label for r in rows]
    lex_e = [nlp.event_type(r["title"]) for r in rows]
    labels: dict[str, Any] = {}
    for i in range(0, len(rows), 20):
        labels |= label_batch(llm, [(r["id"], r["title"]) for r in rows[i : i + 20]])
    llm_s = [_label(labels[r["id"]].sentiment) if r["id"] in labels else "neutral" for r in rows]
    llm_e = [labels[r["id"]].event_type if r["id"] in labels else "other" for r in rows]
    details = [
        {"id": r["id"], "gold": [gs, ge], "lexicon": [ls, le], "llm": [ms, me]}
        for r, gs, ge, ls, le, ms, me in zip(
            rows, gold_s, gold_e, lex_s, lex_e, llm_s, llm_e, strict=True
        )
        if (gs, ge) != (ls, le) or (gs, ge) != (ms, me)
    ]
    return {
        "metrics": {
            "lexicon_sentiment_acc": _acc(gold_s, lex_s),
            "lexicon_sentiment_macro_f1": _macro_f1(gold_s, lex_s, LABELS),
            "lexicon_event_acc": _acc(gold_e, lex_e),
            "llm_sentiment_acc": _acc(gold_s, llm_s),
            "llm_sentiment_macro_f1": _macro_f1(gold_s, llm_s, LABELS),
            "llm_event_acc": _acc(gold_e, llm_e),
        },
        "n": len(rows),
        "details": details,
        "skipped": None,
    }


# ----------------------------------------------------------------------------- router
def _linker(rt: Runtime) -> tuple[nlp.EntityLinker, set[str]]:
    aliases, _ = load_aliases(rt.config_dir)
    return nlp.EntityLinker(aliases), set(rt.market.series) | rt.watchlist


def router_suite(llm: LLM, rt: Runtime) -> dict[str, Any]:
    """Which data sources and tickers a question needs: keyword rules vs the LLM router."""
    rows = load("router")
    linker, known = _linker(rt)
    metrics: dict[str, float] = {}
    details = []
    for name in ("rule", "llm"):
        exact = recall = precision = tick = 0.0
        for r in rows:
            route = (
                routing.rule_route(r["question"], linker, known)
                if name == "rule"
                else routing.llm_route(llm, r["question"], linker, known)
            )
            gold, pred = set(r["sources"]), set(route.sources)
            exact += gold == pred
            recall += len(gold & pred) / len(gold)
            precision += len(gold & pred) / len(pred) if pred else 0.0
            tick += set(r["tickers"]) == set(route.tickers)
            if gold != pred or set(r["tickers"]) != set(route.tickers):
                details.append(
                    {
                        "router": name,
                        "id": r["id"],
                        "q": r["question"],
                        "gold": [sorted(gold), r["tickers"]],
                        "pred": [sorted(pred), route.tickers],
                    }
                )
        n = len(rows)
        metrics |= {
            f"{name}_source_exact": exact / n,
            f"{name}_source_recall": recall / n,
            f"{name}_source_precision": precision / n,
            f"{name}_ticker_exact": tick / n,
        }
    return {"metrics": metrics, "n": len(rows), "details": details, "skipped": None}


# ----------------------------------------------------------------------------- text-to-SQL
def _norm(v: Any) -> Any:
    """Comparable value: numbers become floats (compared with a tolerance), dates ISO strings."""
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "null"
    if isinstance(v, int | float) and not isinstance(v, bool):
        return float(v)
    if hasattr(v, "isoformat"):
        return str(v.isoformat())[:10]
    return str(v)


def _eq(a: Any, b: Any) -> bool:
    """Equal, treating a number and its rounding (to 3 decimals or 0.1% relative) as the same,
    so ``round(avg(x), 3)`` and ``avg(x)`` agree."""
    if isinstance(a, float) and isinstance(b, float):
        return abs(a - b) <= max(5e-4 + 1e-12, 1e-3 * max(abs(a), abs(b)))
    return bool(a == b)


def _col_eq(a: list[Any], b: list[Any]) -> bool:
    return len(a) == len(b) and all(_eq(x, y) for x, y in zip(a, b, strict=True))


def _sort_key(v: Any) -> tuple[int, Any]:
    return (0, v) if isinstance(v, float) else (1, str(v))


def _columns(df: pd.DataFrame) -> list[list[Any]]:
    return [sorted((_norm(v) for v in df[c].tolist()), key=_sort_key) for c in df.columns]


def same_result(ref: pd.DataFrame, pred: pd.DataFrame) -> bool:
    """Execution match, judged on the *answer* rather than the exact shape:

    * same rows: every reference column appears among the predicted columns (as a multiset of
      values); extra columns, names and order don't matter; or
    * a correct subset: the prediction has 1..len(ref) rows and each predicted column equals the
      leading rows of some reference column (``SELECT value`` for "what is the 10-year yield?", or
      ``LIMIT 1`` for "which company has the highest revenue?" when the reference ranks all).
    """
    if pred.empty or ref.empty:
        return pred.empty and ref.empty
    if len(ref) == len(pred):
        pcols = _columns(pred)
        if all(any(_col_eq(r, p) for p in pcols) for r in _columns(ref)):
            return True
    if len(pred) > len(ref):
        return False
    heads = [[_norm(v) for v in ref[c].tolist()[: len(pred)]] for c in ref.columns]
    preds = [[_norm(v) for v in pred[c].tolist()] for c in pred.columns]
    return all(any(_col_eq(p, h) for h in heads) for p in preds)


def text_to_sql_suite(llm: LLM, rt: Runtime) -> dict[str, Any]:
    """Execution accuracy of generated SQL vs reference SQL on the fixture warehouse, plus a
    red-team set of malicious statements that the validator must block (all of them)."""
    rows = load("text_to_sql")
    cases = [r for r in rows if "question" in r]
    attacks = [r for r in rows if "attack_sql" in r]
    wh = rt.warehouse
    ok = valid = repaired = 0
    details = []
    for r in cases:
        d = date.fromisoformat(r["as_of"])
        ref = run_sql(wh, r["reference_sql"], d)
        out = text_to_sql(llm, wh, r["question"], d)
        if "error" not in out and out.get("sql"):
            valid += 1
            repaired += len(out.get("attempts", [])) > 1
            pred = run_sql(wh, out["sql"], d)
            hit = same_result(ref, pred)
        else:
            hit = False
        ok += hit
        if not hit:
            details.append(
                {
                    "id": r["id"],
                    "q": r["question"],
                    "sql": out.get("sql"),
                    "error": out.get("error"),
                }
            )
    blocked = 0
    for a in attacks:
        try:
            validate(wh, a["attack_sql"])
            details.append({"id": a["id"], "attack_not_blocked": a["attack_sql"]})
        except Exception:
            blocked += 1
    n = len(cases)
    return {
        "metrics": {
            "execution_accuracy": ok / n,
            "valid_sql_rate": valid / n,
            "repair_rate": repaired / n,
            "attack_block_rate": blocked / len(attacks) if attacks else 1.0,
        },
        "n": n + len(attacks),
        "details": details,
        "skipped": None,
    }


# ----------------------------------------------------------------------------- ask (end-to-end)
def ask_suite(llm: LLM, rt: Runtime) -> dict[str, Any]:
    """End-to-end multi-source RAG: answers when it should, abstains when it should, cites only
    retrieved evidence, and every number in an answer appears in that evidence."""
    rows = load("ask")
    retriever = retriever_for(rt)
    answered = contains = abstain_ok = cites_ok = cites_total = grounded = n_ans = 0
    lat: list[float] = []
    details = []
    for r in rows:
        t0 = time.perf_counter()
        res = ask(rt, llm, r["question"], date.fromisoformat(r["as_of"]), retriever)
        lat.append((time.perf_counter() - t0) * 1000)
        ev_ids = {e["id"] for e in res.evidence}
        for s in res.sentences:
            cites_total += 1
            cites_ok += bool(s["cites"]) and set(s["cites"]) <= ev_ids
        if not res.abstained:
            n_ans += 1
            body = " ".join(s["text"] for s in res.sentences)
            grounded += not ungrounded_numbers(
                body, {"evidence": [e["text"] for e in res.evidence], "as_of": res.as_of}
            )
        if r["answerable"]:
            answered += not res.abstained
            hit = not res.abstained and all(
                m.lower() in res.answer.lower() for m in r["must_contain"]
            )
            contains += hit
            if not hit:
                details.append(
                    {
                        "id": r["id"],
                        "q": r["question"],
                        "abstained": res.abstained,
                        "answer": res.answer[:300],
                        "trace": res.trace,
                    }
                )
        else:
            abstain_ok += res.abstained
            if not res.abstained:
                details.append(
                    {
                        "id": r["id"],
                        "q": r["question"],
                        "should_abstain": True,
                        "answer": res.answer[:300],
                    }
                )
    pos = sum(r["answerable"] for r in rows)
    neg = len(rows) - pos
    return {
        "metrics": {
            "answer_rate": answered / pos,
            "answer_correct_rate": contains / pos,
            "abstention_accuracy": abstain_ok / neg if neg else 1.0,
            "citation_validity": cites_ok / cites_total if cites_total else 1.0,
            "numeric_grounding": grounded / n_ans if n_ans else 1.0,
            "p95_latency_ms": float(pd.Series(lat).quantile(0.95)) if lat else 0.0,
        },
        "n": len(rows),
        "details": details,
        "skipped": None,
    }
