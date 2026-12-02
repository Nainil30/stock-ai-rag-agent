# ADR-0009: Free by default — every component runs at $0

- Status: accepted
- Date: 2026-12-01

## Context

The owner asked that the whole project be free to run. The spec assumed the Anthropic API for every
LLM task, Langfuse cloud, a FRED API key and a hosted demo.

## Decision

| Concern | Free default | Optional (may cost money) |
|---|---|---|
| LLM | **Ollama** on the owner's machine (`qwen3:8b`, `gemma4:e4b`, `llama3` — already installed), tool calling + JSON-schema structured outputs; **FakeLLM** in CI, demo and tests | Anthropic API (`LLM_PROVIDER=anthropic`) with Haiku/Sonnet/Opus tiers, capped by `LLM_MAX_USD_PER_RUN` |
| Model-tier comparison | Ollama models as FAST / BALANCED / DEEP tiers | Claude tiers added to the same table when a key is present |
| Market data | yfinance, SEC EDGAR, Ken French — all free | — |
| Risk-free rate | FRED DTB3 via the **keyless** public CSV | FRED API when `FRED_API_KEY` is set |
| Tracing | OpenTelemetry → **self-hosted Langfuse** (docker compose, open source); no-op when unset | Langfuse cloud (free tier) |
| CI, evals gate, forward-test cron | GitHub Actions — free for public repos (this repo is public) | — |
| Demo hosting | **Hugging Face Spaces** (free CPU Docker Space) running `demo` profile with FakeLLM | — |
| Embeddings / rerank | fastembed (local ONNX) | — |

Cost is still tracked per call: local models record tokens and latency with `usd = 0`.

## Consequences

- No API key is needed for anything: `make demo`, CI, backtests (`--no-llm` or Ollama memos), live
  paper runs and evals all work offline or against localhost.
- The forward-test cron in GitHub Actions cannot reach a local Ollama, so it runs with
  `LLM_PROVIDER=fake` for narration (deterministic templated weekly report) — decisions never need
  an LLM anyway (P1). R18 memos in the cron fall back to cached memos or `no_thesis`, which
  blocks new positions (fail closed).
- Local 8B models are weaker than Claude; the model table in the README reports the gap honestly.
