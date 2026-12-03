# Retrieval eval with real local models

Command: `KB_EMBEDDER=fastembed uv run stock-agent eval run --suite retrieval --no-gate` (fastembed BAAI/bge-small-en-v1.5 dense + Xenova/ms-marco-MiniLM-L-6-v2 reranker, local ONNX, free). 39 hand-written questions over the fixture Wikipedia corpus.

| variant | recall@5 | MRR@10 | nDCG@10 |
|---|---|---|---|
| dense | 0.332 | 0.811 | 0.709 |
| bm25 | 0.378 | 0.827 | 0.806 |
| hybrid | 0.396 | 0.890 | 0.809 |
| hybrid_rerank | 0.379 | 0.899 | 0.802 |
