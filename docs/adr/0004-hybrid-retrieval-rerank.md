# ADR-0004: Hybrid retrieval with reranking

- Status: accepted · Date: 2026-12-01

## Decision
Dense (fastembed bge-small, Chroma) top-30 + BM25 (bm25s) top-30 → reciprocal rank fusion (k=60) → cross-encoder rerank (fastembed MiniLM) → top-k, all filtered by ticker and `filed <= as_of`. Variants dense/bm25/hybrid/hybrid_rerank are selectable for the retrieval eval. A deterministic hash embedder stands in offline (CI, demo).

## Consequences
Free and local (ONNX, no torch). Exact terms (tickers, line items) are caught by BM25, paraphrases by dense vectors.
