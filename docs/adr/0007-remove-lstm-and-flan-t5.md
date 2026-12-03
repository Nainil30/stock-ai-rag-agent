# ADR-0007: Remove the LSTM and the FLAN-T5 / Llama-2 stack

- Status: accepted
- Date: 2026-12-01

## Context

The original project shipped an LSTM price model (`src/models/`), local Hugging Face summarizers (FLAN-T5, Llama-2 via `transformers` + `torch`), a sentence-transformers + Chroma RAG over one Indian earnings-call PDF, and committed Chroma binaries. The new product (SPEC §2) is a rule-governed paper portfolio where code decides every trade and the LLM only compiles, researches and narrates.

## Decision

Delete the LSTM and prediction models, the transformers/torch summarization stack, the old RAG agent, unused `src/` and `utils/` modules, and the committed binaries/PDF/report. Port only the SOIC score and Weinstein stage, as pure tested functions. The transcript-summarization idea returns in phase A6 on the Anthropic SDK with cited, point-in-time retrieval.

## Consequences

- Price prediction is explicitly out of scope (addendum H); nothing in the engine forecasts prices.
- No torch in the dependency tree: smaller images, faster CI. Embeddings and reranking use fastembed (ONNX) in A6.
- The old `main.py` single-ticker flow is gone; its successor is `stock-agent research TICKER` (A6).
- Git history is not rewritten, so the ~17 MB of old binaries remain in history.
