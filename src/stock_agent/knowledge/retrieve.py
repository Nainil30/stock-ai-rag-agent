"""Hybrid retrieval (SPEC §12): dense top-30 + BM25 top-30 → reciprocal rank fusion (k=60) →
cross-encoder rerank → top-k. Every variant enforces ``filed <= as_of`` (point in time)."""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from stock_agent.knowledge.index import KnowledgeIndex, Reranker

Variant = Literal["dense", "bm25", "hybrid", "hybrid_rerank"]
VARIANTS: tuple[Variant, ...] = ("dense", "bm25", "hybrid", "hybrid_rerank")
RRF_K = 60
POOL = 30


def rrf(*rankings: list[tuple[str, float]], k: int = RRF_K) -> list[tuple[str, float]]:
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, (cid, _) in enumerate(ranking, start=1):
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda x: -x[1])


class Retriever:
    def __init__(
        self,
        index: KnowledgeIndex,
        reranker: Reranker | None = None,
        default: Variant = "hybrid_rerank",
    ) -> None:
        self.index = index
        self.reranker = reranker
        self.default = default

    def ids(
        self,
        query: str,
        ticker: str | None,
        as_of: date,
        k: int = 8,
        variant: Variant | None = None,
    ) -> list[str]:
        v = variant or self.default
        if v == "dense":
            ranked = self.index.dense(query, ticker, as_of, k)
        elif v == "bm25":
            ranked = self.index.bm25(query, ticker, as_of, k)
        else:
            fused = rrf(
                self.index.dense(query, ticker, as_of, POOL),
                self.index.bm25(query, ticker, as_of, POOL),
            )
            if v == "hybrid_rerank" and self.reranker is not None and fused:
                pool = [cid for cid, _ in fused[:POOL]]
                texts = [r["text"] for r in self.index.get(pool)]
                scores = self.reranker.score(query, texts)
                ranked = sorted(zip(pool, scores, strict=True), key=lambda x: -x[1])
            else:
                ranked = fused
        return [cid for cid, _ in ranked[:k]]

    def search(
        self,
        query: str,
        ticker: str | None,
        as_of: date,
        k: int = 8,
        variant: Variant | None = None,
    ) -> list[dict[str, Any]]:
        hits = self.index.get(self.ids(query, ticker, as_of, k, variant))
        # defence in depth: never return a document filed after as_of
        return [h for h in hits if _as_date(h["filed"]) <= as_of]


def _as_date(v: Any) -> date:
    return v if isinstance(v, date) and not hasattr(v, "hour") else v.date()
